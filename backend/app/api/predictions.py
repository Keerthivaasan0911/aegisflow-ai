"""Failure prediction routes.

The model is loaded once per process via `get_predictor` (a cached
singleton — see `app/ml/predictor.py`) and injected as a FastAPI
dependency, so it is not reloaded from disk on every request. This
endpoint only performs inference; it never trains or retrains the model.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.ml.predictor import PipelineFailurePredictor, get_predictor
from app.schemas.prediction import PredictionRequest, PredictionResponse
from app.services.prediction_service import PredictionServiceError, predict_failure

router = APIRouter(prefix="/predictions", tags=["predictions"])


@router.post("", response_model=PredictionResponse)
async def create_prediction(
    prediction_in: PredictionRequest,
    predictor: PipelineFailurePredictor = Depends(get_predictor),
) -> PredictionResponse:
    """Predict failure risk for one telemetry observation.

    Returns HTTP 503 (rather than crashing or returning a misleading
    result) if the trained model artifact isn't available — e.g. it
    hasn't been generated/trained yet in this environment.
    """
    try:
        return predict_failure(prediction_in, predictor)
    except PredictionServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
