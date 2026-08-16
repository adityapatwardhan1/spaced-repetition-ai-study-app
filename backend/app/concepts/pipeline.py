"""Concept extraction: map over chunks, reduce by similarity, merge across sources."""

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.jobs.queue import NullProgress, ProgressReporter
from app.llm import LLMError, get_client
from app.llm.schemas import CONCEPT_EXTRACTION_SCHEMA, CONCEPT_MERGE_SCHEMA
from app.models import (
    Chunk,
    Concept,
    ConceptEvidence,
    ConceptKind,
    ConceptState,
    Source,
    SourceKind,
    SourceStatus,
)
from app.retrieval import similar_concepts
from app.scheduling.fsrs import new_state_fields

log = logging.getLogger(__name__)

EXTRACTION_SYSTEM = """You extract the discrete concepts a study passage teaches.

Rules:
- A concept is a named idea a student could be quizzed on on its own: a term,
  technique, theorem, or process. "Support Vector Machine" is a concept;
  "the diagram on page 4" is not.
- Only extract concepts the passage actually explains or defines. Do not add
  concepts from your own knowledge, and do not extract something merely
  mentioned in passing.
- Use the passage's own terminology for names. Keep names short and canonical:
  no articles, no trailing punctuation, no full sentences.
- If the passage is front matter, a table of contents, references, or otherwise
  teaches nothing, return an empty list.
- Salience reflects how central the concept is to this passage, not how
  important it is in general.
- Respond with JSON only. Never use markdown bullets or prose."""

MERGE_SYSTEM = """You consolidate duplicate references to a single concept.

You are given several names and summaries that all refer to the same underlying
concept. Choose the clearest canonical name (prefer the spelled-out form over an
acronym unless the acronym is overwhelmingly standard), list the other surface
forms as aliases, and write one consolidated summary of at most two sentences.
Do not introduce information beyond the given summaries.
Respond with JSON only."""

# Extraction runs per chunk, so cap concurrency cost by skipping trivial chunks.
MIN_CHUNK_TOKENS_FOR_EXTRACTION = 30


@dataclass
class Candidate:
    name: str
    kind: str
    summary: str
    salience: float
    chunk_id: UUID
    embedding: list[float] | None = None

    @property
    def normalized(self) -> str:
        return normalize_name(self.name)


@dataclass
class Cluster:
    members: list[Candidate] = field(default_factory=list)
    centroid: list[float] | None = None
    existing: Concept | None = None

    @property
    def best_salience(self) -> float:
        return max((m.salience for m in self.members), default=0.5)


def normalize_name(name: str) -> str:
    """Fold case, accents, punctuation, and plurals so 'SVMs' matches 'svm'."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().strip()
    text = re.sub(r"^(the|a|an)\s+", "", text)
    text = re.sub(r"[^a-z0-9\s+#-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 3 and text.endswith("s") and not text.endswith("ss"):
        text = text[:-1]
    return text


def extract_concepts_for_source(
    db: Session,
    source_id: UUID,
    progress: ProgressReporter | None = None,
) -> list[Concept]:
    progress = progress or NullProgress()
    source = db.get(Source, source_id)
    if source is None:
        raise LookupError(f"Source {source_id} not found")

    try:
        source.status = SourceStatus.extracting
        db.flush()

        chunks = list(
            db.execute(
                select(Chunk).where(Chunk.source_id == source_id).order_by(Chunk.ordinal)
            ).scalars()
        )
        if not chunks:
            raise RuntimeError("Source has no chunks; run ingestion first")

        candidates = _map_chunks(chunks, source, progress)
        if not candidates:
            log.warning("No concepts extracted from %s", source.original_filename)
            source.status = SourceStatus.ready
            db.flush()
            return []

        progress.update(message=f"Consolidating {len(candidates)} candidates")
        _embed_candidates(candidates, progress)
        clusters = _cluster(candidates, db, source.study_set_id)

        progress.update(message=f"Writing {len(clusters)} concepts", total=len(clusters), current=0)
        concepts = []
        for index, cluster in enumerate(clusters, start=1):
            concepts.append(_persist_cluster(db, source, cluster, progress))
            progress.update(current=index)

        source.status = SourceStatus.ready
        db.flush()
        log.info(
            "Extracted %s concepts from %s", len(concepts), source.original_filename
        )
        return concepts

    except Exception as exc:
        # See ingest_source: recorded by the caller after rollback.
        exc.source_id = source_id  # type: ignore[attr-defined]
        raise


def _map_chunks(
    chunks: list[Chunk], source: Source, progress: ProgressReporter
) -> list[Candidate]:
    client = get_client()
    candidates: list[Candidate] = []
    eligible = [c for c in chunks if c.token_count >= MIN_CHUNK_TOKENS_FOR_EXTRACTION]
    progress.update(total=len(eligible), current=0, message="Reading passages")
    notes_boost = source.kind == SourceKind.notes

    for index, chunk in enumerate(eligible, start=1):
        try:
            result = client.structured(
                model=settings.openrouter_model_extraction,
                system=EXTRACTION_SYSTEM,
                user=f"Passage:\n\n{chunk.text}",
                schema=CONCEPT_EXTRACTION_SCHEMA,
                schema_name="concept_extraction",
                temperature=0.1,
            )
        except LLMError as exc:
            recovered = _candidates_from_markdown_list(
                getattr(exc, "raw_content", None) or "",
                chunk_id=chunk.id,
                notes_boost=notes_boost,
            )
            if recovered:
                log.info(
                    "Recovered %s concepts from non-JSON extraction on chunk %s",
                    len(recovered),
                    chunk.ordinal,
                )
                candidates.extend(recovered)
            else:
                log.warning("Extraction failed for chunk %s: %s", chunk.ordinal, exc)
            progress.update(current=index)
            continue

        progress.add_usage(result.usage.prompt_tokens, result.usage.completion_tokens)
        parsed = _candidates_from_payload(
            result.data, chunk_id=chunk.id, notes_boost=notes_boost
        )
        if not parsed:
            log.warning(
                "Extraction produced 0 candidates for chunk %s; sample=%s",
                chunk.ordinal,
                _payload_sample(result.data),
            )
        candidates.extend(parsed)
        progress.update(current=index)

    return candidates


_BULLET_RE = re.compile(r"^\s*[-*•]\s+(.+?)\s*$")
_NAME_KEYS = ("name", "concept", "title", "term", "label")
_SUMMARY_KEYS = ("one_line_summary", "summary", "description", "definition", "detail")
_KIND_KEYS = ("kind", "type", "category")
_MAX_PLAIN_LINE_CHARS = 120


def _candidates_from_payload(
    data,
    *,
    chunk_id: UUID,
    notes_boost: bool,
) -> list[Candidate]:
    """Accept the schema object, a bare list of objects, or a bare list of names."""
    if isinstance(data, dict):
        rows = data.get("concepts")
        if rows is None:
            # Some models nest under a single alternate key or dump the list at root.
            for key in ("items", "terms", "entities", "results"):
                if isinstance(data.get(key), list):
                    rows = data[key]
                    break
            else:
                rows = []
    elif isinstance(data, list):
        rows = data
    else:
        return []

    out: list[Candidate] = []
    for raw in rows or []:
        candidate = _candidate_from_row(raw, chunk_id=chunk_id, notes_boost=notes_boost)
        if candidate is not None:
            out.append(candidate)
    return out


def _candidate_from_row(
    raw,
    *,
    chunk_id: UUID,
    notes_boost: bool,
) -> Candidate | None:
    if isinstance(raw, str):
        name, summary = _split_name_summary(raw)
        if not name or len(name) > 200:
            return None
        return Candidate(
            name=name,
            kind=ConceptKind.other.value,
            summary=summary,
            salience=_salience(0.5, notes_boost),
            chunk_id=chunk_id,
        )
    if not isinstance(raw, dict):
        return None

    name = _first_str(raw, _NAME_KEYS)
    if not name:
        # Single-key objects like {"Entropy": "uncertainty measure"}
        known = set(_NAME_KEYS) | set(_SUMMARY_KEYS) | set(_KIND_KEYS) | {"salience"}
        if len(raw) == 1:
            key, value = next(iter(raw.items()))
            if isinstance(key, str) and key.strip() and key not in known:
                name = key.strip()
                summary = value.strip() if isinstance(value, str) else ""
                return Candidate(
                    name=name[:200],
                    kind=ConceptKind.other.value,
                    summary=summary,
                    salience=_salience(0.5, notes_boost),
                    chunk_id=chunk_id,
                )
        return None
    if len(name) > 200:
        return None

    summary = _first_str(raw, _SUMMARY_KEYS)
    kind = _coerce_kind(_first_str(raw, _KIND_KEYS) or None)
    try:
        salience = float(raw.get("salience") or 0.5)
    except (TypeError, ValueError):
        salience = 0.5
    return Candidate(
        name=name,
        kind=kind,
        summary=summary,
        salience=_salience(salience, notes_boost),
        chunk_id=chunk_id,
    )


def _first_str(raw: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and key == "name":
            return str(value)
    return ""


def _payload_sample(data) -> str:
    """Compact diagnostic for logs when parsing yields nothing."""
    try:
        if isinstance(data, dict):
            rows = data.get("concepts")
            if not isinstance(rows, list):
                return f"dict_keys={list(data.keys())[:8]!r}"
            if not rows:
                return "concepts=[]"
            first = rows[0]
            if isinstance(first, dict):
                return f"n={len(rows)} first_keys={list(first.keys())[:8]!r}"
            return f"n={len(rows)} first_type={type(first).__name__} first={repr(first)[:120]}"
        if isinstance(data, list):
            if not data:
                return "list=[]"
            first = data[0]
            if isinstance(first, dict):
                return f"list_n={len(data)} first_keys={list(first.keys())[:8]!r}"
            return f"list_n={len(data)} first_type={type(first).__name__}"
        return type(data).__name__
    except Exception:
        return "<unprintable>"


def _candidates_from_markdown_list(
    text: str,
    *,
    chunk_id: UUID,
    notes_boost: bool = False,
) -> list[Candidate]:
    """Best-effort recovery when a free model writes bullets or plain name lists."""
    out: list[Candidate] = []
    plain_lines: list[str] = []
    for line in (text or "").splitlines():
        match = _BULLET_RE.match(line)
        if match:
            name, summary = _split_name_summary(match.group(1))
            if not name or len(name) > 200:
                continue
            out.append(
                Candidate(
                    name=name,
                    kind=ConceptKind.other.value,
                    summary=summary,
                    salience=_salience(0.55, notes_boost),
                    chunk_id=chunk_id,
                )
            )
            continue
        stripped = line.strip().strip("`'\"")
        if stripped:
            plain_lines.append(stripped)

    # If there were no bullets, accept short one-name-per-line dumps.
    if out:
        return out
    for line in plain_lines:
        if len(line) > _MAX_PLAIN_LINE_CHARS or "\t" in line:
            continue
        # Skip obvious sentences.
        if line.endswith((".", "?", "!")) and len(line) > 60:
            continue
        name, summary = _split_name_summary(line)
        if not name or len(name) > 200:
            continue
        out.append(
            Candidate(
                name=name,
                kind=ConceptKind.other.value,
                summary=summary,
                salience=_salience(0.5, notes_boost),
                chunk_id=chunk_id,
            )
        )
    return out


def _split_name_summary(raw: str) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    if not text:
        return "", ""
    for sep in (": ", " — ", " - ", " – "):
        if sep in text:
            left, right = text.split(sep, 1)
            name = left.strip(" .;,-")
            summary = right.strip()
            if name:
                return name, summary
    # Truncate long prose bullets into a short name.
    if len(text) > 80:
        return text[:77].rstrip() + "...", text
    return text, ""


def _salience(value: float, notes_boost: bool) -> float:
    if notes_boost:
        return min(1.0, value * settings.notes_weight_boost)
    return value


def _coerce_kind(value: str | None) -> str:
    try:
        return ConceptKind(value or "other").value
    except ValueError:
        return ConceptKind.other.value


def _embed_candidates(candidates: list[Candidate], progress: ProgressReporter) -> None:
    client = get_client()
    # Embed name plus summary: the name alone is too short to separate
    # "regularization" in a stats chapter from the same word in an ML chapter.
    texts = [f"{c.name}. {c.summary}".strip() for c in candidates]
    vectors, usage = client.embed(texts)
    progress.add_usage(usage.prompt_tokens, usage.completion_tokens)
    for candidate, vector in zip(candidates, vectors, strict=True):
        candidate.embedding = vector


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _cluster(candidates: list[Candidate], db: Session, study_set_id: UUID) -> list[Cluster]:
    """Group candidates by name match or embedding similarity, then attach any
    existing concept in the study set so re-uploads extend one schedule."""
    threshold = settings.concept_merge_similarity
    clusters: list[Cluster] = []
    by_name: dict[str, Cluster] = {}

    for candidate in sorted(candidates, key=lambda c: -c.salience):
        key = candidate.normalized
        if key in by_name:
            _add_to_cluster(by_name[key], candidate)
            continue

        match = None
        if candidate.embedding is not None:
            for cluster in clusters:
                if cluster.centroid is None:
                    continue
                if _cosine(candidate.embedding, cluster.centroid) >= threshold:
                    match = cluster
                    break

        if match is not None:
            _add_to_cluster(match, candidate)
            by_name[key] = match
        else:
            cluster = Cluster(members=[candidate], centroid=list(candidate.embedding or []))
            clusters.append(cluster)
            by_name[key] = cluster

    for cluster in clusters:
        cluster.existing = _find_existing(db, study_set_id, cluster, threshold)
    return clusters


def _add_to_cluster(cluster: Cluster, candidate: Candidate) -> None:
    cluster.members.append(candidate)
    if candidate.embedding is None:
        return
    if not cluster.centroid:
        cluster.centroid = list(candidate.embedding)
        return
    n = len(cluster.members)
    cluster.centroid = [
        (old * (n - 1) + new) / n
        for old, new in zip(cluster.centroid, candidate.embedding, strict=True)
    ]


def _find_existing(
    db: Session, study_set_id: UUID, cluster: Cluster, threshold: float
) -> Concept | None:
    names = {m.normalized for m in cluster.members}
    exact = db.execute(
        select(Concept).where(
            Concept.study_set_id == study_set_id, Concept.normalized_name.in_(names)
        )
    ).scalars().first()
    if exact is not None:
        return exact

    if cluster.centroid:
        for concept, similarity in similar_concepts(
            db, study_set_id, cluster.centroid, limit=3
        ):
            if similarity >= threshold:
                return concept
    return None


def _persist_cluster(
    db: Session, source: Source, cluster: Cluster, progress: ProgressReporter
) -> Concept:
    canonical, aliases, kind, summary = _canonicalize(cluster, progress)
    concept = cluster.existing

    if concept is None:
        concept = Concept(
            study_set_id=source.study_set_id,
            user_id=source.user_id,
            name=canonical,
            normalized_name=normalize_name(canonical),
            aliases=aliases,
            summary=summary,
            kind=kind,
            salience=cluster.best_salience,
            embedding=cluster.centroid or None,
        )
        db.add(concept)
        db.flush()
        db.add(
            ConceptState(
                concept_id=concept.id,
                study_set_id=concept.study_set_id,
                user_id=concept.user_id,
                **new_state_fields(),
            )
        )
    else:
        # Existing concept keeps its name and schedule; new material only adds
        # aliases, fills a missing summary, and can raise salience.
        merged_aliases = list(dict.fromkeys([*concept.aliases, *aliases]))
        merged_aliases = [a for a in merged_aliases if normalize_name(a) != concept.normalized_name]
        concept.aliases = merged_aliases
        if not concept.summary and summary:
            concept.summary = summary
        concept.salience = max(concept.salience, cluster.best_salience)
        if concept.embedding is None and cluster.centroid:
            concept.embedding = cluster.centroid
        db.flush()
        _ensure_state(db, concept)

    existing_chunk_ids = {
        cid
        for cid in db.execute(
            select(ConceptEvidence.chunk_id).where(ConceptEvidence.concept_id == concept.id)
        ).scalars()
    }
    for member in cluster.members:
        if member.chunk_id in existing_chunk_ids:
            continue
        db.add(
            ConceptEvidence(
                concept_id=concept.id,
                chunk_id=member.chunk_id,
                weight=member.salience,
                user_id=concept.user_id,
            )
        )
        existing_chunk_ids.add(member.chunk_id)

    db.flush()
    return concept


def _canonicalize(
    cluster: Cluster, progress: ProgressReporter
) -> tuple[str, list[str], str, str]:
    members = cluster.members
    surface_forms = list(dict.fromkeys(m.name for m in members))
    best = max(members, key=lambda m: m.salience)

    if len(surface_forms) == 1:
        return best.name, [], best.kind, best.summary

    # Only pay for an LLM merge when the surface forms genuinely differ.
    listing = "\n".join(f"- {m.name}: {m.summary}" for m in members[:12])
    try:
        result = get_client().structured(
            model=settings.openrouter_model_extraction,
            system=MERGE_SYSTEM,
            user=f"These all refer to one concept:\n\n{listing}",
            schema=CONCEPT_MERGE_SCHEMA,
            schema_name="concept_merge",
            temperature=0.1,
        )
        progress.add_usage(result.usage.prompt_tokens, result.usage.completion_tokens)
        data = result.data if isinstance(result.data, dict) else {}
        canonical = (data.get("canonical_name") or best.name).strip()
        aliases = [
            a.strip()
            for a in data.get("aliases", [])
            if isinstance(a, str) and a.strip() and normalize_name(a) != normalize_name(canonical)
        ]
        return (
            canonical,
            list(dict.fromkeys(aliases)),
            _coerce_kind(data.get("kind")),
            (data.get("summary") or best.summary).strip(),
        )
    except LLMError as exc:
        log.warning("Concept merge failed for %r, falling back to most salient: %s", best.name, exc)
        aliases = [f for f in surface_forms if normalize_name(f) != best.normalized]
        return best.name, aliases, best.kind, best.summary


def _ensure_state(db: Session, concept: Concept) -> ConceptState:
    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == concept.id)
    ).scalar_one_or_none()
    if state is None:
        state = ConceptState(
            concept_id=concept.id,
            study_set_id=concept.study_set_id,
            user_id=concept.user_id,
            **new_state_fields(),
        )
        db.add(state)
        db.flush()
    return state


def merge_concepts(db: Session, keep_id: UUID, merge_id: UUID) -> Concept:
    """Fold one concept into another, combining evidence and history.

    The surviving schedule takes the weaker of the two states: if you know one
    framing of an idea but not the other, you do not know the idea.
    """
    keep = db.get(Concept, keep_id)
    merge = db.get(Concept, merge_id)
    if keep is None or merge is None:
        raise LookupError("Concept not found")
    if keep.id == merge.id:
        raise ValueError("Cannot merge a concept into itself")
    if keep.study_set_id != merge.study_set_id:
        raise ValueError("Concepts belong to different study sets")

    keep.aliases = list(
        dict.fromkeys([*keep.aliases, merge.name, *merge.aliases])
    )
    keep.aliases = [a for a in keep.aliases if normalize_name(a) != keep.normalized_name]
    keep.salience = max(keep.salience, merge.salience)
    if not keep.summary:
        keep.summary = merge.summary

    existing_chunks = {
        cid
        for cid in db.execute(
            select(ConceptEvidence.chunk_id).where(ConceptEvidence.concept_id == keep.id)
        ).scalars()
    }
    for evidence in db.execute(
        select(ConceptEvidence).where(ConceptEvidence.concept_id == merge.id)
    ).scalars():
        if evidence.chunk_id in existing_chunks:
            db.delete(evidence)
        else:
            evidence.concept_id = keep.id

    from app.models import Attempt, Item, ReviewLogEntry

    for model in (Item, Attempt, ReviewLogEntry):
        for row in db.execute(select(model).where(model.concept_id == merge.id)).scalars():
            row.concept_id = keep.id

    keep_state = _ensure_state(db, keep)
    merge_state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == merge.id)
    ).scalar_one_or_none()

    if merge_state is not None:
        keep_state.mastery_level = min(keep_state.mastery_level, merge_state.mastery_level)
        keep_state.due_at = min(keep_state.due_at, merge_state.due_at)
        keep_state.stability = _min_optional(keep_state.stability, merge_state.stability)
        keep_state.difficulty = _max_optional(keep_state.difficulty, merge_state.difficulty)
        keep_state.reps += merge_state.reps
        keep_state.lapses += merge_state.lapses
        keep_state.total_attempts += merge_state.total_attempts
        keep_state.correct_attempts += merge_state.correct_attempts
        keep_state.recent_accuracy = (
            keep_state.correct_attempts / keep_state.total_attempts
            if keep_state.total_attempts
            else 0.0
        )
        keep_state.last_tested_at = _max_datetime(
            keep_state.last_tested_at, merge_state.last_tested_at
        )
        keep_state.last_review = _max_datetime(keep_state.last_review, merge_state.last_review)
        keep_state.fsrs_state = max(keep_state.fsrs_state, merge_state.fsrs_state)

    db.delete(merge)
    db.flush()
    return keep


def _min_optional(a: float | None, b: float | None) -> float | None:
    values = [v for v in (a, b) if v is not None]
    return min(values) if values else None


def _max_optional(a: float | None, b: float | None) -> float | None:
    values = [v for v in (a, b) if v is not None]
    return max(values) if values else None


def _max_datetime(a: datetime | None, b: datetime | None) -> datetime | None:
    values = [v for v in (a, b) if v is not None]
    return max(values) if values else None


def now() -> datetime:
    return datetime.now(UTC)
