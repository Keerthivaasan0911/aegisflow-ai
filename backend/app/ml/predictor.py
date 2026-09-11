"""
ML model loading and inference for the FastAPI backend.

Wraps the trained scikit-learn RandomForestClassifier artifact produced
by `ml/training/train_model.py`. The backend only ever loads the
already-trained artifact and serves predictions — it never trains or
retrains the model. Training and inference are deliberately kept in
separate processes/entry points.

This module is the backend-facing counterpart to
`ml/inference/predictor.py` (used for standalone/offline inference). Both
load the same model artifact and apply the same documented risk
thresholds; keeping them separate means the deployed backend doesn't need
the top-level `ml/` package on its import path (see
`infrastructure/docker/backend.Dockerfile`, which only copies `backend/`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from app.core.config import get_settings

FEATURE_ORDER = [
    "cpu_usage",
    "memory_usage",
    "kafka_lag",
    "retry_count",
    "processing_time",
]

# Risk-level probability thresholds — identical to, and must be kept in
# sync with, ml/training/train_model.py and ml/inference/predictor.py:
#   probability < LOW_RISK_MAX                  -> "LOW"
#   LOW_RISK_MAX <= probability < HIGH_RISK_MIN  -> "MEDIUM"
#   probability >= HIGH_RISK_MIN                 -> "HIGH"
LOW_RISK_MAX = 0.3
HIGH_RISK_MIN = 0.7


class ModelNotAvailableError(RuntimeError):
    """Raised when the trained model artifact cannot be found or loaded."""


def _default_model_path() -> Path:
    # backend/app/ml/predictor.py -> <repo_root>/ml/models/pipeline_failure_model.joblib
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "ml" / "models" / "pipeline_failure_model.joblib"


class PipelineFailurePredictor:
    """Loads the trained model once (on construction) and serves predictions.

    Loading failures (missing artifact, corrupt file, version mismatch)
    are captured rather than raised from `__init__`, so a missing model
    doesn't crash the whole FastAPI application — the prediction endpoint
    surfaces a clear HTTP 503 instead. See `is_ready` / `load_error`.
    """

    def __init__(self, model_path: Path | str | None = None) -> None:
        settings = get_settings()
        configured_path = getattr(settings, "ml_model_path", "") or ""
        self._model_path = (
            Path(model_path)
            if model_path is not None
            else (Path(configured_path) if configured_path else _default_model_path())
        )
        self._model = None
        self._load_error: str | None = None
        self._load()

    def _load(self) -> None:
        try:
            self._model = joblib.load(self._model_path)
        except FileNotFoundError:
            self._load_error = (
                f"Model artifact not found at {self._model_path}. Generate and train "
                "it with `python -m ml.training.generate_dataset` followed by "
                "`python -m ml.training.train_model`."
            )
        except Exception as exc:  # noqa: BLE001 - any load failure should degrade, not crash
            self._load_error = f"Failed to load model artifact at {self._model_path}: {exc}"

    @property
    def is_ready(self) -> bool:
        return self._model is not None

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        if self._model is None:
            raise ModelNotAvailableError(self._load_error or "Model is not loaded.")

        missing = [name for name in FEATURE_ORDER if name not in features]
        if missing:
            raise ValueError(f"Missing required feature(s): {', '.join(missing)}")

        ordered_values = pd.DataFrame([features], columns=FEATURE_ORDER)
        probability = float(self._model.predict_proba(ordered_values)[0][1])
        prediction = bool(probability >= 0.5)

        return {
            "failure_prediction": prediction,
            "failure_probability": round(probability, 4),
            "risk_level": self._risk_level(probability),
        }

    @staticmethod
    def _risk_level(probability: float) -> str:
        if probability < LOW_RISK_MAX:
            return "LOW"
        if probability < HIGH_RISK_MIN:
            return "MEDIUM"
        return "HIGH"


_predictor: PipelineFailurePredictor | None = None


def get_predictor() -> PipelineFailurePredictor:
    """Return a process-wide predictor singleton, loading the model once.

    FastAPI route handlers depend on this via `Depends(get_predictor)` so
    the model is loaded a single time per process rather than on every
    request.
    """
    global _predictor
    if _predictor is None:
        _predictor = PipelineFailurePredictor()
    return _predictor


def reset_predictor_cache() -> None:
    """Clear the cached singleton. Used by tests to force a reload."""
    global _predictor
    _predictor = None
