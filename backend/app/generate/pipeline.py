"""Item generation and the item bank.

Items are generated once, stored, and reused. Regenerating a quiz from scratch
every session would be slow, expensive, and would keep re-asking the same three
obvious questions anyway.
"""

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.generate.prompts import SYSTEM_PROMPTS, build_user_prompt
from app.jobs.queue import NullProgress, ProgressReporter
from app.llm import LLMError, get_client
from app.llm.schemas import ITEM_SCHEMAS
from app.models import Concept, Item, ItemKind
from app.retrieval import format_grounding, retrieve_for_concept

log = logging.getLogger(__name__)

DEFAULT_COUNT_PER_KIND = 4
MAX_GENERATION_ATTEMPTS = 2


class GenerationError(RuntimeError):
    pass


@dataclass
class NormalizedItem:
    kind: ItemKind
    payload: dict
    answer: dict
    difficulty: int
    dedupe_text: str


def content_hash(study_set_id: UUID, kind: str, dedupe_text: str) -> str:
    normalized = re.sub(r"\s+", " ", dedupe_text.strip().lower())
    return hashlib.sha256(f"{study_set_id}:{kind}:{normalized}".encode()).hexdigest()


def generate_items(
    db: Session,
    concept: Concept,
    kind: ItemKind,
    *,
    count: int = DEFAULT_COUNT_PER_KIND,
    include_notes: bool = True,
    progress: ProgressReporter | None = None,
) -> list[Item]:
    """Generate and persist new items of one kind for a concept."""
    progress = progress or NullProgress()

    grounding = retrieve_for_concept(db, concept, include_notes=include_notes)
    if not grounding:
        log.warning("No grounding context for concept %r; skipping generation", concept.name)
        return []

    context = format_grounding(grounding)
    siblings = _sibling_names(db, concept)
    existing = _existing_dedupe_texts(db, concept.id, kind)

    schema, list_key = ITEM_SCHEMAS[str(kind)]
    system = SYSTEM_PROMPTS[str(kind)]
    user = build_user_prompt(
        concept_name=concept.name,
        concept_summary=concept.summary,
        context=context,
        count=count,
        sibling_concepts=siblings,
        avoid=existing,
    )

    try:
        result = get_client().structured(
            model=settings.openrouter_model_generation,
            system=system,
            user=user,
            schema=schema,
            schema_name=f"{kind}_items",
            temperature=0.7,  # some variety, or every regeneration repeats itself
        )
    except LLMError as exc:
        raise GenerationError(f"Could not generate {kind} items for {concept.name}: {exc}") from exc

    progress.add_usage(result.usage.prompt_tokens, result.usage.completion_tokens)

    raw_items = result.data.get(list_key) or []
    normalized = [n for n in (_normalize(kind, raw) for raw in raw_items) if n is not None]
    if not normalized:
        return []

    return _persist(db, concept, normalized, grounding_ids=[g.chunk.id for g in grounding])


def _normalize(kind: ItemKind, raw: dict) -> NormalizedItem | None:
    """Validate and reshape one generated item. Returns None if unusable."""
    difficulty = max(1, min(5, int(raw.get("difficulty") or 3)))

    if kind == ItemKind.flashcard:
        front = (raw.get("front") or "").strip()
        back = (raw.get("back") or "").strip()
        if not front or not back:
            return None
        return NormalizedItem(
            kind=kind,
            payload={"front": front, "hint": (raw.get("hint") or None)},
            answer={"back": back},
            difficulty=difficulty,
            dedupe_text=front,
        )

    if kind == ItemKind.mcq:
        question = (raw.get("question") or "").strip()
        options = [str(o).strip() for o in raw.get("options") or [] if str(o).strip()]
        correct_index = raw.get("correct_index")
        # A malformed MCQ is unsalvageable: we cannot guess the intended answer.
        if not question or len(options) != 4 or not isinstance(correct_index, int):
            return None
        if not 0 <= correct_index < len(options):
            return None
        if len(set(o.lower() for o in options)) != len(options):
            return None
        return NormalizedItem(
            kind=kind,
            payload={"question": question, "options": options},
            answer={
                "correct_index": correct_index,
                "correct_option": options[correct_index],
                "explanation": (raw.get("explanation") or "").strip(),
            },
            difficulty=difficulty,
            dedupe_text=question,
        )

    if kind == ItemKind.fill_blank:
        prompt = (raw.get("prompt") or "").strip()
        answer = (raw.get("answer") or "").strip()
        if not prompt or not answer:
            return None
        prompt = _ensure_single_blank(prompt, answer)
        if prompt is None:
            return None
        accepted = {answer, *(str(a).strip() for a in raw.get("accepted_answers") or [])}
        return NormalizedItem(
            kind=kind,
            payload={"prompt": prompt},
            answer={
                "answer": answer,
                "accepted_answers": sorted(a for a in accepted if a),
            },
            difficulty=difficulty,
            dedupe_text=prompt,
        )

    if kind == ItemKind.conceptual:
        question = (raw.get("question") or "").strip()
        key_points = [str(p).strip() for p in raw.get("key_points") or [] if str(p).strip()]
        if not question or len(key_points) < 2:
            return None
        return NormalizedItem(
            kind=kind,
            payload={"question": question},
            answer={
                "key_points": key_points[:4],
                "model_answer": (raw.get("model_answer") or "").strip(),
            },
            difficulty=difficulty,
            dedupe_text=question,
        )

    if kind == ItemKind.match_pair:
        term = (raw.get("term") or "").strip()
        definition = (raw.get("definition") or "").strip()
        if not term or not definition:
            return None
        # A definition containing its own term makes the game trivial.
        if term.lower() in definition.lower():
            return None
        return NormalizedItem(
            kind=kind,
            payload={"term": term},
            answer={"definition": definition},
            difficulty=difficulty,
            dedupe_text=f"{term}|{definition}",
        )

    return None


BLANK = "_____"


def _ensure_single_blank(prompt: str, answer: str) -> str | None:
    """Normalize blank markers and require exactly one.

    Models drift between ___, ____, and [blank]; rather than reject those, fold
    them to the canonical marker. Zero or multiple blanks is a real failure.
    """
    normalized = re.sub(r"\[\s*blank\s*\]", BLANK, prompt, flags=re.I)
    normalized = re.sub(r"_{2,}", BLANK, normalized)

    count = normalized.count(BLANK)
    if count == 1:
        return normalized
    if count > 1:
        return None
    # No blank at all: try blanking the answer where it appears verbatim.
    pattern = re.compile(rf"\b{re.escape(answer)}\b", re.I)
    if pattern.search(normalized):
        return pattern.sub(BLANK, normalized, count=1)
    return None


def _sibling_names(db: Session, concept: Concept, limit: int = 12) -> list[str]:
    """Other concepts in the set, used as distractor fodder."""
    rows = db.execute(
        select(Concept.name)
        .where(
            Concept.study_set_id == concept.study_set_id,
            Concept.id != concept.id,
            Concept.is_active.is_(True),
        )
        .order_by(Concept.salience.desc())
        .limit(limit)
    ).scalars()
    return list(rows)


def _existing_dedupe_texts(db: Session, concept_id: UUID, kind: ItemKind) -> list[str]:
    items = db.execute(
        select(Item)
        .where(Item.concept_id == concept_id, Item.kind == str(kind), Item.retired_at.is_(None))
        .order_by(Item.created_at.desc())
        .limit(15)
    ).scalars()
    return [_display_text(i) for i in items]


def _display_text(item: Item) -> str:
    payload = item.payload or {}
    for key in ("front", "question", "prompt", "term"):
        if payload.get(key):
            return str(payload[key])
    return ""


def _persist(
    db: Session,
    concept: Concept,
    normalized: list[NormalizedItem],
    *,
    grounding_ids: list[UUID],
) -> list[Item]:
    client = get_client()

    # Hash dedupe first, so we only pay to embed things that might survive.
    fresh: list[NormalizedItem] = []
    seen_hashes: set[str] = set()
    for candidate in normalized:
        digest = content_hash(concept.study_set_id, str(candidate.kind), candidate.dedupe_text)
        if digest in seen_hashes:
            continue
        exists = db.execute(
            select(Item.id).where(
                Item.study_set_id == concept.study_set_id, Item.content_hash == digest
            )
        ).first()
        if exists:
            continue
        seen_hashes.add(digest)
        fresh.append(candidate)

    if not fresh:
        return []

    try:
        vectors, _ = client.embed([c.dedupe_text for c in fresh])
    except LLMError as exc:
        log.warning("Could not embed generated items (%s); storing without vectors", exc)
        vectors = [None] * len(fresh)

    created: list[Item] = []
    for candidate, vector in zip(fresh, vectors, strict=True):
        if vector is not None and _is_near_duplicate(db, concept, candidate.kind, vector):
            continue
        item = Item(
            study_set_id=concept.study_set_id,
            concept_id=concept.id,
            user_id=concept.user_id,
            kind=str(candidate.kind),
            payload=candidate.payload,
            answer=candidate.answer,
            difficulty=candidate.difficulty,
            grounding_chunk_ids=grounding_ids,
            content_hash=content_hash(
                concept.study_set_id, str(candidate.kind), candidate.dedupe_text
            ),
            embedding=vector,
        )
        db.add(item)
        created.append(item)

    db.flush()
    log.info("Generated %s %s items for %r", len(created), normalized[0].kind, concept.name)
    return created


def _is_near_duplicate(
    db: Session, concept: Concept, kind: ItemKind, vector: list[float]
) -> bool:
    distance = Item.embedding.cosine_distance(vector)
    row = db.execute(
        select(distance)
        .where(
            Item.concept_id == concept.id,
            Item.kind == str(kind),
            Item.embedding.is_not(None),
            Item.retired_at.is_(None),
        )
        .order_by(distance)
        .limit(1)
    ).first()
    if row is None:
        return False
    return (1.0 - float(row[0])) >= settings.item_duplicate_similarity


def ensure_items(
    db: Session,
    concept: Concept,
    kind: ItemKind,
    *,
    needed: int,
    include_notes: bool = True,
    progress: ProgressReporter | None = None,
) -> list[Item]:
    """Return at least `needed` items of a kind, generating more if the bank is short."""
    available = _available_items(db, concept.id, kind)
    if len(available) >= needed:
        return available

    for _ in range(MAX_GENERATION_ATTEMPTS):
        shortfall = needed - len(available)
        if shortfall <= 0:
            break
        try:
            created = generate_items(
                db,
                concept,
                kind,
                # Over-generate slightly; dedupe discards some every time.
                count=min(10, shortfall + 2),
                include_notes=include_notes,
                progress=progress,
            )
        except GenerationError as exc:
            log.warning("%s", exc)
            break
        if not created:
            break
        available = _available_items(db, concept.id, kind)

    return available


def _available_items(db: Session, concept_id: UUID, kind: ItemKind) -> list[Item]:
    """Unretired items, least recently shown first so rotation is natural."""
    return list(
        db.execute(
            select(Item)
            .where(
                Item.concept_id == concept_id,
                Item.kind == str(kind),
                Item.retired_at.is_(None),
            )
            .order_by(Item.times_shown.asc(), Item.last_shown_at.asc().nulls_first())
        ).scalars()
    )


def top_up_concept_items(
    db: Session,
    concept_id: UUID,
    *,
    kinds: list[ItemKind] | None = None,
    count_per_kind: int = DEFAULT_COUNT_PER_KIND,
    progress: ProgressReporter | None = None,
) -> int:
    """Background refill for a concept's item pool."""
    concept = db.get(Concept, concept_id)
    if concept is None:
        raise LookupError(f"Concept {concept_id} not found")

    kinds = kinds or list(ItemKind)
    progress = progress or NullProgress()
    progress.update(total=len(kinds), current=0, message=f"Generating items for {concept.name}")

    total = 0
    for index, kind in enumerate(kinds, start=1):
        try:
            total += len(
                generate_items(
                    db, concept, kind, count=count_per_kind, progress=progress
                )
            )
        except GenerationError as exc:
            log.warning("Top-up failed for %s/%s: %s", concept.name, kind, exc)
        progress.update(current=index)

    db.flush()
    return total


def mark_shown(db: Session, items: list[Item]) -> None:
    now = datetime.now(UTC)
    for item in items:
        item.times_shown += 1
        item.last_shown_at = now
    db.flush()
