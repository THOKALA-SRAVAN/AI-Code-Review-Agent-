"""SQLAlchemy engine, session factory, and FastAPI dependency."""

import logging
from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


def _build_engine_kwargs(database_url: str) -> dict[str, Any]:
    """Return engine kwargs appropriate for the target database dialect."""
    if database_url.startswith("sqlite"):
        # SQLite is single-file; connection pool must allow same-thread use
        return {
            "connect_args": {"check_same_thread": False},
            "pool_pre_ping": True,
        }
    settings = get_settings()
    return {
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_pre_ping": True,
    }


def _create_engine():
    settings = get_settings()
    url = settings.database_url
    kwargs = _build_engine_kwargs(url)
    engine = create_engine(url, **kwargs)

    # Enable WAL mode for SQLite — better concurrent read performance
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    logger.info("Database engine created for %s", url.split("@")[-1])
    return engine


engine = _create_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def create_tables() -> None:
    """Create all tables defined in ORM models (idempotent, for dev/testing)."""
    from app import models  # noqa: F401 — import triggers model registration

    Base.metadata.create_all(bind=engine)
    logger.info("Database tables created / verified")


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session and closes it after use."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_db_connection() -> str:
    """Return 'ok' if the database is reachable, 'error' otherwise."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        return "error"
