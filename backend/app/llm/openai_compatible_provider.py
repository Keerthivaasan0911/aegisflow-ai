"""
OpenAI-compatible LLM provider.

Talks to a locally-running, OpenAI-compatible chat-completions server
(e.g. vLLM serving a Phi-4 model) over HTTP. This module does not
download or run any model itself — it's a thin HTTP client, configured
via `app.core.config.Settings` (`openai_compatible_base_url`, `phi4_model`,
`llm_timeout`). If no such server is running, `generate_analysis` raises
`LLMUnavailableError`; it never falls back to fabricating a response.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.llm.base import LLMResponseError, LLMService, LLMUnavailableError
from app.llm.copilot_prompt import COPILOT_REQUIRED_KEYS, COPILOT_SYSTEM_PROMPT
from app.llm.prompt_builder import SYSTEM_PROMPT

REQUIRED_KEYS = {"root_cause", "explanation", "evidence", "recommended_actions"}


class OpenAICompatibleProvider(LLMService):
    """LLM backend for a local OpenAI-compatible Phi-4 server."""

    def __init__(self, base_url: str, model: str, timeout: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout

    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        return self._complete_json(SYSTEM_PROMPT, prompt, REQUIRED_KEYS)

    def generate_copilot_answer(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        """The same server, timeout and error handling as root-cause analysis,
        with the Copilot's own system prompt and reply validation."""
        return self._complete_json(
            COPILOT_SYSTEM_PROMPT, prompt, COPILOT_REQUIRED_KEYS, require_object=True
        )

    def _complete_json(
        self,
        system_prompt: str,
        prompt: str,
        required_keys: set[str],
        *,
        require_object: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
        }

        try:
            response = httpx.post(
                f"{self._base_url}/chat/completions",
                json=payload,
                timeout=self._timeout,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(
                f"Could not reach OpenAI-compatible LLM server at {self._base_url}: {exc}"
            ) from exc

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMResponseError(
                f"Unexpected response shape from OpenAI-compatible LLM server: {exc}"
            ) from exc

        return self._parse_json_content(content, required_keys, require_object=require_object)

    @staticmethod
    def _parse_json_content(
        content: str,
        required_keys: set[str] = REQUIRED_KEYS,
        *,
        require_object: bool = False,
    ) -> dict[str, Any]:
        text = content.strip()
        # Tolerate a model that wraps JSON in a markdown code fence despite
        # instructions not to.
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMResponseError(f"LLM response was not valid JSON: {exc}") from exc

        if require_object and not isinstance(data, dict):
            raise LLMResponseError("LLM response was not a JSON object.")

        if not required_keys.issubset(data.keys()):
            missing = required_keys - data.keys()
            raise LLMResponseError(f"LLM response missing required key(s): {missing}")

        return data
