"""LLM service interface.

Any backend (Qwen 3 via a local OpenAI-compatible server, the mock
fallback, or a future alternative model) implements this, so
`app.services.root_cause_service` never depends on a specific provider.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class LLMUnavailableError(RuntimeError):
    """Raised when the LLM backend cannot be reached (e.g. server down)."""


class LLMResponseError(RuntimeError):
    """Raised when the LLM backend responds, but not in the expected shape."""


class LLMService(ABC):
    """Produces structured root-cause analysis from a prompt + context."""

    @abstractmethod
    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        """Return a dict with keys: root_cause, explanation, evidence,
        recommended_actions (and any provider-specific extras, which
        callers should ignore rather than error on).

        `prompt` is the fully-rendered prompt (see
        `app.llm.prompt_builder`) for real LLM backends to send.
        `context` is the same structured data (telemetry, ML prediction,
        retrieved knowledge chunks) the prompt was built from, so a
        deterministic/mock backend can reason over it directly instead
        of having to parse prose back out of the prompt.

        Raises `LLMUnavailableError` if the backend can't be reached at
        all, or `LLMResponseError` if it responds but not in a usable
        shape. Callers translate these into a clear HTTP error rather
        than crashing.
        """
