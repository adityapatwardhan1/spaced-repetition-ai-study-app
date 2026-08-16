from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@event.listens_for(engine, "connect")
def _configure_vector_search(dbapi_connection, connection_record):
    """Tune HNSW per connection.

    ef_search trades latency for recall. iterative_scan matters more here: nearly
    every retrieval filters by study_set_id, which is exactly the overfiltering
    case where a plain HNSW scan returns fewer rows than the LIMIT asks for.
    """
    with dbapi_connection.cursor() as cur:
        cur.execute(f"SET hnsw.ef_search = {settings.hnsw_ef_search}")
        cur.execute("SET hnsw.iterative_scan = 'relaxed_order'")
    dbapi_connection.commit()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ping() -> bool:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
