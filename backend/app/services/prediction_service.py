"""Business logic for pipeline failure prediction.

Kept separate from the route handler (`app/api/predictions.py`) per the
project's clean-architecture rule. This module doesn't do any ML work
itself — it delegates to `app.ml.predictor`, whose job is solely to load
the trained artifact and run inference.
"""

from app.ml.predictor import ModelNotAvailableError, PipelineFailurePredictor
from app.schemas.prediction import PredictionRequest, PredictionResponse
from app.schemas.telemetry import TelemetryCreate


class PredictionServiceError(RuntimeError):
    """Raised when a prediction cannot be produced (e.g. model unavailable)."""


def predict_failure(
    request: PredictionRequest, predictor: PipelineFailurePredictor
) -> PredictionResponse:
    """Run failure prediction on one telemetry observation.

    Raises `PredictionServiceError` if the model isn't loaded/available,
    so the route handler can translate that into a clear HTTP error
    instead of a raw 500.
    """
    features = request.model_dump()
    try:
        result = predictor.predict(features)
    except ModelNotAvailableError as exc:
        raise PredictionServiceError(str(exc)) from exc

    return PredictionResponse(**result)


def prediction_request_from_telemetry(telemetry: TelemetryCreate) -> PredictionRequest:
    """Map an ingested telemetry observation onto the model's prediction request.

    This is the one place where the telemetry API's field names meet the
    ML feature names. `task_failures` and `pipeline_status` describe the
    observation but are not model features, so they are not passed on.
    Units already match (percentages, messages, counts, seconds), and the
    two schemas share the same bounds, so valid telemetry always maps to
    a valid request.
    """
    return PredictionRequest(
        cpu_usage=telemetry.cpu_utilization,
        memory_usage=telemetry.memory_utilization,
        kafka_lag=telemetry.kafka_lag,
        retry_count=telemetry.retry_count,
        processing_time=telemetry.processing_time_seconds,
    )
