from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.study_sets import get_study_set
from app.concepts import merge_concepts, normalize_name
from app.db import get_db
from app.jobs.queue import enqueue
from app.models import Attempt, Concept, ConceptState, Item, JobKind, StudySet
from app.scheduling.fsrs import retrievability
from app.schemas.concept import (
    ConceptMerge,
    ConceptOut,
    ConceptUpdate,
    DueForecastDay,
    MasteryBucket,
    StudySetStats,
)

router = APIRouter(tags=["concepts"])

FORECAST_DAYS = 14
WEAKEST_LIMIT = 8


def _to_out(concept: Concept, state: ConceptState | None, item_count: int = 0) -> ConceptOut:
    now = datetime.now(UTC)
    return ConceptOut(
        id=concept.id,
        study_set_id=concept.study_set_id,
        name=concept.name,
        aliases=concept.aliases,
        summary=concept.summary,
        kind=concept.kind,
        salience=concept.salience,
        is_active=concept.is_active,
        mastery_level=state.mastery_level if state else 1,
        last_tested_at=state.last_tested_at if state else None,
        due_at=state.due_at if state else None,
        retrievability=retrievability(state, now) if state else None,
        is_due=bool(state and state.due_at <= now),
        reps=state.reps if state else 0,
        lapses=state.lapses if state else 0,
        total_attempts=state.total_attempts if state else 0,
        recent_accuracy=state.recent_accuracy if state else 0.0,
        item_count=item_count,
    )


def _item_counts(db: Session, study_set_id: UUID) -> dict[UUID, int]:
    return dict(
        db.execute(
            select(Item.concept_id, func.count())
            .where(Item.study_set_id == study_set_id, Item.retired_at.is_(None))
            .group_by(Item.concept_id)
        ).all()
    )


@router.get("/api/study-sets/{study_set_id}/concepts", response_model=list[ConceptOut])
def list_concepts(
    include_inactive: bool = Query(default=False),
    sort: str = Query(default="mastery", pattern="^(mastery|name|due|salience)$"),
    study_set: StudySet = Depends(get_study_set),
    db: Session = Depends(get_db),
) -> list[ConceptOut]:
    stmt = (
        select(Concept, ConceptState)
        .outerjoin(ConceptState, ConceptState.concept_id == Concept.id)
        .where(Concept.study_set_id == study_set.id)
    )
    if not include_inactive:
        stmt = stmt.where(Concept.is_active.is_(True))

    counts = _item_counts(db, study_set.id)
    rows = [_to_out(c, s, counts.get(c.id, 0)) for c, s in db.execute(stmt).all()]

    if sort == "name":
        rows.sort(key=lambda r: r.name.lower())
    elif sort == "due":
        rows.sort(key=lambda r: (r.due_at is None, r.due_at))
    elif sort == "salience":
        rows.sort(key=lambda r: -r.salience)
    else:
        rows.sort(key=lambda r: (r.mastery_level, -r.salience))
    return rows


@router.get("/api/concepts/{concept_id}", response_model=ConceptOut)
def get_concept(concept_id: UUID, db: Session = Depends(get_db)) -> ConceptOut:
    concept = db.get(Concept, concept_id)
    if concept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Concept not found")
    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == concept.id)
    ).scalar_one_or_none()
    count = db.scalar(
        select(func.count()).select_from(Item).where(Item.concept_id == concept.id)
    )
    return _to_out(concept, state, count or 0)


@router.patch("/api/concepts/{concept_id}", response_model=ConceptOut)
def update_concept(
    concept_id: UUID, body: ConceptUpdate, db: Session = Depends(get_db)
) -> ConceptOut:
    concept = db.get(Concept, concept_id)
    if concept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Concept not found")

    if body.name is not None:
        new_normalized = normalize_name(body.name)
        clash = db.execute(
            select(Concept).where(
                Concept.study_set_id == concept.study_set_id,
                Concept.normalized_name == new_normalized,
                Concept.id != concept.id,
            )
        ).scalar_one_or_none()
        if clash is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"'{clash.name}' already exists in this study set. Merge them instead.",
            )
        concept.name = body.name.strip()
        concept.normalized_name = new_normalized
    if body.summary is not None:
        concept.summary = body.summary
    if body.kind is not None:
        concept.kind = body.kind
    if body.is_active is not None:
        concept.is_active = body.is_active

    db.flush()
    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == concept.id)
    ).scalar_one_or_none()
    return _to_out(concept, state)


@router.post("/api/concepts/merge", response_model=ConceptOut)
def merge(body: ConceptMerge, db: Session = Depends(get_db)) -> ConceptOut:
    try:
        concept = merge_concepts(db, body.keep_id, body.merge_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == concept.id)
    ).scalar_one_or_none()
    return _to_out(concept, state)


@router.post("/api/concepts/{concept_id}/generate", status_code=status.HTTP_202_ACCEPTED)
def generate_more_items(
    concept_id: UUID, count: int = Query(default=4, ge=1, le=10), db: Session = Depends(get_db)
) -> dict:
    concept = db.get(Concept, concept_id)
    if concept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Concept not found")
    job = enqueue(
        db,
        JobKind.generate_items,
        {"concept_id": str(concept_id), "count": count},
        progress_total=5,
    )
    return {"job_id": str(job.id)}


@router.get("/api/study-sets/{study_set_id}/stats", response_model=StudySetStats)
def stats(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> StudySetStats:
    now = datetime.now(UTC)
    rows = db.execute(
        select(Concept, ConceptState)
        .join(ConceptState, ConceptState.concept_id == Concept.id)
        .where(Concept.study_set_id == study_set.id)
    ).all()

    active = [(c, s) for c, s in rows if c.is_active]
    counts = _item_counts(db, study_set.id)

    histogram = Counter(s.mastery_level for _, s in active)
    forecast: Counter[str] = Counter()
    for _, state in active:
        if state.due_at <= now:
            key = now.date().isoformat()
        else:
            delta = (state.due_at.date() - now.date()).days
            if delta > FORECAST_DAYS:
                continue
            key = (now.date() + timedelta(days=delta)).isoformat()
        forecast[key] += 1

    total_attempts = db.scalar(
        select(func.count())
        .select_from(Attempt)
        .join(Concept, Concept.id == Attempt.concept_id)
        .where(Concept.study_set_id == study_set.id)
    ) or 0
    correct_attempts = db.scalar(
        select(func.count())
        .select_from(Attempt)
        .join(Concept, Concept.id == Attempt.concept_id)
        .where(Concept.study_set_id == study_set.id, Attempt.is_correct.is_(True))
    ) or 0

    weakest = sorted(active, key=lambda pair: (pair[1].mastery_level, -pair[0].salience))
    tested = [(c, s) for c, s in weakest if s.reps > 0][:WEAKEST_LIMIT]

    return StudySetStats(
        study_set_id=study_set.id,
        concept_count=len(rows),
        active_concept_count=len(active),
        due_now=sum(1 for _, s in active if s.due_at <= now),
        never_tested=sum(1 for _, s in active if s.reps == 0),
        average_mastery=(
            sum(s.mastery_level for _, s in active) / len(active) if active else 0.0
        ),
        mastery_histogram=[
            MasteryBucket(level=level, count=histogram.get(level, 0)) for level in range(1, 11)
        ],
        due_forecast=[
            DueForecastDay(
                date=(now.date() + timedelta(days=d)).isoformat(),
                count=forecast.get((now.date() + timedelta(days=d)).isoformat(), 0),
            )
            for d in range(FORECAST_DAYS + 1)
        ],
        weakest_concepts=[_to_out(c, s, counts.get(c.id, 0)) for c, s in tested],
        total_attempts=total_attempts,
        overall_accuracy=(correct_attempts / total_attempts) if total_attempts else 0.0,
    )
