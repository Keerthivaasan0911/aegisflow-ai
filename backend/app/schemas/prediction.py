"""Pydantic schemas for pipeline failure prediction.

`PredictionRequest` is a prediction-specific schema rather than a reuse
of `app.schemas.telemetry.TelemetryCreate`: predictions don't need
`pipeline_id` / `timestamp` / `pipeline_status` / `task_failures` (those
identify and store a telemetry observation, they don't feed the ML
model), and field names here (`cpu_usage`, `memory_usage`) match the ML
feature contract established in `ml/training/generate_dataset.py`.
"""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class RiskLevel(str, Enum):
    """Risk band derived from the model's failure probability.

    See `app/ml/predictor.py` for the documented probability thresholds.
    """

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class PredictionRequest(BaseModel):
    """Telemetry features submitted for a failure prediction."""

    cpu_usage: float = Field(..., ge=0, le=100, description="CPU utilization percentage (0-100).")
    memory_usage: float = Field(
        ..., ge=0, le=100, description="Memory utilization percentage (0-100)."
    )
    kafka_lag: int = Field(..., ge=0, description="Kafka consumer lag, in messages.")
    retry_count: int = Field(..., ge=0, description="Number of retries observed.")
    processing_time: float = Field(..., ge=0, description="Processing time in seconds.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "cpu_usage": 95,
                "memory_usage": 91,
                "kafka_lag": 4200,
                "retry_count": 4,
                "processing_time": 800,
            }
        }
    )


class PredictionResponse(BaseModel):
    """Model output for one telemetry observation."""

    failure_prediction: bool
    failure_probability: float = Field(..., ge=0, le=1)
    risk_level: RiskLevel

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "failure_prediction": True,
                "failure_probability": 0.81,
                "risk_level": "HIGH",
            }
        }
    )
