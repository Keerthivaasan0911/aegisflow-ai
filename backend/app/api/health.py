"""Health-check route."""

from fastapi import APIRouter

from app.schemas.health import HealthResponse
from app.services.health_service import get_health_status

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service health status.

    Used by orchestration/monitoring tooling (and, later, Docker Compose
    healthchecks) to verify the backend is up and responding.
    """
    return get_health_status()
