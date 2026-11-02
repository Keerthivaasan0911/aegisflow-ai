"""Health-check route."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.health import HealthResponse
from app.services.health_service import get_health_status

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Return service health status.

    Used by orchestration/monitoring tooling (and, later, Docker Compose
    healthchecks) to verify the backend is up and responding.

    Always HTTP 200 while the backend answers. Whether the database is
    reachable is reported in the `database` field, not by the status code.
    Declared with `def`, not `async def`: if the database is down, the
    connection attempt can take a while, and FastAPI's thread pool keeps
    that from blocking the event loop.
    """
    return get_health_status(db)
