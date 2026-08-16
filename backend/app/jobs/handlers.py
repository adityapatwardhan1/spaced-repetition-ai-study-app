import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from app.concepts.pipeline import extract_concepts_for_source
from app.generate.pipeline import top_up_concept_items
from app.ingest.pipeline import ingest_source, mark_source_failed
from app.jobs.queue import ProgressReporter, enqueue
from app.jobs.registry import register
from app.models import JobKind
from app.models.enums import ItemKind

log = logging.getLogger(__name__)


def _recording_failure(db: Session, source_id: UUID, work: Callable[[], None]) -> None:
    """Run source work, persisting a failure status if it raises.

    The rollback has to happen first: the failed transaction still holds a row
    lock on the source, so updating it before rolling back would deadlock
    against itself.
    """
    try:
        work()
    except Exception as exc:
        db.rollback()
        mark_source_failed(db, source_id, f"{type(exc).__name__}: {exc}")
        raise


@register(JobKind.ingest_source)
def handle_ingest_source(db: Session, payload: dict, progress: ProgressReporter) -> None:
    source_id = UUID(payload["source_id"])
    _recording_failure(db, source_id, lambda: ingest_source(db, source_id, progress))
    db.commit()
    # Concept extraction is a separate job so a slow LLM pass cannot roll back
    # already-committed chunks and embeddings.
    enqueue(db, JobKind.extract_concepts, {"source_id": str(source_id)})


@register(JobKind.extract_concepts)
def handle_extract_concepts(db: Session, payload: dict, progress: ProgressReporter) -> None:
    source_id = UUID(payload["source_id"])
    _recording_failure(
        db, source_id, lambda: extract_concepts_for_source(db, source_id, progress)
    )


@register(JobKind.generate_items)
def handle_generate_items(db: Session, payload: dict, progress: ProgressReporter) -> None:
    concept_id = UUID(payload["concept_id"])
    kinds = [ItemKind(k) for k in payload.get("kinds", [])] or None
    count = int(payload.get("count", 4))
    top_up_concept_items(db, concept_id, kinds=kinds, count_per_kind=count, progress=progress)
