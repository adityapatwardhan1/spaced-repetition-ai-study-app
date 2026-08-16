import logging
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ingest import storage
from app.ingest.chunker import TextChunk, chunk_blocks
from app.ingest.parsers import ParseError, parse_document, parse_plaintext
from app.jobs.queue import NullProgress, ProgressReporter
from app.llm import get_client
from app.models import Chunk, Source, SourceStatus

log = logging.getLogger(__name__)

PLAINTEXT_MIME = "text/plain"


def ingest_source(db: Session, source_id: UUID, progress: ProgressReporter | None = None) -> int:
    """Parse, chunk, and embed a source. Returns the number of chunks stored."""
    progress = progress or NullProgress()
    source = db.get(Source, source_id)
    if source is None:
        raise LookupError(f"Source {source_id} not found")

    try:
        source.status = SourceStatus.parsing
        source.error_message = None
        db.flush()
        progress.update(message="Parsing document", current=0, total=3)

        parsed = _parse(source)
        source.page_count = parsed.page_count
        source.char_count = parsed.char_count
        source.warnings = list(parsed.warnings)

        chunks = chunk_blocks(parsed.blocks)
        if not chunks:
            raise ParseError(
                "No usable text was extracted. "
                + (parsed.warnings[0] if parsed.warnings else "")
            )

        progress.update(message=f"Embedding {len(chunks)} chunks", current=1, total=3)
        source.status = SourceStatus.embedding
        db.flush()

        embeddings = _embed_chunks(chunks, progress)

        # Re-ingesting replaces prior chunks rather than duplicating them.
        db.execute(delete(Chunk).where(Chunk.source_id == source.id))

        for chunk, vector in zip(chunks, embeddings, strict=True):
            db.add(
                Chunk(
                    source_id=source.id,
                    study_set_id=source.study_set_id,
                    user_id=source.user_id,
                    ordinal=chunk.ordinal,
                    text=chunk.text,
                    token_count=chunk.token_count,
                    meta=chunk.metadata,
                    embedding=vector,
                )
            )

        source.status = SourceStatus.extracting
        db.flush()
        progress.update(message=f"Stored {len(chunks)} chunks", current=3, total=3)
        log.info("Ingested source %s into %s chunks", source.original_filename, len(chunks))
        return len(chunks)

    except Exception as exc:
        # Deliberately not recorded here: this transaction holds a row lock on
        # the source and is about to be rolled back. The caller records the
        # failure after rolling back, via mark_source_failed.
        exc.source_id = source_id  # type: ignore[attr-defined]
        raise


def mark_source_failed(db: Session, source_id: UUID, message: str) -> None:
    """Record an ingestion failure so the UI can explain what went wrong.

    Must be called on a session with no open transaction on this row, i.e. after
    the failing transaction has been rolled back.
    """
    source = db.get(Source, source_id)
    if source is None:
        return
    source.status = SourceStatus.failed
    source.error_message = message[:2000]
    db.commit()


def _parse(source: Source):
    if source.storage_path is None:
        raise ParseError("Source has no stored file")
    path = storage.resolve(source.storage_path)
    if not path.exists():
        raise ParseError(f"Stored file is missing: {source.storage_path}")
    if source.mime_type == PLAINTEXT_MIME and path.suffix == ".txt":
        return parse_plaintext(path.read_text(encoding="utf-8", errors="replace"))
    return parse_document(path, source.mime_type)


def _embed_chunks(chunks: list[TextChunk], progress: ProgressReporter) -> list[list[float]]:
    client = get_client()
    vectors, usage = client.embed([c.text for c in chunks])
    progress.add_usage(usage.prompt_tokens, usage.completion_tokens, usage.cost_usd)
    if len(vectors) != len(chunks):
        raise RuntimeError(
            f"Embedding count mismatch: got {len(vectors)} vectors for {len(chunks)} chunks"
        )
    return vectors


def chunks_for_source(db: Session, source_id: UUID) -> list[Chunk]:
    return list(
        db.execute(
            select(Chunk).where(Chunk.source_id == source_id).order_by(Chunk.ordinal)
        ).scalars()
    )
