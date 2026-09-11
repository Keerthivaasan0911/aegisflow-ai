"""
ML failure-prediction integration (Phase 3).

Loads the trained RandomForest model artifact produced by
`ml/training/train_model.py` and serves predictions to the API layer via
`app.services.prediction_service`. Training happens entirely outside this
package/process — see `predictor.py` for details.
"""
