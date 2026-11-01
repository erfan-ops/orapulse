"""Health endpoint tests make no Oracle connection and never invent readiness."""

from fastapi.testclient import TestClient

from orapulse.core.config import Settings
from orapulse.main import create_app


def _settings() -> Settings:
    return Settings.model_validate({})


def test_liveness_reports_api_process_state() -> None:
    client = TestClient(create_app(_settings()))

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": None}
    assert response.headers["x-request-id"]


def test_readiness_reports_central_database_not_configured() -> None:
    client = TestClient(create_app(_settings()))

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"central_database": "not_configured"},
    }


def test_untrusted_request_id_is_replaced_with_uuid() -> None:
    client = TestClient(create_app(_settings()))

    response = client.get("/health/live", headers={"X-Request-ID": "not-a-uuid\r\nX-Forged: yes"})

    assert response.status_code == 200
    assert response.headers["x-request-id"] != "not-a-uuid"
    assert "x-forged" not in response.headers
