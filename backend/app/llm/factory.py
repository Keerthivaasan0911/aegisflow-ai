"""Select and cache an `LLMService` implementation based on configuration.

Mirrors `app.ml.predictor.get_predictor` / `app.rag.retriever.get_retriever`:
a single instance per process, built lazily on first use.
"""

from __future__ import annotations

from app.core.config import get_settings
from app.llm.base import LLMService
from app.llm.mock_provider import MockLLMService
from app.llm.openai_compatible_provider import OpenAICompatibleProvider
_llm_service: LLMService | None = None


def _build_llm_service() -> LLMService:
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider == "openai_compatible":
        return OpenAICompatibleProvider(
            base_url=settings.openai_compatible_base_url,
            model=settings.openai_compatible_model,
            timeout=settings.llm_timeout,
        )
    if provider == "mock":
        return MockLLMService()

    raise ValueError(
        f"Unknown llm_provider {provider!r}. Expected 'mock' or 'openai_compatible'."
    )


def get_llm_service() -> LLMService:
    """Return a process-wide `LLMService` singleton, built once."""
    global _llm_service
    if _llm_service is None:
        _llm_service = _build_llm_service()
    return _llm_service


def reset_llm_service_cache() -> None:
    """Clear the cached singleton. Used by tests to force a rebuild."""
    global _llm_service
    _llm_service = None
