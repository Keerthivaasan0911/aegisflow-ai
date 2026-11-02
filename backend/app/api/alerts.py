"""Pipeline alert endpoints (Phase 6.5).

Alerts are created and auto-resolved by telemetry ingestion; these routes
read them and apply the two manual transitions, acknowledge and resolve.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.alert import AlertResponse, AlertStatusFilter
from app.services import alert_service
from app.services.alert_service import AlertNotFoundError, AlertStateError

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertResponse])
async def list_alerts(
    status_filter: AlertStatusFilter = Query(
        AlertStatusFilter.ACTIVE,
        alias="status",
        description="active (open or acknowledged), open, acknowledged, resolved, or all.",
    ),
    pipeline_id: str | None = Query(None, min_length=1, max_length=255),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[AlertResponse]:
    """List alerts, newest first. An empty list when none match."""
    alerts = alert_service.list_alerts(db, status_filter, pipeline_id, limit)
    return [AlertResponse.model_validate(alert) for alert in alerts]


@router.get("/{alert_id}", response_model=AlertResponse)
async def get_alert(alert_id: int, db: Session = Depends(get_db)) -> AlertResponse:
    try:
        alert = alert_service.get_alert(db, alert_id)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return AlertResponse.model_validate(alert)


@router.post("/{alert_id}/acknowledge", response_model=AlertResponse)
async def acknowledge_alert(alert_id: int, db: Session = Depends(get_db)) -> AlertResponse:
    """OPEN → ACKNOWLEDGED. Repeating it is harmless; a resolved alert gives 409."""
    try:
        alert = alert_service.acknowledge_alert(db, alert_id)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AlertStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return AlertResponse.model_validate(alert)


@router.post("/{alert_id}/resolve", response_model=AlertResponse)
async def resolve_alert(alert_id: int, db: Session = Depends(get_db)) -> AlertResponse:
    """OPEN or ACKNOWLEDGED → RESOLVED (manual). Repeating it is harmless."""
    try:
        alert = alert_service.resolve_alert(db, alert_id)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return AlertResponse.model_validate(alert)
