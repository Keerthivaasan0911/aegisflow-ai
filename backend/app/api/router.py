"""Top-level API router.

Future route modules (auth, pipelines, etc.) will be registered here as
they are built in later phases, keeping `main.py` free of routing
details.

`health` stays unversioned at the root (`GET /health`), matching the
Phase 1 convention used by monitoring tooling. Versioned domain routes —
`telemetry` (Phase 2), `predictions` (Phase 3), and `root-cause-analysis`
(Phase 4) — are mounted under `settings.api_v1_prefix` (`/api/v1`).
"""

from fastapi import APIRouter

from app.api.alerts import router as alerts_router
from app.api.copilot import router as copilot_router
from app.api.health import router as health_router
from app.api.predictions import router as predictions_router
from app.api.root_cause import router as root_cause_router
from app.api.telemetry import router as telemetry_router
from app.core.config import get_settings

settings = get_settings()

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(telemetry_router, prefix=settings.api_v1_prefix)
api_router.include_router(predictions_router, prefix=settings.api_v1_prefix)
api_router.include_router(root_cause_router, prefix=settings.api_v1_prefix)
api_router.include_router(alerts_router, prefix=settings.api_v1_prefix)
api_router.include_router(copilot_router, prefix=settings.api_v1_prefix)
