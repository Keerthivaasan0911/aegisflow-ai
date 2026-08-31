"""Telemetry ingestion and retrieval routes.

Route handlers here are intentionally thin: they validate input via
Pydantic (handled automatically by FastAPI), delegate all database work
to `app.services.telemetry_service`, and shape the response via
`TelemetryResponse`. No business logic lives in this module.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.telemetry import TelemetryCreate, TelemetryResponse
from app.services import telemetry_service

router = APIRouter(prefix="/telemetry", tags=["telemetry"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
DEFAULT_RECENT_LIMIT = 10
MAX_RECENT_LIMIT = 100


@router.post("", response_model=TelemetryResponse, status_code=201)
async def ingest_telemetry(
    telemetry_in: TelemetryCreate, db: Session = Depends(get_db)
) -> TelemetryResponse:
    """Accept one telemetry observation and store it."""
    record = telemetry_service.create_telemetry_record(db, telemetry_in)
    return TelemetryResponse.model_validate(record)


@router.get("/{pipeline_id}", response_model=list[TelemetryResponse])
async def list_telemetry(
    pipeline_id: str,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT, description="Max records to return."),
    offset: int = Query(0, ge=0, description="Number of records to skip."),
    db: Session = Depends(get_db),
) -> list[TelemetryResponse]:
    """Return telemetry history for a pipeline, newest first.

    Returns an empty list (HTTP 200) if the pipeline has no telemetry —
    this phase has no pipeline registry to distinguish "unknown pipeline"
    from "no telemetry yet", so both cases are represented identically.
    """
    records = telemetry_service.get_telemetry_for_pipeline(
        db, pipeline_id, limit=limit, offset=offset
    )
    return [TelemetryResponse.model_validate(record) for record in records]


@router.get("/{pipeline_id}/recent", response_model=list[TelemetryResponse])
async def recent_telemetry(
    pipeline_id: str,
    limit: int = Query(
        DEFAULT_RECENT_LIMIT, ge=1, le=MAX_RECENT_LIMIT, description="Max recent records to return."
    ),
    db: Session = Depends(get_db),
) -> list[TelemetryResponse]:
    """Return the most recent telemetry observations for a pipeline."""
    records = telemetry_service.get_recent_telemetry(db, pipeline_id, limit=limit)
    return [TelemetryResponse.model_validate(record) for record in records]
