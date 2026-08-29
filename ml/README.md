# AegisFlow AI — ML Workspace

**Status: empty (planned for Phase 4).**

This directory will hold the machine-learning workflow for failure
prediction, separate from the backend service so notebooks, datasets, and
training scripts don't bloat the API deployment.

Planned layout:

```
ml/
├── datasets/    # Raw / processed training data (not committed if large — see .gitignore)
├── notebooks/   # Exploratory analysis and model prototyping
├── training/    # Training scripts and pipelines (scikit-learn / XGBoost / LightGBM / PyTorch)
├── inference/   # Batch/online inference code, model loading utilities
└── README.md
```

No training code, models, or datasets are added in Phase 1. Integration
with the backend (`backend/app/ml/`) will happen once a trained model
exists and a serving strategy is agreed.
