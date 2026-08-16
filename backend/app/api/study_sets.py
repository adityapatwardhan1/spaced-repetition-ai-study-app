from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Chunk, Concept, ConceptState, Source, StudySet
from app.schemas import StudySetCreate, StudySetDetail, StudySetOut, StudySetUpdate
from app.schemas.study import SourceOut

router = APIRouter(prefix="/api/study-sets", tags=["study-sets"])


def get_study_set(study_set_id: UUID, db: Session = Depends(get_db)) -> StudySet:
    study_set = db.get(StudySet, study_set_id)
    if study_set is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Study set not found")
    return study_set


def _counts(db: Session, study_set_id: UUID) -> tuple[int, int, int]:
    source_count = db.scalar(
        select(func.count()).select_from(Source).where(Source.study_set_id == study_set_id)
    )
    concept_count = db.scalar(
        select(func.count())
        .select_from(Concept)
        .where(Concept.study_set_id == study_set_id, Concept.is_active.is_(True))
    )
    due_count = db.scalar(
        select(func.count())
        .select_from(ConceptState)
        .join(Concept, Concept.id == ConceptState.concept_id)
        .where(
            ConceptState.study_set_id == study_set_id,
            ConceptState.due_at <= datetime.now(UTC),
            Concept.is_active.is_(True),
        )
    )
    return source_count or 0, concept_count or 0, due_count or 0


def _to_out(db: Session, study_set: StudySet) -> StudySetOut:
    sources, concepts, due = _counts(db, study_set.id)
    return StudySetOut(
        **{
            "id": study_set.id,
            "name": study_set.name,
            "description": study_set.description,
            "archived_at": study_set.archived_at,
            "created_at": study_set.created_at,
            "source_count": sources,
            "concept_count": concepts,
            "due_count": due,
        }
    )


@router.post("", response_model=StudySetOut, status_code=status.HTTP_201_CREATED)
def create_study_set(body: StudySetCreate, db: Session = Depends(get_db)) -> StudySetOut:
    study_set = StudySet(name=body.name.strip(), description=body.description)
    db.add(study_set)
    db.flush()
    return _to_out(db, study_set)


@router.get("", response_model=list[StudySetOut])
def list_study_sets(
    include_archived: bool = Query(default=False), db: Session = Depends(get_db)
) -> list[StudySetOut]:
    stmt = select(StudySet).order_by(StudySet.created_at.desc())
    if not include_archived:
        stmt = stmt.where(StudySet.archived_at.is_(None))
    return [_to_out(db, s) for s in db.execute(stmt).scalars()]


@router.get("/{study_set_id}", response_model=StudySetDetail)
def get_study_set_detail(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> StudySetDetail:
    chunk_counts = dict(
        db.execute(
            select(Chunk.source_id, func.count())
            .where(Chunk.study_set_id == study_set.id)
            .group_by(Chunk.source_id)
        ).all()
    )
    sources = db.execute(
        select(Source)
        .where(Source.study_set_id == study_set.id)
        .order_by(Source.created_at.desc())
    ).scalars()

    base = _to_out(db, study_set)
    return StudySetDetail(
        **base.model_dump(),
        sources=[
            SourceOut(
                **{
                    **{
                        c.name: getattr(s, c.name)
                        for c in Source.__table__.columns
                        if c.name in SourceOut.model_fields
                    },
                    "chunk_count": chunk_counts.get(s.id, 0),
                }
            )
            for s in sources
        ],
    )


@router.patch("/{study_set_id}", response_model=StudySetOut)
def update_study_set(
    body: StudySetUpdate,
    study_set: StudySet = Depends(get_study_set),
    db: Session = Depends(get_db),
) -> StudySetOut:
    if body.name is not None:
        study_set.name = body.name.strip()
    if body.description is not None:
        study_set.description = body.description
    if body.archived is not None:
        study_set.archived_at = datetime.now(UTC) if body.archived else None
    db.flush()
    return _to_out(db, study_set)


@router.delete("/{study_set_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_study_set(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> None:
    db.delete(study_set)
