from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.study_sets import get_study_set
from app.config import settings
from app.db import get_db
from app.ingest import storage
from app.ingest.parsers import UnsupportedFormat, guess_mime
from app.jobs.queue import enqueue
from app.models import Chunk, Job, JobKind, Source, SourceKind, SourceStatus, StudySet
from app.schemas import TextSourceCreate, UploadAccepted
from app.schemas.study import JobOut, SourceOut

router = APIRouter(tags=["sources"])


def _source_out(db: Session, source: Source) -> SourceOut:
    chunk_count = db.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.source_id == source.id)
    )
    return SourceOut(
        **{
            **{
                c.name: getattr(source, c.name)
                for c in Source.__table__.columns
                if c.name in SourceOut.model_fields
            },
            "chunk_count": chunk_count or 0,
        }
    )


def _register_source(
    db: Session,
    study_set: StudySet,
    *,
    data: bytes,
    filename: str,
    mime_type: str,
    kind: SourceKind,
) -> UploadAccepted:
    relative_path, digest = storage.save_blob(data, filename)

    existing = db.execute(
        select(Source).where(Source.study_set_id == study_set.id, Source.sha256 == digest)
    ).scalar_one_or_none()
    if existing is not None:
        return UploadAccepted(source=_source_out(db, existing), duplicate=True)

    source = Source(
        study_set_id=study_set.id,
        kind=kind,
        original_filename=filename,
        mime_type=mime_type,
        byte_size=len(data),
        sha256=digest,
        storage_path=relative_path,
        status=SourceStatus.pending,
    )
    db.add(source)
    db.flush()

    job = enqueue(db, JobKind.ingest_source, {"source_id": str(source.id)}, progress_total=3)
    return UploadAccepted(source=_source_out(db, source), job_id=job.id)


@router.post(
    "/api/study-sets/{study_set_id}/sources",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_source(
    file: UploadFile = File(...),
    kind: SourceKind = Form(default=SourceKind.source),
    study_set: StudySet = Depends(get_study_set),
    db: Session = Depends(get_db),
) -> UploadAccepted:
    data = await file.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded file is empty")

    limit = settings.max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File is {len(data) / 1_048_576:.1f} MB; the limit is {settings.max_upload_mb} MB",
        )

    try:
        mime_type = guess_mime(file.filename or "upload", file.content_type)
    except UnsupportedFormat as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc

    return _register_source(
        db,
        study_set,
        data=data,
        filename=file.filename or "upload",
        mime_type=mime_type,
        kind=kind,
    )


@router.post(
    "/api/study-sets/{study_set_id}/sources/text",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_text_source(
    body: TextSourceCreate,
    study_set: StudySet = Depends(get_study_set),
    db: Session = Depends(get_db),
) -> UploadAccepted:
    filename = body.title.strip()
    if not filename.endswith(".txt"):
        filename = f"{filename}.txt"
    return _register_source(
        db,
        study_set,
        data=body.text.encode("utf-8"),
        filename=filename,
        mime_type="text/plain",
        kind=body.kind,
    )


@router.get("/api/sources/{source_id}", response_model=SourceOut)
def get_source(source_id: UUID, db: Session = Depends(get_db)) -> SourceOut:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    return _source_out(db, source)


@router.delete("/api/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: UUID, db: Session = Depends(get_db)) -> None:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    path = source.storage_path
    db.delete(source)
    db.flush()

    # Only remove the blob if no other source still references that content.
    if path:
        still_used = db.scalar(
            select(func.count()).select_from(Source).where(Source.storage_path == path)
        )
        if not still_used:
            storage.delete_blob(path)


@router.post(
    "/api/sources/{source_id}/reingest",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def reingest_source(source_id: UUID, db: Session = Depends(get_db)) -> UploadAccepted:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    source.status = SourceStatus.pending
    source.error_message = None
    db.flush()
    job = enqueue(db, JobKind.ingest_source, {"source_id": str(source.id)}, progress_total=3)
    return UploadAccepted(source=_source_out(db, source), job_id=job.id)


@router.get("/api/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: UUID, db: Session = Depends(get_db)) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return JobOut.model_validate(job)


@router.get("/api/study-sets/{study_set_id}/jobs", response_model=list[JobOut])
def list_study_set_jobs(
    study_set: StudySet = Depends(get_study_set), db: Session = Depends(get_db)
) -> list[JobOut]:
    """Active ingestion jobs for this set, so the UI can show live progress."""
    source_ids = {
        str(sid)
        for sid in db.execute(
            select(Source.id).where(Source.study_set_id == study_set.id)
        ).scalars()
    }
    if not source_ids:
        return []
    jobs = db.execute(
        select(Job)
        .where(Job.payload["source_id"].astext.in_(source_ids))
        .order_by(Job.created_at.desc())
        .limit(20)
    ).scalars()
    return [JobOut.model_validate(j) for j in jobs]
