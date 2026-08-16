import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Job, JobStatus

log = logging.getLogger(__name__)


def enqueue(
    db: Session,
    kind: str,
    payload: dict,
    *,
    max_attempts: int | None = None,
    run_after: datetime | None = None,
    progress_total: int = 0,
) -> Job:
    job = Job(
        kind=str(kind),
        payload=payload,
        status=JobStatus.pending,
        max_attempts=max_attempts or settings.worker_max_attempts,
        run_after=run_after or datetime.now(UTC),
        progress_total=progress_total,
    )
    db.add(job)
    db.flush()
    return job


def claim_next(db: Session, kinds: list[str] | None = None) -> Job | None:
    """Atomically claim one runnable job.

    SKIP LOCKED lets several workers poll the same table without blocking each
    other or handing the same job to two of them.
    """
    stmt = (
        select(Job)
        .where(Job.status == JobStatus.pending)
        .where(Job.run_after <= datetime.now(UTC))
        .order_by(Job.run_after, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if kinds:
        stmt = stmt.where(Job.kind.in_(kinds))

    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        return None

    job.status = JobStatus.running
    job.locked_at = datetime.now(UTC)
    job.attempts += 1
    db.flush()
    return job


def mark_succeeded(db: Session, job: Job) -> None:
    job.status = JobStatus.succeeded
    job.finished_at = datetime.now(UTC)
    job.locked_at = None
    job.progress = max(job.progress, job.progress_total)
    db.flush()


def mark_failed(db: Session, job: Job, error: str) -> None:
    """Retry with exponential backoff until max_attempts is exhausted."""
    job.last_error = error[:4000]
    job.locked_at = None
    if job.attempts >= job.max_attempts:
        job.status = JobStatus.failed
        job.finished_at = datetime.now(UTC)
    else:
        job.status = JobStatus.pending
        backoff = timedelta(seconds=min(300, 5 * (2 ** (job.attempts - 1))))
        job.run_after = datetime.now(UTC) + backoff
    db.flush()


class ProgressReporter:
    """Writes progress on its own short-lived transaction.

    Handlers run inside a long transaction; committing progress there would mean
    the UI sees nothing until the job finishes. This uses a separate session so
    the upload screen can show a live counter.
    """

    def __init__(self, job_id: UUID, session_factory):
        self.job_id = job_id
        self._session_factory = session_factory

    def update(
        self,
        *,
        current: int | None = None,
        total: int | None = None,
        message: str | None = None,
    ) -> None:
        with self._session_factory() as db:
            job = db.get(Job, self.job_id)
            if job is None:
                return
            if current is not None:
                job.progress = current
            if total is not None:
                job.progress_total = total
            if message is not None:
                job.progress_message = message[:300]
            db.commit()

    def add_usage(self, prompt_tokens: int, completion_tokens: int, cost_usd: float = 0.0) -> None:
        with self._session_factory() as db:
            job = db.get(Job, self.job_id)
            if job is None:
                return
            job.prompt_tokens += prompt_tokens
            job.completion_tokens += completion_tokens
            job.cost_usd += cost_usd
            db.commit()


class NullProgress(ProgressReporter):
    """No-op reporter for synchronous/inline execution and tests."""

    def __init__(self):  # noqa: D107
        pass

    def update(self, **kwargs) -> None:
        pass

    def add_usage(self, *args, **kwargs) -> None:
        pass
