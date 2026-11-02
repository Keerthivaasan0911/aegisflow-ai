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

    # RAG (Phase 4). Empty string means auto-detect relative to repo
    # root — see app/rag/retriever.py.
    rag_documents_path: str = ""
    rag_index_path: str = ""
    # "tfidf" (default, local/offline) or
    # "sentence-transformers:<model-name>" — see rag/embeddings/.
    embedding_model: str = "tfidf"

    # LLM / OpenAI-compatible provider (Phase 4). "mock" (default) uses a deterministic,,
    # rule-based fallback that needs no running server — safe for tests
    # and fresh checkouts. Set to "openai_compatible" once a local OpenAI-compatible
    # server (e.g. vLLM) is actually running at openai_compatible_base_url.
    llm_provider: str = "mock"
    openai_compatible_base_url: str = "http://localhost:8001/v1"
    openai_compatible_model: str = "inferenceport-ai/Phi-4-mini-instruct-Q4_K_M-GGUF:Q4_K_M"
    llm_timeout: float = 30.0

    # Alerts (Phase 6.5): an active alert resolves automatically after this
    # many consecutive non-HIGH stored predictions for its pipeline. A
    # lifecycle rule over the model's own outputs, not a risk threshold.
    alert_auto_resolve_after: int = 4


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance.

    Using lru_cache avoids re-reading environment variables on every call
    while still allowing dependency injection in FastAPI routes/tests.
    """
    return Settings()
