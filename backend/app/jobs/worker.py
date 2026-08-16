import logging
import signal
import sys
import time
import traceback

from app.config import settings
from app.db import SessionLocal, session_scope
from app.jobs import handlers  # noqa: F401  (registers handlers as a side effect)
from app.jobs.queue import ProgressReporter, claim_next, mark_failed, mark_succeeded
from app.jobs.registry import get_handler, registered_kinds

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
)
log = logging.getLogger("worker")

_shutdown = False


def _handle_signal(signum, _frame):
    global _shutdown
    log.info("Received signal %s, finishing current job then exiting", signum)
    _shutdown = True


def run_once() -> bool:
    """Claim and run at most one job. Returns True if a job was processed."""
    with session_scope() as db:
        job = claim_next(db)
        if job is None:
            return False
        job_id, kind, payload = job.id, job.kind, dict(job.payload)
        db.commit()  # release the row lock before doing slow work

        progress = ProgressReporter(job_id, SessionLocal)
        log.info("Running job %s (%s), attempt %s", job_id, kind, job.attempts)
        try:
            handler = get_handler(kind)
            handler(db, payload, progress)
        except Exception as exc:
            db.rollback()
            detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            log.error("Job %s (%s) failed: %s", job_id, kind, exc)
            fresh = db.get(type(job), job_id)
            if fresh is not None:
                mark_failed(db, fresh, detail)
        else:
            fresh = db.get(type(job), job_id)
            if fresh is not None:
                mark_succeeded(db, fresh)
            log.info("Job %s (%s) succeeded", job_id, kind)
    return True


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    log.info("Worker started. Handlers: %s", ", ".join(registered_kinds()))
    idle_logged = False
    while not _shutdown:
        try:
            did_work = run_once()
        except Exception:
            log.exception("Worker loop error; backing off")
            time.sleep(settings.worker_poll_seconds * 2)
            continue

        if did_work:
            idle_logged = False
        else:
            if not idle_logged:
                log.debug("No pending jobs; polling every %ss", settings.worker_poll_seconds)
                idle_logged = True
            time.sleep(settings.worker_poll_seconds)

    log.info("Worker stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
