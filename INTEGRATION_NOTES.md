# AegisFlow AI — Phase 3 ML Failure Prediction — Integration Notes

This archive contains only the files that are **new or modified** for
Phase 3. It is meant to be extracted **on top of** your existing local
project at `E:\aegisflow-ai` — it does not replace Phase 1 or Phase 2
files that aren't listed here.

## How to integrate

1. Extract this ZIP.
2. Copy every file/folder from the extracted archive into
   `E:\aegisflow-ai`, preserving the relative paths shown below —
   e.g. the archive's `ml/training/train_model.py` goes to
   `E:\aegisflow-ai\ml\training\train_model.py`.
   - `backend/pyproject.toml` will **overwrite** your existing one (it's
     your Phase 1/2 file plus 4 new ML dependencies appended — nothing
     removed).
   - `backend/app/api/router.py`, `backend/app/core/config.py`,
     `backend/app/ml/__init__.py`, `backend/tests/conftest.py`, and
     `README.md` are modified versions of existing Phase 1/2 files —
     they also overwrite, and were verified not to remove any existing
     functionality (health + telemetry endpoints/tests all still pass).
   - Everything else under `ml/` and the new files under `backend/app/`,
     `backend/tests/` are brand new.
3. From `E:\aegisflow-ai\backend`, run:
   ```
   poetry install
   ```
4. (Optional — the dataset/model are already included, pre-trained and
   verified, so this step is only needed if you want to regenerate them
   yourself, e.g. with a different sample size or seed):
   ```
   poetry run python -m ml.training.generate_dataset
   poetry run python -m ml.training.train_model
   ```
5. Run the tests:
   ```
   poetry run python -m pytest
   ```
   Expected: all tests pass (41 in the reference environment: 2 health +
   19 ML pipeline/predictions + 10 predictions-API + 10 telemetry).
6. Start the API:
   ```
   poetry run uvicorn app.main:app --reload
   ```
7. Verify:
   - `GET http://localhost:8000/health` → 200
   - `GET http://localhost:8000/docs` → Swagger UI, showing
     `POST /api/v1/predictions` alongside the existing health/telemetry
     routes
   - `POST http://localhost:8000/api/v1/predictions` with the example
     payload in the root `README.md` → 200 with a prediction

## What's NOT in this archive

Everything from Phase 1 and Phase 2 that Phase 3 didn't touch: the
FastAPI skeleton, Docker Compose setup, telemetry schema/model/service/
API, and their tests. Your existing local copies of those files are
untouched — don't delete anything at `E:\aegisflow-ai` before extracting
this archive.
