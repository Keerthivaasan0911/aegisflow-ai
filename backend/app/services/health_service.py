"""Business logic for reporting service health.

Kept separate from the route handler so the API layer stays a thin HTTP
adapter, per the project's clean-architecture rule.
"""

import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.schemas.health import DatabaseStatus, HealthResponse

logger = logging.getLogger(__name__)


def check_database(db: Session) -> DatabaseStatus:
    """Probe the database with SELECT 1: "ok", or "unreachable" if it fails.

    Never raises for a database failure, and never puts its details in the
    result: they can name hosts or users. Only the error type is logged. On
    success the probe's read-only transaction is ended at once, returning the
    connection to the pool; on failure the request's session, which the
    caller closes, holds nothing to release.
    """
    try:
        db.execute(text("SELECT 1"))
        db.rollback()
    except SQLAlchemyError as exc:
        logger.warning("Database health probe failed (%s).", type(exc).__name__)
        return "unreachable"
    return "ok"


def get_health_status(db: Session) -> HealthResponse:
    """Return the current health status of the AegisFlow AI backend."""
    settings = get_settings()
    return HealthResponse(
        status="healthy",
        service=settings.app_name,
        database=check_database(db),
    )
