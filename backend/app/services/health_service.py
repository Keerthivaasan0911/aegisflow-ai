"""Business logic for reporting service health.

Kept separate from the route handler so the API layer stays a thin HTTP
adapter, per the project's clean-architecture rule.
"""

from app.core.config import get_settings
from app.schemas.health import HealthResponse


def get_health_status() -> HealthResponse:
    """Return the current health status of the AegisFlow AI backend."""
    settings = get_settings()
    return HealthResponse(status="healthy", service=settings.app_name)
