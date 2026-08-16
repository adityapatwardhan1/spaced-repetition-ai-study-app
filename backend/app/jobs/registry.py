from collections.abc import Callable

from sqlalchemy.orm import Session

from app.jobs.queue import ProgressReporter

# kind -> handler(db, payload, progress)
JobHandler = Callable[[Session, dict, ProgressReporter], None]

_HANDLERS: dict[str, JobHandler] = {}


def register(kind: str) -> Callable[[JobHandler], JobHandler]:
    def decorator(fn: JobHandler) -> JobHandler:
        _HANDLERS[str(kind)] = fn
        return fn

    return decorator


def get_handler(kind: str) -> JobHandler:
    try:
        return _HANDLERS[kind]
    except KeyError:
        raise LookupError(f"No handler registered for job kind {kind!r}") from None


def registered_kinds() -> list[str]:
    return sorted(_HANDLERS)
