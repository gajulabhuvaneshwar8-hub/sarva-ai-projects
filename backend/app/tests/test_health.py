"""Phase 1 tests for health, readiness, security headers, and secret safety."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.api.health import reset_readiness_cache
from app.config import Settings
from app.utils.logging import SecretRedactionFilter
import logging


@pytest.fixture(autouse=True)
def _clear_readiness_cache():
    reset_readiness_cache()
    yield
    reset_readiness_cache()


async def test_health_endpoint(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app_name"] == "SarvaAI"
    assert "version" in data
    assert "timestamp" in data

    # Security headers must be present
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "x-request-id" in response.headers


async def test_readiness_endpoint_degraded_without_db(async_client: AsyncClient) -> None:
    with patch(
        "app.api.health.check_database_connection",
        new=AsyncMock(return_value=(False, "unavailable")),
    ):
        response = await async_client.get("/api/v1/health/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "unavailable"
    assert isinstance(data["configured_providers"], dict)
    assert isinstance(data["missing_credentials"], list)
    # Never expose actual secret values in readiness output
    for value in data["configured_providers"].values():
        assert isinstance(value, bool)


async def test_readiness_endpoint_ready_with_db(async_client: AsyncClient) -> None:
    with patch(
        "app.api.health.check_database_connection",
        new=AsyncMock(return_value=(True, "connected")),
    ):
        response = await async_client.get("/api/v1/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"


async def test_not_found_uses_structured_error_payload(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == "http_error"
    assert data["error"]["request_id"] == response.headers["x-request-id"]


def test_settings_missing_credentials_and_log_level_validation() -> None:
    settings = Settings(
        gemini_api_key="test-key-value",
        log_level="info",
    )
    assert settings.log_level == "INFO"
    status = settings.provider_status()
    assert status["gemini_api_key"] is True
    assert status["openai_api_key"] is False
    assert "GEMINI_API_KEY" not in settings.missing_credentials()
    assert "OPENAI_API_KEY" in settings.missing_credentials()

    with pytest.raises(ValueError, match="LOG_LEVEL"):
        Settings(log_level="INVALID_LEVEL")


def test_secret_redaction_filter() -> None:
    flt = SecretRedactionFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed calling provider with api_key=super_secret_12345",
        args=(),
        exc_info=None,
    )
    assert flt.filter(record) is True
    assert "super_secret_12345" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()
