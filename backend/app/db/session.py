"""
Database engine and session management.

This module establishes the SQLAlchemy engine/session foundation for
PostgreSQL. No models or migrations are defined yet — that begins in
Phase 2, once authentication and core domain entities are introduced.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    """Base class for all future SQLAlchemy ORM models."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session per request.

    Not currently used by any route (there are no database-backed
    endpoints in Phase 1), but is provided so future endpoints can depend
    on it via `Depends(get_db)` without further plumbing changes.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
