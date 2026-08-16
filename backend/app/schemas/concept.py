from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import ConceptKind
from app.schemas.study import ORMModel


class ConceptOut(ORMModel):
    id: UUID
    study_set_id: UUID
    name: str
    aliases: list[str]
    summary: str | None
    kind: ConceptKind
    salience: float
    is_active: bool

    # From concept_state; these are the columns the study table surfaces.
    mastery_level: int
    last_tested_at: datetime | None
    due_at: datetime | None
    retrievability: float | None = None
    is_due: bool = False
    reps: int = 0
    lapses: int = 0
    total_attempts: int = 0
    recent_accuracy: float = 0.0
    item_count: int = 0


class ConceptUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    summary: str | None = None
    kind: ConceptKind | None = None
    is_active: bool | None = None


class ConceptMerge(BaseModel):
    keep_id: UUID
    merge_id: UUID


class MasteryBucket(BaseModel):
    level: int
    count: int


class DueForecastDay(BaseModel):
    date: str
    count: int


class StudySetStats(BaseModel):
    study_set_id: UUID
    concept_count: int
    active_concept_count: int
    due_now: int
    never_tested: int
    average_mastery: float
    mastery_histogram: list[MasteryBucket]
    due_forecast: list[DueForecastDay]
    weakest_concepts: list[ConceptOut]
    total_attempts: int
    overall_accuracy: float
