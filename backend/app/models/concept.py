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
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.models.base import EntityBase
from app.models.enums import ConceptKind

DIM = settings.embedding_dimensions


class Concept(EntityBase):
    __tablename__ = "concepts"
    __table_args__ = (
        UniqueConstraint("study_set_id", "normalized_name", name="uq_concepts_set_name"),
        CheckConstraint(
            "kind IN ('term','technique','theorem','process','other')",
            name="ck_concepts_kind",
        ),
        Index(
            "ix_concepts_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
        ),
    )

    study_set_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("study_sets.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default="{}", nullable=False
    )
    summary: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), default=ConceptKind.other, nullable=False)
    salience: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(HALFVEC(DIM))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)

    evidence: Mapped[list["ConceptEvidence"]] = relationship(
        back_populates="concept", cascade="all, delete-orphan"
    )
    state: Mapped["ConceptState"] = relationship(
        back_populates="concept", cascade="all, delete-orphan", uselist=False
    )


class ConceptEvidence(EntityBase):
    """Links a concept to the chunks that justify it, so nothing is ungrounded."""

    __tablename__ = "concept_evidence"
    __table_args__ = (
        UniqueConstraint("concept_id", "chunk_id", name="uq_evidence_concept_chunk"),
    )

    concept_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), index=True
    )
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("chunks.id", ondelete="CASCADE"), index=True
    )
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    concept: Mapped[Concept] = relationship(back_populates="evidence")


class ConceptState(EntityBase):
    """Per-concept mastery and FSRS scheduling state.

    mastery_level / last_tested_at / due_at are the user-facing columns; the
    remaining fields are a flattened FSRS Card, rehydrated on each review.
    """

    __tablename__ = "concept_state"
    __table_args__ = (
        UniqueConstraint("concept_id", name="uq_concept_state_concept"),
        CheckConstraint("mastery_level BETWEEN 1 AND 10", name="ck_state_mastery_range"),
        CheckConstraint("fsrs_state IN (1,2,3)", name="ck_state_fsrs_state"),
        Index("ix_concept_state_due", "study_set_id", "due_at"),
    )

    concept_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), index=True
    )
    study_set_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("study_sets.id", ondelete="CASCADE"), index=True
    )

    mastery_level: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False, index=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    # Flattened FSRS Card. stability/difficulty are null until the first review.
    stability: Mapped[float | None] = mapped_column(Float)
    difficulty: Mapped[float | None] = mapped_column(Float)
    fsrs_state: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    fsrs_step: Mapped[int | None] = mapped_column(SmallInteger, default=0)
    reps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lapses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_review: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    total_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recent_accuracy: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    concept: Mapped[Concept] = relationship(back_populates="state")


class ReviewLogEntry(EntityBase):
    """Serialized FSRS ReviewLog, retained so schedules can be replayed if the
    FSRS parameters are ever retuned."""

    __tablename__ = "review_logs"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 4", name="ck_review_logs_rating"),
        Index("ix_review_logs_concept_time", "concept_id", "review_datetime"),
    )

    concept_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), index=True
    )
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    review_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    review_duration: Mapped[int | None] = mapped_column(Integer)
