"""Telemetry ingestion and retrieval routes.

Route handlers here are intentionally thin: they validate input via
Pydantic (handled automatically by FastAPI), delegate all database work
to `app.services.telemetry_service`, and shape the response via
`TelemetryResponse`. No business logic lives in this module.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.ml.predictor import PipelineFailurePredictor, get_predictor
from app.schemas.root_cause import AutomaticRootCauseAnalysisResponse
from app.schemas.telemetry import TelemetryCreate, TelemetryResponse
from app.services import telemetry_service
from app.services.root_cause_service import RootCauseProviders, get_root_cause_providers

router = APIRouter(prefix="/telemetry", tags=["telemetry"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
DEFAULT_RECENT_LIMIT = 10
MAX_RECENT_LIMIT = 100


@router.post("", response_model=TelemetryResponse, status_code=201)
def ingest_telemetry(
    telemetry_in: TelemetryCreate,
    db: Session = Depends(get_db),
    predictor: PipelineFailurePredictor = Depends(get_predictor),
    root_cause_providers: RootCauseProviders = Depends(get_root_cause_providers),
) -> TelemetryResponse:
    """Accept one telemetry observation, store it, and attach its automatic prediction.

    The prediction comes from the existing Random Forest predictor via the
    prediction service and is best-effort: if it cannot be produced, the
    observation is still stored and returned with `prediction: null`. This
    endpoint never fails because the model is unavailable.

    When the stored prediction is HIGH risk, an automatic root-cause
    analysis is then attempted and stored (see
    `GET /{pipeline_id}/root-cause-analysis/latest`). It is best-effort too
    and never changes this response or its status.

    Declared with `def`, not `async def`: FastAPI then runs it in its worker
    thread pool, so a slow analysis (RAG plus the language model, up to the
    configured LLM timeout) blocks only this request, never the event loop
    serving every other request.
    """
    record = telemetry_service.create_telemetry_record(
        db, telemetry_in, predictor, root_cause_providers
    )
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


@router.get(
    "/{pipeline_id}/root-cause-analysis/latest",
    response_model=AutomaticRootCauseAnalysisResponse | None,
)
async def latest_root_cause_analysis(
    pipeline_id: str, db: Session = Depends(get_db)
) -> AutomaticRootCauseAnalysisResponse | None:
    """Return the newest automatic root-cause analysis for a pipeline.

    Returns `null` (HTTP 200) when the pipeline has no analysis yet — the
    same convention as the list endpoints returning an empty list.
    """
    return telemetry_service.get_latest_root_cause_analysis(db, pipeline_id)
