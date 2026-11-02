"""Phase 7: the RCA provider contract, pinned before Copilot support was added.

These tests were written against, and pass on, the provider as it was before
Phase 7. They must keep passing: the Copilot reuses the same HTTP and JSON
handling, so the RCA request payload and parsing behaviour must not change.
No network is used; `httpx.post` is replaced with a recorder.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.llm.base import LLMResponseError, LLMService, LLMUnavailableError
from app.llm.openai_compatible_provider import OpenAICompatibleProvider
from app.llm.prompt_builder import SYSTEM_PROMPT

BASE_URL = "http://llm.test/v1"
VALID_ANALYSIS = {
    "root_cause": "Kafka consumer lag.",
    "explanation": "Lag is far above normal.",
    "evidence": ["kafka_lag = 7500"],
    "recommended_actions": ["Check consumer group health."],
}


class Recorder:
    """Stands in for `httpx.post`, returning a canned chat-completions reply."""

    def __init__(self, content: str | None = None, status: int = 200) -> None:
        self.calls: list[dict[str, Any]] = []
        self.content = json.dumps(VALID_ANALYSIS) if content is None else content
        self.status = status

    def __call__(self, url: str, *, json: dict[str, Any], timeout: float) -> httpx.Response:
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        body = {"choices": [{"message": {"content": self.content}}]}
        return httpx.Response(self.status, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(base_url=BASE_URL + "/", model="phi-4-test", timeout=7.5)


def test_rca_request_payload_is_unchanged(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = Recorder()
    monkeypatch.setattr(httpx, "post", recorder)

    result = provider.generate_analysis("PROMPT TEXT", {"telemetry": {}})

    assert result == VALID_ANALYSIS
    assert recorder.calls == [
        {
            "url": "http://llm.test/v1/chat/completions",  # trailing slash stripped
            "json": {
                "model": "phi-4-test",
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": "PROMPT TEXT"},
                ],
                "temperature": 0.2,
            },
            "timeout": 7.5,
        }
    ]


def test_rca_accepts_a_fenced_json_reply(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(httpx, "post", Recorder("```json\n" + json.dumps(VALID_ANALYSIS) + "\n```"))
    assert provider.generate_analysis("p", {}) == VALID_ANALYSIS


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json at all", "not valid JSON"),
        (json.dumps({"root_cause": "x"}), "missing required key"),
    ],
)
def test_rca_rejects_unusable_replies(
    provider: OpenAICompatibleProvider,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    message: str,
) -> None:
    monkeypatch.setattr(httpx, "post", Recorder(content))
    with pytest.raises(LLMResponseError, match=message):
        provider.generate_analysis("p", {})


def test_rca_maps_http_failures_to_unavailable(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(httpx, "post", Recorder(status=503))
    with pytest.raises(LLMUnavailableError):
        provider.generate_analysis("p", {})


def test_rca_maps_a_malformed_envelope_to_a_response_error(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_choices(url: str, *, json: dict[str, Any], timeout: float) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", no_choices)
    with pytest.raises(LLMResponseError):
        provider.generate_analysis("p", {})


def test_existing_style_fakes_still_instantiate() -> None:
    """Test doubles that implement only `generate_analysis` must keep working."""

    class AnalysisOnly(LLMService):
        def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
            return dict(VALID_ANALYSIS)

    assert AnalysisOnly().generate_analysis("p", {}) == VALID_ANALYSIS
