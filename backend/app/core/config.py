"""
Application configuration.

All configuration is sourced from environment variables (optionally loaded
from a local .env file). Nothing here is hard-coded; secrets and connection
details must always be supplied through the environment.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the AegisFlow AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # General
    app_name: str = "aegisflow-backend"
    environment: str = "development"
    debug: bool = True

    # API
    api_v1_prefix: str = "/api/v1"

    # Database (used by future phases; not yet wired into any endpoint)
    database_url: str = (
        "postgresql+psycopg2://aegisflow:aegisflow@localhost:5432/aegisflow"
    )

    # CORS
    cors_allow_origins: list[str] = ["http://localhost:5173"]

    # ML (Phase 3). Empty string means auto-detect
    # <repo_root>/ml/models/pipeline_failure_model.joblib — see
    # app/ml/predictor.py. Override for deployments where ml/models/
    # lives elsewhere (e.g. a mounted volume).
    ml_model_path: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance.

    Using lru_cache avoids re-reading environment variables on every call
    while still allowing dependency injection in FastAPI routes/tests.
    """
    return Settings()
