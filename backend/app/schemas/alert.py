"""Pydantic schemas for pipeline alerts (Phase 6.5)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class AlertStatus(str, Enum):
    """Lifecycle: OPEN → ACKNOWLEDGED → RESOLVED, or OPEN → RESOLVED.

    RESOLVED is terminal; a later HIGH observation opens a new alert.
    """

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class AlertResolution(str, Enum):
    """How a resolved alert ended."""

    AUTO = "auto"
    MANUAL = "manual"


class AlertStatusFilter(str, Enum):
    """`status` filter for listing alerts. `active` is open or acknowledged."""

    ACTIVE = "active"
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    ALL = "all"


class AlertResponse(BaseModel):
    """One alert. Internal recovery bookkeeping is not exposed."""

    id: int
    pipeline_id: str
    status: AlertStatus
    first_telemetry_id: int | None = Field(
        None, description="The observation that opened the alert (null if since deleted)."
    )
    last_telemetry_id: int | None = Field(
        None, description="The latest HIGH observation (null if since deleted)."
    )
    opened_at: datetime = Field(..., description="Timestamp of the first HIGH observation.")
    last_seen_at: datetime = Field(..., description="Timestamp of the latest HIGH observation.")
    high_observation_count: int
    peak_failure_probability: float = Field(..., ge=0.0, le=1.0)
    latest_failure_probability: float = Field(..., ge=0.0, le=1.0)
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None
    resolution: AlertResolution | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
