from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SourceKind, SourceStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class StudySetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class StudySetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    archived: bool | None = None


class SourceOut(ORMModel):
    id: UUID
    study_set_id: UUID
    kind: SourceKind
    original_filename: str
    mime_type: str
    byte_size: int
    status: SourceStatus
    error_message: str | None
    warnings: list[str]
    page_count: int | None
    char_count: int
    created_at: datetime
    chunk_count: int = 0


class StudySetOut(ORMModel):
    id: UUID
    name: str
    description: str | None
    archived_at: datetime | None
    created_at: datetime
    source_count: int = 0
    concept_count: int = 0
    due_count: int = 0


class StudySetDetail(StudySetOut):
    sources: list[SourceOut] = []


class TextSourceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)
    kind: SourceKind = SourceKind.notes


class UploadAccepted(BaseModel):
    source: SourceOut
    job_id: UUID | None = None
    duplicate: bool = False


class JobOut(ORMModel):
    id: UUID
    kind: str
    status: str
    attempts: int
    max_attempts: int
    progress: int
    progress_total: int
    progress_message: str | None
    last_error: str | None
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime
    finished_at: datetime | None
