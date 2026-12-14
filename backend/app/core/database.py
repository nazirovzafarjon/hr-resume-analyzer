"""SQLAlchemy engine, session factory and declarative base.

No models or business logic live here, only database connectivity.
"""

import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class that all SQLAlchemy models inherit from."""


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def rollback_quietly(db: Session) -> None:
    """Roll back after a failure that is already being handled.

    For best-effort writes (audit, notifications, monitoring) that must never
    break the caller: if the rollback fails too (the connection is gone), that
    is logged at debug level instead of replacing the error being handled.
    """
    try:
        db.rollback()
    except Exception:  # noqa: BLE001 -- the original failure is already logged
        logger.debug("Rollback after a handled failure failed", exc_info=True)


def release_connection(db: Session) -> None:
    """End ``db``'s read-only transaction so its connection returns to the pool.

    An ``async`` endpoint must call this (in the thread pool, like any other
    database work) before it awaits slow I/O: an upload body, PDF reading, an
    AI provider. Otherwise every such request keeps a pooled connection while
    it waits, the pool runs dry under load, and the next checkout blocks the
    event loop, which freezes the whole API (seen in loadtest/).

    Loaded objects are expired afterwards: copy the values you still need
    first. Refuses a session with unsaved changes, which rolling back would
    silently drop.
    """
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("release_connection() on a session with unsaved changes")
    db.rollback()


def get_db():
    """FastAPI dependency that yields a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
