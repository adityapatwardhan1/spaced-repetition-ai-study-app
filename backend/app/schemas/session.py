from datetime import datetime
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.enums import BankMode, Grader, ItemKind, SessionMode
from app.schemas.study import ORMModel


class SessionCreate(BaseModel):
    mode: SessionMode
    size: int | None = Field(default=None, ge=1, le=100)
    concept_ids: list[UUID] | None = None
    include_notes: bool = True
    # Quiz composition override, e.g. {"mcq": 8, "fill_blank": 6, "conceptual": 6}
    composition: dict[str, int] | None = None
    # How to draw from / extend the study-set item bank. Defaults to reuse-only.
    bank_mode: BankMode = BankMode.bank
    # Explicit "make me new flashcards" switch; forces fresh generation.
    regenerate: bool = False

    def effective_bank_mode(self) -> BankMode:
        if self.regenerate:
            return BankMode.fresh
        return self.bank_mode

    @model_validator(mode="after")
    def _flashcards_default_to_bank(self) -> Self:
        # Flashcards only regenerate when asked; keep bank_mode=bank unless
        # regenerate/fresh is set. (Defaults already do this; validator documents intent.)
        return self


class ItemOut(BaseModel):
    """An item as shown to the learner. Answers are deliberately withheld."""

    id: UUID
    kind: ItemKind
    concept_id: UUID
    concept_name: str
    difficulty: int
    payload: dict[str, Any]
    index: int
    total: int


class MatchPairOut(BaseModel):
    item_id: UUID
    term: str
    definition: str
    concept_id: UUID


class MatchBoardOut(BaseModel):
    session_id: UUID
    pairs: list[MatchPairOut]


class SessionOut(ORMModel):
    id: UUID
    study_set_id: UUID
    mode: SessionMode
    config: dict[str, Any]
    started_at: datetime | None
    ended_at: datetime | None
    score: float | None
    concept_ids: list[UUID]
    total_items: int
    cursor: int


class AttemptCreate(BaseModel):
    item_id: UUID
    # Free text for written answers, an integer index for MCQ, or a rating for flashcards.
    response_text: str | None = None
    selected_index: int | None = None
    self_rating: int | None = Field(default=None, ge=1, le=4)
    latency_ms: int | None = None


class AttemptResult(BaseModel):
    attempt_id: UUID
    item_id: UUID
    concept_id: UUID
    concept_name: str
    score: float
    is_correct: bool
    grader: Grader
    correct_answer: Any
    explanation: str | None = None
    rationale: str | None = None
    missing_points: list[str] = []
    incorrect_claims: list[str] = []
    fsrs_rating: int
    mastery_level: int
    previous_mastery: int
    due_at: datetime | None
    interval_days: float | None = None
    # Learn mode uses this to decide whether to advance or re-ask.
    should_repeat: bool = False


class AttemptOverride(BaseModel):
    attempt_id: UUID
    is_correct: bool
    note: str | None = None


class ConceptResult(BaseModel):
    concept_id: UUID
    concept_name: str
    asked: int
    correct: int
    average_score: float
    mastery_level: int
    mastery_delta: int


class SessionSummary(BaseModel):
    session_id: UUID
    mode: SessionMode
    total_items: int
    answered: int
    correct: int
    score: float
    duration_seconds: float | None
    concept_results: list[ConceptResult]
