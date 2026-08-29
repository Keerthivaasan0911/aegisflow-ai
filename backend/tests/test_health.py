"""Tests for the GET /health endpoint."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check_returns_200() -> None:
    response = client.get("/health")
    assert response.status_code == 200


def test_health_check_response_body() -> None:
    response = client.get("/health")
    body = response.json()
    assert body == {"status": "healthy", "service": "aegisflow-backend"}
