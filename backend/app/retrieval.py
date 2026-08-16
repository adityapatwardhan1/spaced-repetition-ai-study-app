"""Vector retrieval shared by concept dedupe and grounded item generation.

Grounding is deliberately compact: free OpenRouter models lose the plot when
prompts dump whole chapters. Prefer a few high-signal, labeled passages over
a long context window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Chunk, Concept, ConceptEvidence, Source, SourceKind

_WHITESPACE = re.compile(r"\s+")


@dataclass
class ScoredChunk:
    chunk: Chunk
    score: float
    from_evidence: bool = False


def similar_concepts(
    db: Session,
    study_set_id: UUID,
    embedding: list[float],
    *,
    limit: int = 5,
    exclude_id: UUID | None = None,
) -> list[tuple[Concept, float]]:
    """Nearest existing concepts by cosine similarity, most similar first."""
    distance = Concept.embedding.cosine_distance(embedding)
    stmt = (
        select(Concept, distance.label("distance"))
        .where(
            Concept.study_set_id == study_set_id,
            Concept.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(limit)
    )
    if exclude_id is not None:
        stmt = stmt.where(Concept.id != exclude_id)
    return [(concept, 1.0 - float(dist)) for concept, dist in db.execute(stmt).all()]


def retrieve_for_concept(
    db: Session,
    concept: Concept,
    *,
    top_k: int | None = None,
    include_notes: bool = True,
) -> list[ScoredChunk]:
    """Grounding context for a concept.

    Evidence chunks (the passages the concept was extracted from) are always
    included; vector search fills the rest so generation sees related material
    the extractor did not directly cite. Notes outrank textbook prose because
    they signal what the learner actually cares about.
    """
    top_k = top_k or settings.retrieval_top_k
    results: dict[UUID, ScoredChunk] = {}

    evidence_rows = db.execute(
        select(Chunk, ConceptEvidence.weight)
        .join(ConceptEvidence, ConceptEvidence.chunk_id == Chunk.id)
        .where(ConceptEvidence.concept_id == concept.id)
        .order_by(ConceptEvidence.weight.desc())
        .limit(top_k)
    ).all()
    for chunk, weight in evidence_rows:
        results[chunk.id] = ScoredChunk(chunk=chunk, score=1.0 + float(weight), from_evidence=True)

    if concept.embedding is not None and len(results) < top_k:
        distance = Chunk.embedding.cosine_distance(concept.embedding)
        stmt = (
            select(Chunk, distance.label("distance"), Source.kind)
            .join(Source, Source.id == Chunk.source_id)
            .where(
                Chunk.study_set_id == concept.study_set_id,
                Chunk.embedding.is_not(None),
            )
            .order_by(distance)
            .limit(top_k * 3)
        )
        if not include_notes:
            stmt = stmt.where(Source.kind != SourceKind.notes)

        for chunk, dist, source_kind in db.execute(stmt).all():
            if chunk.id in results:
                continue
            score = 1.0 - float(dist)
            if source_kind == SourceKind.notes:
                score *= settings.notes_weight_boost
            results[chunk.id] = ScoredChunk(chunk=chunk, score=score)

    ranked = sorted(results.values(), key=lambda r: r.score, reverse=True)
    return pack_grounding(ranked[:top_k], min_score=settings.retrieval_min_score)[:top_k]


def pack_grounding(
    chunks: list[ScoredChunk],
    *,
    min_score: float | None = None,
) -> list[ScoredChunk]:
    """Drop low-signal vector hits; evidence always survives."""
    threshold = settings.retrieval_min_score if min_score is None else min_score
    kept: list[ScoredChunk] = []
    for scored in chunks:
        if scored.from_evidence or scored.score >= threshold:
            kept.append(scored)
    return kept


def format_grounding(
    chunks: list[ScoredChunk],
    *,
    max_chars: int | None = None,
    max_chars_per_chunk: int | None = None,
    min_score: float | None = None,
) -> str:
    """Render retrieved chunks as numbered, citable context under a tight budget.

    Chunks are packed (evidence always kept; weak vector hits dropped) and then
    taken highest-score-first so a small char budget never wastes space on noise.
    """
    budget = settings.grounding_max_chars if max_chars is None else max_chars
    per_chunk = (
        settings.grounding_max_chars_per_chunk
        if max_chars_per_chunk is None
        else max_chars_per_chunk
    )
    ordered = sorted(
        pack_grounding(chunks, min_score=min_score),
        key=lambda r: r.score,
        reverse=True,
    )
    parts: list[str] = []

    for index, scored in enumerate(ordered, start=1):
        meta = scored.chunk.meta or {}
        location = " > ".join(meta.get("heading_path") or []) or "untitled section"
        page = meta.get("page")
        label = f"[{index}] {location}" + (f" (page {page})" if page else "")

        used = len("\n\n---\n\n".join(parts)) if parts else 0
        joiner = len("\n\n---\n\n") if parts else 0
        leftover = budget - used - joiner - len(label) - 1
        if leftover <= 0:
            break

        body = _collapse_whitespace(scored.chunk.text)
        body = _truncate_words(body, min(per_chunk, leftover))
        if not body:
            break

        block = f"{label}\n{body}"
        projected = len("\n\n---\n\n".join([*parts, block]))
        if projected > budget:
            break
        parts.append(block)

    return "\n\n---\n\n".join(parts)


def _collapse_whitespace(text: str) -> str:
    return _WHITESPACE.sub(" ", (text or "").strip())


def _truncate_words(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-")
