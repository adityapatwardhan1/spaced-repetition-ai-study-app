"""Tests that need Postgres with pgvector.

Skipped automatically when the database is not reachable, so `pytest` still runs
clean on a fresh checkout. Everything happens inside a transaction that is rolled
back, except the SKIP LOCKED test, which cannot see uncommitted rows from a second
connection and cleans up after itself.

Start the database with: docker compose up -d db && (cd backend && uv run alembic upgrade head)
"""

import math
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.ingest import storage
from app.ingest.pipeline import ingest_source
from app.jobs.queue import claim_next, enqueue, mark_failed, mark_succeeded
from app.models import (
    Chunk,
    Concept,
    ConceptEvidence,
    Item,
    ItemKind,
    Job,
    JobStatus,
    Source,
    SourceKind,
    SourceStatus,
    StudySet,
)
from app.retrieval import format_grounding, retrieve_for_concept, similar_concepts

DIM = settings.embedding_dimensions


def database_available() -> bool:
    try:
        from app.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM chunks LIMIT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not database_available(),
    reason="Postgres with the migrations applied is not reachable",
)


def vector(*leading: float) -> list[float]:
    """A unit vector whose first components are given and the rest zero."""
    values = list(leading) + [0.0] * (DIM - len(leading))
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


@pytest.fixture
def db():
    """A session on a transaction that is always rolled back."""
    from app.db import SessionLocal, engine

    connection = engine.connect()
    transaction = connection.begin()
    session = SessionLocal(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def study_set(db) -> StudySet:
    study_set = StudySet(name="Integration Set", description="temporary")
    db.add(study_set)
    db.flush()
    return study_set


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
def stub_embeddings(monkeypatch):
    """Deterministic embeddings, so no network and no API key are needed."""
    from app.ingest import pipeline as ingest_pipeline

    class StubClient:
        def __init__(self):
            self.calls: list[list[str]] = []

        def embed(self, texts, **_):
            from app.llm.client import Usage

            self.calls.append(list(texts))
            # Spread vectors around the first few axes so distances differ.
            return [vector(1.0, index * 0.1) for index in range(len(texts))], Usage(
                prompt_tokens=len(texts)
            )

    client = StubClient()
    monkeypatch.setattr(ingest_pipeline, "get_client", lambda: client)
    return client


# ------------------------------------------------------------------- ingestion


def make_source(db, study_set, body: str, *, kind=SourceKind.source, filename="notes.md") -> Source:
    data = body.encode()
    path, digest = storage.save_blob(data, filename)
    source = Source(
        study_set_id=study_set.id,
        kind=kind,
        original_filename=filename,
        mime_type="text/markdown",
        byte_size=len(data),
        sha256=digest,
        storage_path=path,
        status=SourceStatus.pending,
        warnings=[],
    )
    db.add(source)
    db.flush()
    return source


DOCUMENT = """# Optimization

Gradient descent minimizes a loss function by stepping along the negative
gradient. The learning rate scales each step.

# Regularization

Regularization penalizes complexity so the model does not overfit the training
set. L2 shrinks weights toward zero.
"""


def test_ingest_stores_chunks_with_vectors(db, study_set, isolated_storage, stub_embeddings):
    source = make_source(db, study_set, DOCUMENT)
    count = ingest_source(db, source.id)

    assert count == 2
    chunks = db.query(Chunk).filter(Chunk.source_id == source.id).order_by(Chunk.ordinal).all()
    assert [c.ordinal for c in chunks] == [0, 1]
    assert all(len(c.embedding) == DIM for c in chunks)
    assert chunks[0].meta["heading_path"] == ["Optimization"]
    assert chunks[0].token_count > 0
    assert source.status == SourceStatus.extracting
    assert source.char_count > 0


def test_reingesting_replaces_chunks_instead_of_duplicating(
    db, study_set, isolated_storage, stub_embeddings
):
    source = make_source(db, study_set, DOCUMENT)
    ingest_source(db, source.id)
    first = {c.id for c in db.query(Chunk).filter(Chunk.source_id == source.id)}

    ingest_source(db, source.id)
    second = {c.id for c in db.query(Chunk).filter(Chunk.source_id == source.id)}

    assert len(second) == 2
    assert not (first & second)


def test_ingesting_an_empty_document_fails_with_a_reason(
    db, study_set, isolated_storage, stub_embeddings
):
    source = make_source(db, study_set, "   \n\n  ")
    with pytest.raises(Exception) as excinfo:
        ingest_source(db, source.id)
    assert "no readable text" in str(excinfo.value).lower()


# ------------------------------------------------------------------- retrieval


def seed_concept(db, study_set, name: str, embedding: list[float]) -> Concept:
    concept = Concept(
        study_set_id=study_set.id,
        name=name,
        normalized_name=name.lower(),
        aliases=[],
        summary=f"About {name}.",
        kind="term",
        salience=0.8,
        embedding=embedding,
    )
    db.add(concept)
    db.flush()
    return concept


def test_similar_concepts_ranks_by_cosine_similarity(db, study_set):
    near = seed_concept(db, study_set, "Gradient Descent", vector(1.0, 0.05))
    far = seed_concept(db, study_set, "Bayes Rule", vector(0.0, 1.0))

    ranked = similar_concepts(db, study_set.id, vector(1.0), limit=5)
    ids = [concept.id for concept, _ in ranked]
    assert ids.index(near.id) < ids.index(far.id)
    top_similarity = ranked[0][1]
    assert 0.9 < top_similarity <= 1.0


def test_similar_concepts_can_exclude_itself(db, study_set):
    concept = seed_concept(db, study_set, "Entropy", vector(1.0))
    ranked = similar_concepts(db, study_set.id, vector(1.0), exclude_id=concept.id)
    assert concept.id not in [c.id for c, _ in ranked]


def test_similar_concepts_are_scoped_to_the_study_set(db, study_set):
    other = StudySet(name="Other set")
    db.add(other)
    db.flush()
    seed_concept(db, other, "Elsewhere", vector(1.0))
    assert similar_concepts(db, study_set.id, vector(1.0)) == []


def test_retrieval_always_includes_evidence_chunks(
    db, study_set, isolated_storage, stub_embeddings
):
    source = make_source(db, study_set, DOCUMENT)
    ingest_source(db, source.id)
    chunks = db.query(Chunk).filter(Chunk.source_id == source.id).order_by(Chunk.ordinal).all()

    # A concept whose embedding is far from every chunk, linked to the second one.
    concept = seed_concept(db, study_set, "Regularization", vector(0.0, 0.0, 1.0))
    db.add(ConceptEvidence(concept_id=concept.id, chunk_id=chunks[1].id, weight=0.9))
    db.flush()

    retrieved = retrieve_for_concept(db, concept, top_k=1)
    assert [r.chunk.id for r in retrieved] == [chunks[1].id]
    assert retrieved[0].from_evidence is True


def test_notes_outrank_source_material(db, study_set, isolated_storage, stub_embeddings):
    source = make_source(db, study_set, DOCUMENT, filename="textbook.md")
    ingest_source(db, source.id)
    notes = make_source(
        db,
        study_set,
        DOCUMENT + "\n\nMy own note: the step size is the thing to remember.\n",
        kind=SourceKind.notes,
        filename="mine.md",
    )
    ingest_source(db, notes.id)

    concept = seed_concept(db, study_set, "Optimization", vector(1.0))
    retrieved = retrieve_for_concept(db, concept, top_k=4)
    kinds = {
        r.chunk.source_id: db.get(Source, r.chunk.source_id).kind for r in retrieved
    }
    top_kind = kinds[retrieved[0].chunk.source_id]
    assert top_kind == SourceKind.notes


def test_notes_can_be_excluded_from_retrieval(db, study_set, isolated_storage, stub_embeddings):
    notes = make_source(db, study_set, DOCUMENT, kind=SourceKind.notes, filename="mine.md")
    ingest_source(db, notes.id)
    concept = seed_concept(db, study_set, "Optimization", vector(1.0))

    assert retrieve_for_concept(db, concept, include_notes=False) == []
    assert retrieve_for_concept(db, concept, include_notes=True)


def test_grounding_is_rendered_with_citable_labels(
    db, study_set, isolated_storage, stub_embeddings
):
    source = make_source(db, study_set, DOCUMENT)
    ingest_source(db, source.id)
    concept = seed_concept(db, study_set, "Optimization", vector(1.0))

    rendered = format_grounding(retrieve_for_concept(db, concept, top_k=2))
    assert "[1]" in rendered and "[2]" in rendered
    assert "Optimization" in rendered


# ------------------------------------------------------------------- item bank


def test_near_duplicate_items_are_detected(db, study_set):
    from app.generate.pipeline import _is_near_duplicate

    concept = seed_concept(db, study_set, "Entropy", vector(1.0))
    db.add(
        Item(
            study_set_id=study_set.id,
            concept_id=concept.id,
            kind=str(ItemKind.flashcard),
            payload={"front": "What is entropy?"},
            answer={"back": "Uncertainty."},
            difficulty=3,
            grounding_chunk_ids=[],
            content_hash="hash-1",
            embedding=vector(1.0),
        )
    )
    db.flush()

    assert _is_near_duplicate(db, concept, ItemKind.flashcard, vector(1.0)) is True
    assert _is_near_duplicate(db, concept, ItemKind.flashcard, vector(0.0, 1.0)) is False
    # Dedupe is per kind: the same text as a different item type is not a dupe.
    assert _is_near_duplicate(db, concept, ItemKind.mcq, vector(1.0)) is False


def test_content_hash_is_unique_per_study_set(db, study_set):
    concept = seed_concept(db, study_set, "Entropy", vector(1.0))

    def add(hash_value: str) -> None:
        db.add(
            Item(
                study_set_id=study_set.id,
                concept_id=concept.id,
                kind=str(ItemKind.mcq),
                payload={"question": "q", "options": ["a", "b", "c", "d"]},
                answer={"correct_index": 0},
                difficulty=3,
                grounding_chunk_ids=[],
                content_hash=hash_value,
            )
        )
        db.flush()

    add("duplicate-hash")
    with pytest.raises(IntegrityError):
        add("duplicate-hash")


# ------------------------------------------------------------------- job queue


@pytest.fixture
def job_kind() -> str:
    """A kind nobody else uses, so a real queued job cannot be claimed instead."""
    return f"t_{uuid4().hex[:12]}"


def test_job_lifecycle(db, job_kind):
    job = enqueue(db, job_kind, {"source_id": str(uuid4())})
    assert job.status == JobStatus.pending

    claimed = claim_next(db, kinds=[job_kind])
    assert claimed is not None and claimed.id == job.id
    assert claimed.status == JobStatus.running
    assert claimed.attempts == 1
    assert claimed.locked_at is not None

    mark_succeeded(db, claimed)
    assert claimed.status == JobStatus.succeeded
    assert claimed.finished_at is not None
    assert claimed.locked_at is None


def test_claim_filters_by_kind(db, job_kind):
    enqueue(db, job_kind, {})
    assert claim_next(db, kinds=[f"other_{job_kind}"]) is None


def test_failure_reschedules_with_backoff_then_gives_up(db, job_kind):
    job = enqueue(db, job_kind, {}, max_attempts=2)

    first = claim_next(db, kinds=[job_kind])
    mark_failed(db, first, "boom")
    assert first.status == JobStatus.pending
    assert first.run_after > job.created_at
    assert first.last_error == "boom"

    # Second failure exhausts the attempt budget.
    first.run_after = job.created_at
    db.flush()
    second = claim_next(db, kinds=[job_kind])
    assert second.attempts == 2
    mark_failed(db, second, "boom again")
    assert second.status == JobStatus.failed
    assert second.finished_at is not None


def test_scheduled_jobs_are_not_claimed_early(db, job_kind):
    from datetime import UTC, datetime, timedelta

    enqueue(db, job_kind, {}, run_after=datetime.now(UTC) + timedelta(hours=1))
    assert claim_next(db, kinds=[job_kind]) is None


def test_error_messages_are_truncated(db, job_kind):
    job = enqueue(db, job_kind, {})
    claimed = claim_next(db, kinds=[job_kind])
    mark_failed(db, claimed, "x" * 9000)
    assert len(claimed.last_error) == 4000
    assert job.id == claimed.id


def test_two_workers_never_claim_the_same_job(job_kind):
    """SKIP LOCKED is what lets several workers poll one table safely."""
    from app.db import SessionLocal

    kind = job_kind
    setup = SessionLocal()
    try:
        enqueue(setup, kind, {})
        setup.commit()
    finally:
        setup.close()

    worker_a = SessionLocal()
    worker_b = SessionLocal()
    try:
        claimed_a = claim_next(worker_a, kinds=[kind])
        claimed_b = claim_next(worker_b, kinds=[kind])
        assert claimed_a is not None
        assert claimed_b is None, "a locked job must be skipped, not blocked on"
    finally:
        worker_a.rollback()
        worker_b.rollback()
        worker_a.close()
        worker_b.close()

        cleanup = SessionLocal()
        try:
            cleanup.query(Job).filter(Job.kind == kind).delete()
            cleanup.commit()
        finally:
            cleanup.close()
