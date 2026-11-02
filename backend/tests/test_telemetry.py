"""Tests for the telemetry API (POST/GET /api/v1/telemetry)."""

from fastapi.testclient import TestClient

VALID_PAYLOAD = {
    "pipeline_id": "orders_pipeline",
    "timestamp": "2026-08-30T10:00:00Z",
    "cpu_utilization": 85.5,
    "memory_utilization": 78.2,
    "kafka_lag": 1200,
    "retry_count": 2,
    "processing_time_seconds": 320.5,
    "task_failures": 0,
    "pipeline_status": "warning",
}


def test_create_telemetry_valid(client: TestClient) -> None:
    response = client.post("/api/v1/telemetry", json=VALID_PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["pipeline_id"] == "orders_pipeline"
    assert body["pipeline_status"] == "warning"
    assert "id" in body
    assert "created_at" in body


def test_create_telemetry_invalid_cpu_utilization(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "cpu_utilization": 150.0}
    response = client.post("/api/v1/telemetry", json=payload)
    assert response.status_code == 422


def test_create_telemetry_invalid_negative_kafka_lag(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "kafka_lag": -1}
    response = client.post("/api/v1/telemetry", json=payload)
    assert response.status_code == 422


def test_create_telemetry_invalid_pipeline_status(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "pipeline_status": "not_a_real_status"}
    response = client.post("/api/v1/telemetry", json=payload)
    assert response.status_code == 422


def test_create_telemetry_empty_pipeline_id(client: TestClient) -> None:
    payload = {**VALID_PAYLOAD, "pipeline_id": "   "}
    response = client.post("/api/v1/telemetry", json=payload)
    assert response.status_code == 422


def test_get_telemetry_by_pipeline_id(client: TestClient) -> None:
    client.post("/api/v1/telemetry", json=VALID_PAYLOAD)
    second_payload = {**VALID_PAYLOAD, "timestamp": "2026-08-30T11:00:00Z", "cpu_utilization": 40.0}
    client.post("/api/v1/telemetry", json=second_payload)

    response = client.get("/api/v1/telemetry/orders_pipeline")
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    # Newest first.
    assert body[0]["timestamp"].startswith("2026-08-30T11:00:00")


def test_get_telemetry_unknown_pipeline_returns_empty_list(client: TestClient) -> None:
    response = client.get("/api/v1/telemetry/does_not_exist")
    assert response.status_code == 200
    assert response.json() == []


def test_get_telemetry_invalid_limit_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/telemetry/orders_pipeline", params={"limit": 0})
    assert response.status_code == 422


def test_get_telemetry_invalid_offset_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/telemetry/orders_pipeline", params={"offset": -1})
    assert response.status_code == 422


def test_get_recent_telemetry(client: TestClient) -> None:
    for i in range(3):
        payload = {**VALID_PAYLOAD, "timestamp": f"2026-08-30T1{i}:00:00Z"}
        client.post("/api/v1/telemetry", json=payload)

    response = client.get("/api/v1/telemetry/orders_pipeline/recent", params={"limit": 2})
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    # Newest first.
    assert body[0]["timestamp"].startswith("2026-08-30T12:00:00")


def test_health_still_works_alongside_telemetry(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "aegisflow-backend",
        "database": "ok",
    } 