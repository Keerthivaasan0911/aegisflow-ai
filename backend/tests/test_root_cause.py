"""Tests for the root-cause-analysis API (POST /api/v1/root-cause-analysis).

Uses the real trained ML model, the real RAG knowledge base, and the
default mock LLM provider (no network/OpenAI-compatible server required) via the
`client` fixture in conftest.py.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

HIGH_RISK_TELEMETRY = {
    "cpu_usage": 92,
    "memory_usage": 88,
    "kafka_lag": 7500,
    "retry_count": 8,
    "processing_time": 420,
}

NORMAL_TELEMETRY = {
    "cpu_usage": 20,
    "memory_usage": 25,
    "kafka_lag": 30,
    "retry_count": 0,
    "processing_time": 40,
}


def test_root_cause_analysis_valid_request(client: TestClient) -> None:
    response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)
    assert response.status_code == 200
    body = response.json()

    # Response schema.
    assert set(body.keys()) == {
        "prediction",
        "root_cause",
        "explanation",
        "evidence",
        "recommended_actions",
        "retrieved_sources",
        "prompt_version",
        "llm_provider",
    }
    assert set(body["prediction"].keys()) == {
        "failure_prediction",
        "failure_probability",
        "risk_level",
    }
    assert isinstance(body["evidence"], list) and len(body["evidence"]) > 0
    assert isinstance(body["recommended_actions"], list) and len(body["recommended_actions"]) > 0
    assert body["prompt_version"] == "root_cause_v1"
    assert body["llm_provider"] == "mock"  # default provider, not fabricated


def test_root_cause_analysis_reuses_prediction_service(client: TestClient) -> None:
    """The embedded prediction must match what /api/v1/predictions returns for the same input."""
    predict_response = client.post("/api/v1/predictions", json=HIGH_RISK_TELEMETRY)
    rca_response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)

    assert predict_response.status_code == 200
    assert rca_response.status_code == 200
    assert predict_response.json() == rca_response.json()["prediction"]


def test_root_cause_analysis_high_risk_mentions_relevant_signal(client: TestClient) -> None:
    response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)
    body = response.json()
    assert body["prediction"]["risk_level"] == "HIGH"
    assert len(body["retrieved_sources"]) > 0


def test_root_cause_analysis_normal_telemetry(client: TestClient) -> None:
    response = client.post("/api/v1/root-cause-analysis", json=NORMAL_TELEMETRY)
    assert response.status_code == 200
    body = response.json()
    assert body["prediction"]["risk_level"] == "LOW"


def test_root_cause_analysis_invalid_cpu_usage(client: TestClient) -> None:
    payload = {**HIGH_RISK_TELEMETRY, "cpu_usage": 150}
    response = client.post("/api/v1/root-cause-analysis", json=payload)
    assert response.status_code == 422


def test_root_cause_analysis_invalid_negative_kafka_lag(client: TestClient) -> None:
    payload = {**HIGH_RISK_TELEMETRY, "kafka_lag": -1}
    response = client.post("/api/v1/root-cause-analysis", json=payload)
    assert response.status_code == 422


def test_root_cause_analysis_missing_field(client: TestClient) -> None:
    payload = {k: v for k, v in HIGH_RISK_TELEMETRY.items() if k != "retry_count"}
    response = client.post("/api/v1/root-cause-analysis", json=payload)
    assert response.status_code == 422


def test_root_cause_analysis_returns_503_when_llm_unavailable(client: TestClient) -> None:
    from app.llm.base import LLMUnavailableError
    from app.llm.factory import get_llm_service
    from app.main import app

    class AlwaysUnavailableLLM:
        def generate_analysis(self, prompt, context):
            raise LLMUnavailableError("LLM server is not running.")

    app.dependency_overrides[get_llm_service] = lambda: AlwaysUnavailableLLM()
    try:
        response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)
        assert response.status_code == 503
    finally:
        app.dependency_overrides.pop(get_llm_service, None)


def test_root_cause_analysis_returns_503_when_ml_model_unavailable(client: TestClient) -> None:
    from app.main import app
    from app.ml.predictor import PipelineFailurePredictor, get_predictor

    unavailable_predictor = PipelineFailurePredictor(model_path="/nonexistent/model.joblib")
    app.dependency_overrides[get_predictor] = lambda: unavailable_predictor
    try:
        response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)
        assert response.status_code == 503
    finally:
        app.dependency_overrides.pop(get_predictor, None)


def test_root_cause_analysis_degrades_gracefully_when_rag_unavailable(client: TestClient) -> None:
    """A missing/empty RAG index must NOT fail the request — just yield no retrieved context."""
    from app.main import app
    from app.rag.retriever import get_retriever
    from rag.retrieval.retriever import Retriever

    empty_retriever = Retriever()  # never built — is_ready is False

    app.dependency_overrides[get_retriever] = lambda: empty_retriever
    try:
        response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_TELEMETRY)
        assert response.status_code == 200
        body = response.json()
        assert body["retrieved_sources"] == []
        # The mock LLM still produces a usable analysis without RAG context.
        assert len(body["evidence"]) > 0
    finally:
        app.dependency_overrides.pop(get_retriever, None)


def test_health_still_works_alongside_root_cause_analysis(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200


def test_predictions_still_work_alongside_root_cause_analysis(client: TestClient) -> None:
    response = client.post("/api/v1/predictions", json=HIGH_RISK_TELEMETRY)
    assert response.status_code == 200


def test_telemetry_still_works_alongside_root_cause_analysis(client: TestClient) -> None:
    response = client.post(
        "/api/v1/telemetry",
        json={
            "pipeline_id": "orders_pipeline",
            "timestamp": "2026-08-30T10:00:00Z",
            "cpu_utilization": 85.5,
            "memory_utilization": 78.2,
            "kafka_lag": 1200,
            "retry_count": 2,
            "processing_time_seconds": 320.5,
            "task_failures": 0,
            "pipeline_status": "warning",
        },
    )
    assert response.status_code == 201
