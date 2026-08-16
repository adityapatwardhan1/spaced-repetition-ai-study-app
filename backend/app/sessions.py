"""Session construction and answer recording.

Building a session means picking concepts, making sure the item bank can cover
them, and freezing an ordered plan of item ids so the player is a simple walk
rather than a fresh scheduling decision on every question.
"""

import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.generate import ensure_items, mark_shown
from app.generate.pipeline import generate_items
from app.grading import GradeResult, grade
from app.models import (
    MODE_ITEM_KINDS,
    Attempt,
    BankMode,
    Concept,
    ConceptState,
    Item,
    ItemKind,
    SessionMode,
    StudySession,
)
from app.scheduling import (
    review,
    score_to_rating,
    select_concepts,
    spread_questions,
    to_review_log,
)
from app.scheduling.fsrs import compute_mastery

log = logging.getLogger(__name__)

DEFAULT_SIZES = {
    SessionMode.quiz: 20,
    SessionMode.flashcards: 20,
    SessionMode.match: 8,
    SessionMode.learn: 10,
}

# Quiz composition: mixed by design, so a session tests recall, recognition,
# and explanation rather than only one of them.
DEFAULT_QUIZ_COMPOSITION = {
    ItemKind.mcq: 8,
    ItemKind.fill_blank: 6,
    ItemKind.conceptual: 6,
}

MAX_PER_CONCEPT = 3
MATCH_MIN_PAIRS = 6
MATCH_MAX_PAIRS = 10
LEARN_MASTERED_STREAK = 2
LEARN_PASS_SCORE = 0.8


class SessionError(RuntimeError):
    pass


@dataclass
class BuiltSession:
    session: StudySession
    items: list[Item]


@dataclass
class BankPlan:
    from_bank: int
    to_generate: int


def bank_plan(mode: BankMode, *, wanted: int, bank_available: int) -> BankPlan:
    """How many items to draw vs generate for a requested count."""
    wanted = max(0, wanted)
    available = max(0, bank_available)
    if mode == BankMode.bank:
        return BankPlan(from_bank=min(wanted, available), to_generate=0)
    if mode == BankMode.fresh:
        return BankPlan(from_bank=0, to_generate=wanted)
    # mixed: half from bank (floor), half generated; if the bank is short,
    # take what it has and generate the remainder so the session still fills.
    from_bank_target = wanted // 2
    from_bank = min(from_bank_target, available)
    to_generate = wanted - from_bank
    return BankPlan(from_bank=from_bank, to_generate=to_generate)


def create_session(
    db: Session,
    study_set_id: UUID,
    *,
    mode: SessionMode,
    size: int | None = None,
    concept_ids: list[UUID] | None = None,
    include_notes: bool = True,
    composition: dict[str, int] | None = None,
    bank_mode: BankMode = BankMode.bank,
    regenerate: bool = False,
) -> BuiltSession:
    size = size or DEFAULT_SIZES[mode]
    effective = BankMode.fresh if regenerate else bank_mode

    # Flashcards: never silently regenerate. bank is the default; fresh only
    # when the user asked (regenerate / bank_mode=fresh).
    if mode == SessionMode.flashcards and effective not in (BankMode.bank, BankMode.fresh):
        effective = BankMode.bank

    if mode == SessionMode.match:
        size = max(MATCH_MIN_PAIRS, min(MATCH_MAX_PAIRS, size))
        concept_budget = size
    else:
        # Spread a quiz across roughly size/3 concepts, within sane bounds.
        concept_budget = max(1, min(size, -(-size // MAX_PER_CONCEPT) + 4))

    selected = select_concepts(
        db, study_set_id, limit=concept_budget, concept_ids=concept_ids
    )
    if not selected:
        raise SessionError(
            "This study set has no concepts yet. Upload a source and wait for "
            "ingestion to finish before studying."
        )

    if mode == SessionMode.match:
        items = _build_match(db, selected, size, include_notes)
    elif mode == SessionMode.quiz:
        items = _build_quiz(db, selected, size, composition, include_notes, effective)
    elif mode == SessionMode.flashcards:
        items = _build_single_kind(
            db, selected, size, ItemKind.flashcard, include_notes, effective
        )
    else:
        items = _build_learn(db, selected, size, include_notes)

    if not items:
        if mode == SessionMode.flashcards and effective == BankMode.bank:
            raise SessionError(
                "No flashcards in the bank yet. Turn on regenerate to generate "
                "a new flashcard set, or generate items for a concept first."
            )
        raise SessionError(
            "Could not build a session from the item bank. Try a different "
            "bank mode, or check that OPENROUTER_API_KEY is set so new items "
            "can be generated."
        )

    session = StudySession(
        study_set_id=study_set_id,
        mode=str(mode),
        config={
            "size": size,
            "include_notes": include_notes,
            "composition": composition,
            "bank_mode": str(effective),
            "regenerate": regenerate,
            "requested_concept_ids": [str(c) for c in concept_ids] if concept_ids else None,
        },
        started_at=datetime.now(UTC),
        concept_ids=list(dict.fromkeys(i.concept_id for i in items)),
        item_ids=[i.id for i in items],
        cursor=0,
    )
    db.add(session)
    db.flush()
    mark_shown(db, items)
    return BuiltSession(session=session, items=items)


def _build_quiz(
    db: Session,
    selected,
    size: int,
    composition: dict[str, int] | None,
    include_notes: bool,
    bank_mode: BankMode,
) -> list[Item]:
    counts = _resolve_composition(size, composition)
    chosen: list[Item] = []

    for kind, wanted in counts.items():
        if wanted <= 0:
            continue
        chosen.extend(_gather(db, selected, kind, wanted, include_notes, bank_mode))

    # If one kind came up short, backfill from the others so a quiz still has
    # the requested number of questions — still respecting bank_mode.
    if len(chosen) < size:
        taken = {i.id for i in chosen}
        for kind in (ItemKind.mcq, ItemKind.fill_blank, ItemKind.conceptual):
            if len(chosen) >= size:
                break
            extra = [
                i
                for i in _gather(
                    db, selected, kind, size - len(chosen), include_notes, bank_mode
                )
                if i.id not in taken
            ]
            chosen.extend(extra)
            taken.update(i.id for i in extra)

    random.shuffle(chosen)
    return chosen[:size]


def _resolve_composition(size: int, composition: dict[str, int] | None) -> dict[ItemKind, int]:
    if composition:
        resolved = {}
        for key, value in composition.items():
            try:
                resolved[ItemKind(key)] = max(0, int(value))
            except ValueError:
                continue
        if resolved:
            return resolved

    if size == 20:
        return dict(DEFAULT_QUIZ_COMPOSITION)

    # Preserve the 8:6:6 ratio at other sizes, giving any remainder to MCQ.
    total = sum(DEFAULT_QUIZ_COMPOSITION.values())
    scaled = {k: size * v // total for k, v in DEFAULT_QUIZ_COMPOSITION.items()}
    scaled[ItemKind.mcq] += size - sum(scaled.values())
    return scaled


def _build_single_kind(
    db: Session,
    selected,
    size: int,
    kind: ItemKind,
    include_notes: bool,
    bank_mode: BankMode,
) -> list[Item]:
    items = _gather(db, selected, kind, size, include_notes, bank_mode)
    random.shuffle(items)
    return items[:size]


def _build_learn(db: Session, selected, size: int, include_notes: bool) -> list[Item]:
    """Learn mode alternates recall and explanation for one concept at a time."""
    items: list[Item] = []
    for candidate in selected:
        if len(items) >= size:
            break
        for kind in MODE_ITEM_KINDS[SessionMode.learn]:
            got = _gather_ensured(db, [candidate], kind, 1, include_notes)
            if got:
                items.append(got[0])
                break
    return items[:size]


def _build_match(db: Session, selected, size: int, include_notes: bool) -> list[Item]:
    items = _gather_ensured(db, selected, ItemKind.match_pair, size, include_notes)
    # Fewer than the minimum makes for a trivial board.
    if len(items) < MATCH_MIN_PAIRS:
        return items
    random.shuffle(items)
    return items[:size]


def _gather_ensured(
    db: Session, selected, kind: ItemKind, wanted: int, include_notes: bool
) -> list[Item]:
    """Legacy gather: top up the bank via ensure_items when short (match/learn)."""
    if wanted <= 0 or not selected:
        return []

    plan = spread_questions(selected, wanted, max_per_concept=MAX_PER_CONCEPT)
    need_per_concept: dict[UUID, int] = {}
    for entry in plan:
        need_per_concept[entry.concept.id] = need_per_concept.get(entry.concept.id, 0) + 1

    gathered: list[Item] = []
    for entry in selected:
        need = need_per_concept.get(entry.concept.id, 0)
        if need <= 0:
            continue
        pool = ensure_items(
            db, entry.concept, kind, needed=need, include_notes=include_notes
        )
        gathered.extend(pool[:need])

    return gathered


def _gather(
    db: Session,
    selected,
    kind: ItemKind,
    wanted: int,
    include_notes: bool,
    bank_mode: BankMode,
) -> list[Item]:
    """Pull `wanted` items of one kind under an explicit bank_mode."""
    if wanted <= 0 or not selected:
        return []

    plan = spread_questions(selected, wanted, max_per_concept=MAX_PER_CONCEPT)
    need_per_concept: dict[UUID, int] = {}
    for entry in plan:
        need_per_concept[entry.concept.id] = need_per_concept.get(entry.concept.id, 0) + 1

    gathered: list[Item] = []
    for entry in selected:
        need = need_per_concept.get(entry.concept.id, 0)
        if need <= 0:
            continue
        gathered.extend(
            _gather_for_concept(db, entry.concept, kind, need, include_notes, bank_mode)
        )

    return gathered


def _gather_for_concept(
    db: Session,
    concept,
    kind: ItemKind,
    needed: int,
    include_notes: bool,
    bank_mode: BankMode,
) -> list[Item]:
    from app.generate.pipeline import _available_items

    available = _available_items(db, concept.id, kind)
    plan = bank_plan(bank_mode, wanted=needed, bank_available=len(available))

    chosen: list[Item] = []
    if plan.from_bank:
        # Keep least-recently-shown order from _available_items so rotation works.
        chosen.extend(available[: plan.from_bank])

    if plan.to_generate > 0:
        try:
            created = generate_items(
                db,
                concept,
                kind,
                count=min(10, plan.to_generate + 2),
                include_notes=include_notes,
            )
        except Exception as exc:
            log.warning("Generation failed for %s/%s: %s", concept.name, kind, exc)
            created = []
        # Prefer brand-new items for the "generate" half; fall back to bank
        # leftovers only for mixed when generation under-delivers.
        fresh = [i for i in created if i.id not in {c.id for c in chosen}]
        chosen.extend(fresh[: plan.to_generate])
        if len(chosen) < needed and bank_mode == BankMode.mixed:
            leftovers = [i for i in available if i.id not in {c.id for c in chosen}]
            chosen.extend(leftovers[: needed - len(chosen)])

    return chosen[:needed]


def current_item(db: Session, session: StudySession) -> Item | None:
    if session.cursor >= len(session.item_ids):
        return None
    return db.get(Item, session.item_ids[session.cursor])


def record_attempt(
    db: Session,
    session: StudySession,
    item: Item,
    *,
    response_text: str | None = None,
    selected_index: int | None = None,
    self_rating: int | None = None,
    latency_ms: int | None = None,
) -> tuple[Attempt, GradeResult, object]:
    """Grade an answer, persist it, and advance the concept's schedule."""
    result = grade(
        db,
        item,
        response_text=response_text,
        selected_index=selected_index,
        self_rating=self_rating,
    )

    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == item.concept_id)
    ).scalar_one_or_none()
    if state is None:
        raise SessionError(f"Concept {item.concept_id} has no scheduling state")

    rating = (
        score_to_rating(result.score, latency_ms)
        if self_rating is None
        else _rating_from_self(self_rating)
    )
    outcome, log_entry = review(
        state, result.score, latency_ms=latency_ms, rating=rating
    )
    db.add(to_review_log(item.concept_id, log_entry))

    attempt = Attempt(
        session_id=session.id,
        item_id=item.id,
        concept_id=item.concept_id,
        # Set here rather than by the column default: now() is the transaction
        # timestamp, so several attempts recorded in one transaction would be
        # indistinguishable and learn mode's streak check would read them in an
        # arbitrary order.
        created_at=outcome.review_datetime,
        user_response={
            "text": response_text,
            "selected_index": selected_index,
            "self_rating": self_rating,
        },
        score=result.score,
        is_correct=result.is_correct,
        grader=str(result.grader),
        judge_rationale=result.rationale,
        judge_missing_points=result.missing_points,
        fsrs_rating=int(outcome.rating),
        latency_ms=latency_ms,
    )
    db.add(attempt)

    session.cursor = min(session.cursor + 1, len(session.item_ids))
    db.flush()
    return attempt, result, outcome


def _rating_from_self(self_rating: int):
    from fsrs import Rating

    return Rating(max(1, min(4, self_rating)))


def override_attempt(db: Session, attempt: Attempt, *, is_correct: bool) -> Attempt:
    """Apply the user's correction and re-run scheduling from the original state.

    The original review already moved the schedule, so this reverses that step by
    replaying the concept's full log history with the corrected rating.
    """
    from fsrs import Rating

    from app.models import ReviewLogEntry
    from app.scheduling.fsrs import from_review_log_rows, replay

    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == attempt.concept_id)
    ).scalar_one_or_none()
    if state is None:
        raise SessionError("Concept has no scheduling state")

    new_score = 1.0 if is_correct else 0.0
    new_rating = Rating.Easy if is_correct else Rating.Again

    # Correct the stored log for this attempt, then replay the whole history.
    last_log = db.execute(
        select(ReviewLogEntry)
        .where(ReviewLogEntry.concept_id == attempt.concept_id)
        .order_by(ReviewLogEntry.review_datetime.desc())
        .limit(1)
    ).scalar_one_or_none()
    if last_log is not None:
        last_log.rating = int(new_rating)
        db.flush()

    if attempt.is_correct != is_correct:
        state.correct_attempts += 1 if is_correct else -1
        state.correct_attempts = max(0, state.correct_attempts)
    state.recent_accuracy = (
        state.correct_attempts / state.total_attempts if state.total_attempts else 0.0
    )

    logs = from_review_log_rows(
        db.execute(
            select(ReviewLogEntry)
            .where(ReviewLogEntry.concept_id == attempt.concept_id)
            .order_by(ReviewLogEntry.review_datetime)
        ).scalars()
    )
    if logs:
        replay(state, logs)
    state.mastery_level = compute_mastery(state)

    attempt.score = new_score
    attempt.is_correct = is_correct
    attempt.grader = "override"
    attempt.fsrs_rating = int(new_rating)
    attempt.was_overridden = True
    db.flush()
    return attempt


def should_repeat(db: Session, session: StudySession, attempt: Attempt) -> bool:
    """Learn mode keeps a concept in rotation until two good answers in a row."""
    if SessionMode(session.mode) != SessionMode.learn:
        return False
    if attempt.score >= LEARN_PASS_SCORE:
        recent = list(
            db.execute(
                select(Attempt)
                .where(
                    Attempt.session_id == session.id,
                    Attempt.concept_id == attempt.concept_id,
                )
                .order_by(Attempt.created_at.desc())
                .limit(LEARN_MASTERED_STREAK)
            ).scalars()
        )
        if len(recent) >= LEARN_MASTERED_STREAK and all(
            a.score >= LEARN_PASS_SCORE for a in recent
        ):
            return False
    return True


def requeue_item(session: StudySession, item_id: UUID) -> None:
    """Push an item back into the plan a few slots ahead, spacing the retry."""
    ids = list(session.item_ids)
    insert_at = min(len(ids), session.cursor + 2)
    ids.insert(insert_at, item_id)
    session.item_ids = ids


def concept_names(db: Session, concept_ids: list[UUID]) -> dict[UUID, str]:
    if not concept_ids:
        return {}
    rows = db.execute(
        select(Concept.id, Concept.name).where(Concept.id.in_(concept_ids))
    ).all()
    return {cid: name for cid, name in rows}
