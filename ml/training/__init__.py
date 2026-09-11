"""Dataset generation and model training scripts for the pipeline-failure model.

These scripts are run offline/manually — the FastAPI backend never
imports this package and never triggers training itself (see
`ml/inference/predictor.py` and `backend/app/ml/predictor.py` for the
inference-only, backend-facing side).
"""
