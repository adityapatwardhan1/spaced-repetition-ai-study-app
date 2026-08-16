"""Which concepts a session should cover.

Priority is due-first by ascending retrievability, then never-tested by salience,
then lowest mastery. This is what makes well-known concepts appear rarely: FSRS
stretches their intervals, so they stop being due and never reach the front.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Concept, ConceptState
from app.scheduling.fsrs import retrievability


@dataclass
class SelectedConcept:
    concept: Concept
    state: ConceptState
    reason: str  # "due" | "new" | "weakest"
    retrievability: float


def select_concepts(
    db: Session,
    study_set_id: UUID,
    *,
    limit: int,
    concept_ids: list[UUID] | None = None,
    at: datetime | None = None,
) -> list[SelectedConcept]:
    now = at or datetime.now(UTC)

    stmt = (
        select(Concept, ConceptState)
        .join(ConceptState, ConceptState.concept_id == Concept.id)
        .where(Concept.study_set_id == study_set_id, Concept.is_active.is_(True))
    )
    if concept_ids:
        stmt = stmt.where(Concept.id.in_(concept_ids))

    rows = db.execute(stmt).all()
    if not rows:
        return []

    due: list[SelectedConcept] = []
    new: list[SelectedConcept] = []
    rest: list[SelectedConcept] = []

    for concept, state in rows:
        recall = retrievability(state, now)
        if state.reps == 0:
            new.append(SelectedConcept(concept, state, "new", recall))
        elif state.due_at <= now:
            due.append(SelectedConcept(concept, state, "due", recall))
        else:
            rest.append(SelectedConcept(concept, state, "weakest", recall))

    due.sort(key=lambda s: (s.retrievability, -s.concept.salience))
    new.sort(key=lambda s: -s.concept.salience)
    rest.sort(key=lambda s: (s.state.mastery_level, -s.concept.salience))

    # An explicit concept selection means the user asked for those specifically,
    # so ordering still applies but nothing is filtered out by scheduling.
    ordered = [*due, *new, *rest]
    return ordered[:limit]


def spread_questions(
    selected: list[SelectedConcept], total: int, *, max_per_concept: int = 3
) -> list[SelectedConcept]:
    """Allocate question slots round-robin so one concept cannot dominate a quiz."""
    if not selected or total <= 0:
        return []

    allocation: list[SelectedConcept] = []
    counts = {s.concept.id: 0 for s in selected}

    while len(allocation) < total:
        progressed = False
        for candidate in selected:
            if len(allocation) >= total:
                break
            if counts[candidate.concept.id] >= max_per_concept:
                continue
            allocation.append(candidate)
            counts[candidate.concept.id] += 1
            progressed = True
        if not progressed:
            # Every concept hit the per-concept cap; the pool is simply too small.
            break

    return allocation


def concepts_needing_items(
    db: Session, study_set_id: UUID, *, threshold: int = 3
) -> list[UUID]:
    """Concepts whose unseen item pool is running low, for background top-up."""
    from sqlalchemy import func

    from app.models import Item

    counts = dict(
        db.execute(
            select(Item.concept_id, func.count())
            .where(Item.study_set_id == study_set_id, Item.retired_at.is_(None))
            .group_by(Item.concept_id)
        ).all()
    )
    concept_ids = db.execute(
        select(Concept.id).where(
            Concept.study_set_id == study_set_id, Concept.is_active.is_(True)
        )
    ).scalars()
    return [cid for cid in concept_ids if counts.get(cid, 0) < threshold]
