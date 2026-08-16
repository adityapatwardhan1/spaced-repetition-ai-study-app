import uuid
from datetime import datetime

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.models.base import EntityBase

DIM = settings.embedding_dimensions


class Item(EntityBase):
    """A generated study item. Cached and reused rather than regenerated per session."""

    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("study_set_id", "content_hash", name="uq_items_set_hash"),
        CheckConstraint(
            "kind IN ('flashcard','mcq','fill_blank','conceptual','match_pair')",
            name="ck_items_kind",
        ),
        CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_items_difficulty"),
        Index(
            "ix_items_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
        ),
        Index("ix_items_concept_kind", "concept_id", "kind"),
    )

    study_set_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("study_sets.id", ondelete="CASCADE"), index=True
    )
    concept_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    answer: Mapped[dict] = mapped_column(JSONB, nullable=False)
    difficulty: Mapped[int] = mapped_column(SmallInteger, default=3, nullable=False)
    grounding_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(PgUUID(as_uuid=True)), default=list, server_default="{}", nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    embedding: Mapped[list[float] | None] = mapped_column(HALFVEC(DIM))
    times_shown: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StudySession(EntityBase):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('flashcards','quiz','match','learn')", name="ck_sessions_mode"
        ),
    )

    study_set_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("study_sets.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float | None] = mapped_column(Float)
    concept_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(PgUUID(as_uuid=True)), default=list, server_default="{}", nullable=False
    )
    # Ordered plan of item ids; the player walks this rather than re-querying.
    item_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(PgUUID(as_uuid=True)), default=list, server_default="{}", nullable=False
    )
    cursor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    attempts: Mapped[list["Attempt"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class Attempt(EntityBase):
    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint("score >= 0 AND score <= 1", name="ck_attempts_score"),
        CheckConstraint(
            "grader IN ('exact','fuzzy','llm','self_rated','override')",
            name="ck_attempts_grader",
        ),
        CheckConstraint("fsrs_rating BETWEEN 1 AND 4", name="ck_attempts_rating"),
        Index("ix_attempts_concept_time", "concept_id", "created_at"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), index=True
    )
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("items.id", ondelete="SET NULL"), index=True
    )
    concept_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), index=True
    )
    user_response: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    grader: Mapped[str] = mapped_column(String(16), nullable=False)
    judge_rationale: Mapped[str | None] = mapped_column(Text)
    judge_missing_points: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default="{}", nullable=False
    )
    fsrs_rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    was_overridden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    session: Mapped[StudySession] = relationship(back_populates="attempts")
