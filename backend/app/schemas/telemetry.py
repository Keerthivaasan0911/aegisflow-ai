"""Pydantic schemas for pipeline telemetry.

`TelemetryCreate` is the request contract for ingesting one observation.
`TelemetryResponse` is the response contract returned to clients — it is
built from the SQLAlchemy model via `from_attributes`, so route handlers
never leak ORM objects directly. Since Phase 6.2 it also carries the
observation's automatic failure prediction, or null when none was stored.
"""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.prediction import PredictionResponse


class PipelineStatus(str, Enum):
    """Allowed values for a pipeline's status at the time of observation."""

    RUNNING = "running"
    WARNING = "warning"
    FAILED = "failed"
    COMPLETED = "completed"


class TelemetryCreate(BaseModel):
    """A single pipeline telemetry observation submitted to the API."""

    pipeline_id: str = Field(
        ..., min_length=1, description="Unique identifier of the pipeline or job."
    )
    timestamp: datetime = Field(..., description="When this observation was captured.")
    cpu_utilization: float = Field(
        ..., ge=0, le=100, description="CPU utilization percentage (0-100)."
    )
    memory_utilization: float = Field(
        ..., ge=0, le=100, description="Memory utilization percentage (0-100)."
    )
    kafka_lag: int = Field(..., ge=0, description="Kafka consumer lag, in messages.")
    retry_count: int = Field(..., ge=0, description="Number of retries observed.")
    processing_time_seconds: float = Field(
        ..., ge=0, description="Time taken to process the unit of work, in seconds."
    )
    task_failures: int = Field(..., ge=0, description="Number of task failures observed.")
    pipeline_status: PipelineStatus = Field(..., description="Pipeline status at observation time.")

    @field_validator("pipeline_id")
    @classmethod
    def pipeline_id_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("pipeline_id must not be empty")
        return value

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "pipeline_id": "orders_pipeline",
                "timestamp": "2026-08-30T10:00:00Z",
                "cpu_utilization": 85.5,
                "memory_utilization": 78.2,
                "kafka_lag": 1200,
                "retry_count": 2,
                "processing_time_seconds": 320.5,
                "task_failures": 0,
                "pipeline_status": "warning",
            }
        }
    )


class TelemetryResponse(BaseModel):
    """A stored telemetry record, as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    pipeline_id: str
    timestamp: datetime
    cpu_utilization: float
    memory_utilization: float
    kafka_lag: int
    retry_count: int
    processing_time_seconds: float
    task_failures: int
    pipeline_status: str
    created_at: datetime
    # Added in Phase 6.2, after every existing field. The existing
    # PredictionResponse shape, or None when the observation has no stored
    # prediction (model unavailable, or ingested before Phase 6.2).
    prediction: PredictionResponse | None = None

    @field_validator("prediction", mode="before")
    @classmethod
    def prediction_from_stored_row(cls, value: Any) -> Any:
        """Accept the stored TelemetryPrediction row as well as plain data.

        PredictionResponse does not enable from_attributes itself (it is
        normally built from a dict), so the ORM row is converted explicitly.
        """
        if value is None or isinstance(value, (dict, PredictionResponse)):
            return value
        return PredictionResponse.model_validate(value, from_attributes=True)
