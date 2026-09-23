"""Tests for the Phase 4 LLM layer: mock provider, prompt builder, OpenAI-compatible provider."""

from __future__ import annotations

import pytest

from app.llm.base import LLMResponseError, LLMUnavailableError
from app.llm.mock_provider import MockLLMService
from app.llm.prompt_builder import PROMPT_VERSION, build_root_cause_prompt
from app.llm.openai_compatible_provider import OpenAICompatibleProvider

NORMAL_TELEMETRY = {
    "cpu_usage": 20,
    "memory_usage": 25,
    "kafka_lag": 30,
    "retry_count": 0,
    "processing_time": 40,
}

HIGH_RISK_TELEMETRY = {
    "cpu_usage": 92,
    "memory_usage": 88,
    "kafka_lag": 7500,
    "retry_count": 8,
    "processing_time": 420,
}

HIGH_RISK_PREDICTION = {
    "failure_prediction": True,
    "failure_probability": 0.8434,
    "risk_level": "HIGH",
}

LOW_RISK_PREDICTION = {
    "failure_prediction": False,
    "failure_probability": 0.01,
    "risk_level": "LOW",
}


# --- Prompt builder -----------------------------------------------------


def test_build_prompt_includes_telemetry_and_prediction() -> None:
    prompt = build_root_cause_prompt(HIGH_RISK_TELEMETRY, HIGH_RISK_PREDICTION, [])
    assert "kafka_lag: 7500" in prompt
    assert "failure_probability: 0.8434" in prompt
    assert "risk_level: HIGH" in prompt


def test_build_prompt_includes_retrieved_context() -> None:
    chunks = [{"text": "Kafka lag troubleshooting info.", "source": "kafka_consumer_lag.md"}]
    prompt = build_root_cause_prompt(HIGH_RISK_TELEMETRY, HIGH_RISK_PREDICTION, chunks)
    assert "kafka_consumer_lag.md" in prompt
    assert "Kafka lag troubleshooting info." in prompt


def test_build_prompt_notes_missing_context_when_empty() -> None:
    prompt = build_root_cause_prompt(NORMAL_TELEMETRY, LOW_RISK_PREDICTION, [])
    assert "No relevant knowledge base documents" in prompt


def test_prompt_version_is_stable_identifier() -> None:
    assert PROMPT_VERSION == "root_cause_v1"


# --- Mock LLM provider -----------------------------------------------------


def test_mock_llm_returns_required_keys() -> None:
    service = MockLLMService()
    context = {
        "telemetry": HIGH_RISK_TELEMETRY,
        "prediction": HIGH_RISK_PREDICTION,
        "retrieved_chunks": [],
    }
    result = service.generate_analysis(prompt="irrelevant for the mock", context=context)
    assert set(result.keys()) >= {"root_cause", "explanation", "evidence", "recommended_actions"}
    assert isinstance(result["evidence"], list) and len(result["evidence"]) > 0
    assert isinstance(result["recommended_actions"], list) and len(result["recommended_actions"]) > 0


def test_mock_llm_identifies_kafka_lag_as_top_signal() -> None:
    service = MockLLMService()
    context = {
        "telemetry": HIGH_RISK_TELEMETRY,
        "prediction": HIGH_RISK_PREDICTION,
        "retrieved_chunks": [],
    }
    result = service.generate_analysis(prompt="", context=context)
    assert "kafka" in result["root_cause"].lower()


def test_mock_llm_normal_telemetry_has_no_strong_signal() -> None:
    service = MockLLMService()
    context = {
        "telemetry": NORMAL_TELEMETRY,
        "prediction": LOW_RISK_PREDICTION,
        "retrieved_chunks": [],
    }
    result = service.generate_analysis(prompt="", context=context)
    assert "no single telemetry signal" in result["root_cause"].lower()


def test_mock_llm_never_invents_telemetry_values() -> None:
    """Every telemetry value passed in must appear, verbatim, in the evidence."""
    service = MockLLMService()
    context = {
        "telemetry": HIGH_RISK_TELEMETRY,
        "prediction": HIGH_RISK_PREDICTION,
        "retrieved_chunks": [],
    }
    result = service.generate_analysis(prompt="", context=context)
    evidence_text = " ".join(result["evidence"])
    for value in HIGH_RISK_TELEMETRY.values():
        assert str(value) in evidence_text or str(float(value)) in evidence_text


def test_mock_llm_notes_retrieved_sources_in_evidence() -> None:
    service = MockLLMService()
    context = {
        "telemetry": HIGH_RISK_TELEMETRY,
        "prediction": HIGH_RISK_PREDICTION,
        "retrieved_chunks": [{"text": "...", "source": "kafka_consumer_lag.md", "score": 0.4}],
    }
    result = service.generate_analysis(prompt="", context=context)
    assert any("kafka_consumer_lag.md" in item for item in result["evidence"])


# --- OpenAI-compatible provider (unavailable / malformed response handling) -----------------------------------------------------


def test_openai_compatible_provider_raises_unavailable_when_server_unreachable() -> None:
    provider = OpenAICompatibleProvider(
        base_url="http://localhost:1", model="openai-compatible-test", timeout=0.5
    )
    with pytest.raises(LLMUnavailableError):
        provider.generate_analysis("some prompt", context={})


def test_openai_compatible_provider_parses_valid_json_content() -> None:
    provider = OpenAICompatibleProvider(base_url="http://example.invalid", model="m", timeout=1.0)
    content = (
        '{"root_cause": "x", "explanation": "y", "evidence": ["a"], '
        '"recommended_actions": ["b"]}'
    )
    parsed = provider._parse_json_content(content)
    assert parsed["root_cause"] == "x"


def test_openai_compatible_provider_parses_markdown_fenced_json() -> None:
    provider = OpenAICompatibleProvider(base_url="http://example.invalid", model="m", timeout=1.0)
    content = (
        "```json\n"
        '{"root_cause": "x", "explanation": "y", "evidence": [], "recommended_actions": []}'
        "\n```"
    )
    parsed = provider._parse_json_content(content)
    assert parsed["root_cause"] == "x"


def test_openai_compatible_provider_raises_response_error_on_invalid_json() -> None:
    provider = OpenAICompatibleProvider(base_url="http://example.invalid", model="m", timeout=1.0)
    with pytest.raises(LLMResponseError):
        provider._parse_json_content("this is not json")


def test_openai_compatible_provider_raises_response_error_on_missing_keys() -> None:
    provider = OpenAICompatibleProvider(base_url="http://example.invalid", model="m", timeout=1.0)
    with pytest.raises(LLMResponseError):
        provider._parse_json_content('{"root_cause": "x"}')


def test_openai_compatible_provider_can_be_constructed_without_a_running_server() -> None:
    """Construction/import must succeed even with no OpenAI-compatible server reachable."""
    provider = OpenAICompatibleProvider(
        base_url="http://localhost:1", model="openai-compatible-test", timeout=0.5
    )
    assert provider is not None
