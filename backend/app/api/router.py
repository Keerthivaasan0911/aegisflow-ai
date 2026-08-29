"""Top-level API router.

Future route modules (auth, pipelines, telemetry, predictions, etc.) will
be registered here as they are built in later phases, keeping `main.py`
free of routing details.
"""

from fastapi import APIRouter

from app.api.health import router as health_router

api_router = APIRouter()
api_router.include_router(health_router)
