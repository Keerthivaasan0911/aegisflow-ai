"""Business logic for pipeline failure prediction.

Kept separate from the route handler (`app/api/predictions.py`) per the
project's clean-architecture rule. This module doesn't do any ML work
itself — it delegates to `app.ml.predictor`, whose job is solely to load
the trained artifact and run inference.
"""

from app.ml.predictor import ModelNotAvailableError, PipelineFailurePredictor
from app.schemas.prediction import PredictionRequest, PredictionResponse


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
