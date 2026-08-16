import random
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.study_sets import get_study_set
from app.db import get_db
from app.llm import MissingAPIKey
from app.models import (
    Attempt,
    Concept,
    ConceptState,
    Item,
    ItemKind,
    SessionMode,
    StudySession,
    StudySet,
)
from app.schemas.session import (
    AttemptCreate,
    AttemptOverride,
    AttemptResult,
    ConceptResult,
    ItemOut,
    MatchBoardOut,
    MatchPairOut,
    SessionCreate,
    SessionOut,
    SessionSummary,
)
from app.sessions import (
    SessionError,
    concept_names,
    create_session,
    current_item,
    override_attempt,
    record_attempt,
    requeue_item,
    should_repeat,
)

router = APIRouter(tags=["sessions"])


def get_session(session_id: UUID, db: Session = Depends(get_db)) -> StudySession:
    session = db.get(StudySession, session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return session


def _session_out(session: StudySession) -> SessionOut:
    return SessionOut(
        id=session.id,
        study_set_id=session.study_set_id,
        mode=SessionMode(session.mode),
        config=session.config,
        started_at=session.started_at,
        ended_at=session.ended_at,
        score=session.score,
        concept_ids=session.concept_ids,
        total_items=len(session.item_ids),
        cursor=session.cursor,
    )


@router.post(
    "/api/study-sets/{study_set_id}/sessions",
    response_model=SessionOut,
    status_code=status.HTTP_201_CREATED,
)
def start_session(
    body: SessionCreate,
    study_set: StudySet = Depends(get_study_set),
    db: Session = Depends(get_db),
) -> SessionOut:
    try:
        built = create_session(
            db,
            study_set.id,
            mode=body.mode,
            size=body.size,
            concept_ids=body.concept_ids,
            include_notes=body.include_notes,
            composition=body.composition,
            bank_mode=body.effective_bank_mode(),
            regenerate=body.regenerate,
        )
    except MissingAPIKey as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except SessionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _session_out(built.session)


@router.get("/api/sessions/{session_id}", response_model=SessionOut)
def read_session(session: StudySession = Depends(get_session)) -> SessionOut:
    return _session_out(session)


@router.get("/api/sessions/{session_id}/next", response_model=ItemOut | None)
def next_item(
    session: StudySession = Depends(get_session), db: Session = Depends(get_db)
) -> ItemOut | None:
    item = current_item(db, session)
    if item is None:
        return None
    names = concept_names(db, [item.concept_id])
    return ItemOut(
        id=item.id,
        kind=ItemKind(item.kind),
        concept_id=item.concept_id,
        concept_name=names.get(item.concept_id, "Unknown concept"),
        difficulty=item.difficulty,
        payload=item.payload,
        index=session.cursor,
        total=len(session.item_ids),
    )


@router.get("/api/sessions/{session_id}/board", response_model=MatchBoardOut)
def match_board(
    session: StudySession = Depends(get_session), db: Session = Depends(get_db)
) -> MatchBoardOut:
    """The whole matching round at once; the client shuffles the two columns."""
    if SessionMode(session.mode) != SessionMode.match:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This session is not a matching game")

    items = list(db.execute(select(Item).where(Item.id.in_(session.item_ids))).scalars())
    pairs = [
        MatchPairOut(
            item_id=i.id,
            term=(i.payload or {}).get("term", ""),
            definition=(i.answer or {}).get("definition", ""),
            concept_id=i.concept_id,
        )
        for i in items
    ]
    random.shuffle(pairs)
    return MatchBoardOut(session_id=session.id, pairs=pairs)


@router.post("/api/sessions/{session_id}/attempts", response_model=AttemptResult)
def submit_attempt(
    body: AttemptCreate,
    session: StudySession = Depends(get_session),
    db: Session = Depends(get_db),
) -> AttemptResult:
    item = db.get(Item, body.item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
    if item.id not in session.item_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Item does not belong to this session")

    try:
        attempt, result, outcome = record_attempt(
            db,
            session,
            item,
            response_text=body.response_text,
            selected_index=body.selected_index,
            self_rating=body.self_rating,
            latency_ms=body.latency_ms,
        )
    except SessionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    repeat = should_repeat(db, session, attempt)
    if repeat:
        requeue_item(session, item.id)
        db.flush()

    names = concept_names(db, [item.concept_id])
    return AttemptResult(
        attempt_id=attempt.id,
        item_id=item.id,
        concept_id=item.concept_id,
        concept_name=names.get(item.concept_id, ""),
        score=result.score,
        is_correct=result.is_correct,
        grader=attempt.grader,
        correct_answer=result.correct_answer,
        explanation=result.explanation,
        rationale=result.rationale,
        missing_points=result.missing_points,
        incorrect_claims=result.incorrect_claims,
        fsrs_rating=int(outcome.rating),
        mastery_level=outcome.mastery,
        previous_mastery=outcome.previous_mastery,
        due_at=outcome.due_at,
        interval_days=outcome.interval_days,
        should_repeat=repeat,
    )


@router.post("/api/sessions/{session_id}/override", response_model=AttemptResult)
def override(
    body: AttemptOverride,
    session: StudySession = Depends(get_session),
    db: Session = Depends(get_db),
) -> AttemptResult:
    """Apply a user correction to a grade the judge got wrong."""
    attempt = db.get(Attempt, body.attempt_id)
    if attempt is None or attempt.session_id != session.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found in this session")

    attempt = override_attempt(db, attempt, is_correct=body.is_correct)
    state = db.execute(
        select(ConceptState).where(ConceptState.concept_id == attempt.concept_id)
    ).scalar_one()
    names = concept_names(db, [attempt.concept_id])

    return AttemptResult(
        attempt_id=attempt.id,
        item_id=attempt.item_id,
        concept_id=attempt.concept_id,
        concept_name=names.get(attempt.concept_id, ""),
        score=attempt.score,
        is_correct=attempt.is_correct,
        grader=attempt.grader,
        correct_answer=None,
        rationale="Grade overridden by you.",
        fsrs_rating=attempt.fsrs_rating,
        mastery_level=state.mastery_level,
        previous_mastery=state.mastery_level,
        due_at=state.due_at,
    )


@router.post("/api/sessions/{session_id}/finish", response_model=SessionSummary)
def finish_session(
    session: StudySession = Depends(get_session), db: Session = Depends(get_db)
) -> SessionSummary:
    return _summarize(db, session, finalize=True)


@router.get("/api/sessions/{session_id}/summary", response_model=SessionSummary)
def session_summary(
    session: StudySession = Depends(get_session), db: Session = Depends(get_db)
) -> SessionSummary:
    return _summarize(db, session, finalize=False)


def _summarize(db: Session, session: StudySession, *, finalize: bool) -> SessionSummary:
    attempts = list(
        db.execute(select(Attempt).where(Attempt.session_id == session.id)).scalars()
    )
    answered = len(attempts)
    correct = sum(1 for a in attempts if a.is_correct)
    score = (sum(a.score for a in attempts) / answered) if answered else 0.0

    if finalize and session.ended_at is None:
        session.ended_at = datetime.now(UTC)
        session.score = score
        db.flush()

    by_concept: dict[UUID, list[Attempt]] = {}
    for attempt in attempts:
        by_concept.setdefault(attempt.concept_id, []).append(attempt)

    names = concept_names(db, list(by_concept))
    states = {
        s.concept_id: s
        for s in db.execute(
            select(ConceptState).where(ConceptState.concept_id.in_(list(by_concept) or [None]))
        ).scalars()
    }

    results = []
    for concept_id, concept_attempts in by_concept.items():
        state = states.get(concept_id)
        mastery = state.mastery_level if state else 1
        results.append(
            ConceptResult(
                concept_id=concept_id,
                concept_name=names.get(concept_id, ""),
                asked=len(concept_attempts),
                correct=sum(1 for a in concept_attempts if a.is_correct),
                average_score=sum(a.score for a in concept_attempts) / len(concept_attempts),
                mastery_level=mastery,
                mastery_delta=0,
            )
        )
    results.sort(key=lambda r: r.average_score)

    duration = None
    if session.started_at:
        end = session.ended_at or datetime.now(UTC)
        duration = (end - session.started_at).total_seconds()

    return SessionSummary(
        session_id=session.id,
        mode=SessionMode(session.mode),
        total_items=len(session.item_ids),
        answered=answered,
        correct=correct,
        score=score,
        duration_seconds=duration,
        concept_results=results,
    )


@router.get("/api/study-sets/{study_set_id}/sessions", response_model=list[SessionOut])
def list_sessions(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> list[SessionOut]:
    sessions = db.execute(
        select(StudySession)
        .where(StudySession.study_set_id == study_set.id)
        .order_by(StudySession.created_at.desc())
        .limit(25)
    ).scalars()
    return [_session_out(s) for s in sessions]


@router.get("/api/study-sets/{study_set_id}/readiness")
def readiness(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> dict:
    """Whether each mode can run, so the UI can explain why a button is disabled."""
    concept_count = db.scalar(
        select(func.count())
        .select_from(Concept)
        .where(Concept.study_set_id == study_set.id, Concept.is_active.is_(True))
    ) or 0
    item_counts = dict(
        db.execute(
            select(Item.kind, func.count())
            .where(Item.study_set_id == study_set.id, Item.retired_at.is_(None))
            .group_by(Item.kind)
        ).all()
    )
    return {
        "concept_count": concept_count,
        "item_counts": item_counts,
        "can_study": concept_count > 0,
    }
