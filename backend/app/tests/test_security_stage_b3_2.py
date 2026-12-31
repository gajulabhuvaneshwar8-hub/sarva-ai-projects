"""Focused tests for SarvaAI P1.4.6 Stage B3-2 (B3-2A through B3-2E)."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
from httpx import ASGITransport, AsyncClient, MockTransport, Request as HttpxRequest, Response as HttpxResponse
import jwt
import pytest

from app.api.health import reset_readiness_cache
from app.api.weather import get_weather_provider
from app.config import Settings, get_settings
from app.database import check_database_connection
from app.main import create_app
from app.security import rate_limit
from app.services.weather.providers import (
    CurrentWeather,
    WeatherCityNotFoundError,
    WeatherRequestError,
    WeatherTimeoutError,
)

TEST_SECRET = "b32-test-hs256-secret-value-at-least-32-bytes!!"
PROJECT_URL = "https://example-project.supabase.co"


def _prod_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "production",
        "cors_origins": "https://app.sarvaai.example",
        "supabase_url": PROJECT_URL,
        "supabase_jwt_secret": TEST_SECRET,
        "database_url": "postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        "database_sync_url": "postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        "redis_rest_url": "https://mock-redis.example.test",
        "redis_rest_token": "mock-b32-token",
        "rate_limit_fail_closed_in_production": True,
        "gemini_api_key": "",
        "openai_api_key": "",
        "anthropic_api_key": "",
        "search_api_key": "",
        "sandbox_service_url": "",
        "sandbox_auth_token": "",
        "weather_provider": "openweathermap",
        "weather_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _dev_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "development",
        "cors_origins": "http://localhost:5173",
        "supabase_url": PROJECT_URL,
        "supabase_jwt_secret": TEST_SECRET,
        "gemini_api_key": "",
        "openai_api_key": "",
        "anthropic_api_key": "",
        "search_api_key": "",
        "sandbox_service_url": "",
        "sandbox_auth_token": "",
        "weather_provider": "openweathermap",
        "weather_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _hs256(sub: str | None = None) -> str:
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": "authenticated",
            "iss": f"{PROJECT_URL}/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        TEST_SECRET,
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def _cleanup():
    reset_readiness_cache()
    rate_limit.reset_rate_limit_state()
    rate_limit._global_limiter.reset()
    rate_limit._auth_limiter.reset()
    rate_limit._expensive_limiter.reset()
    rate_limit._agriculture_limiter.reset()
    yield
    reset_readiness_cache()
    rate_limit.reset_rate_limit_state()
    rate_limit._global_limiter.reset()
    rate_limit._auth_limiter.reset()
    rate_limit._expensive_limiter.reset()
    rate_limit._agriculture_limiter.reset()


# ---------------------------------------------------------------------------
# B3-2A & B3-2B — Bounded DB readiness, cache, liveness & Redis/Sandbox flags
# ---------------------------------------------------------------------------


async def test_b32a_db_probe_timeout_is_bounded() -> None:
    class _HangingConn:
        async def __aenter__(self):
            await asyncio.sleep(5.0)

        async def __aexit__(self, *args):
            return False

    fake_engine = MagicMock()
    fake_engine.connect.return_value = _HangingConn()

    with patch("app.database.get_engine", return_value=fake_engine):
        ok, status_text = await check_database_connection(timeout_seconds=0.1)
    assert ok is False
    assert status_text == "timeout"


async def test_b32a_readiness_cache_liveness_independence_and_503() -> None:
    dev = _dev_settings()
    with patch("app.main.get_settings", return_value=dev):
        test_app = create_app()
    probe = AsyncMock(return_value=(False, "unavailable"))
    with patch("app.api.health.get_settings", return_value=dev), patch(
        "app.api.health.check_database_connection", new=probe
    ):
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
            # Liveness remains 200 regardless of DB outage and never touches DB
            live = await client.get("/api/v1/health")
            assert live.status_code == 200
            assert probe.await_count == 0

            # First readiness call probes DB & returns 503; second within TTL uses cache
            r1 = await client.get("/api/v1/health/ready")
            r2 = await client.get("/api/v1/health/ready")
            assert r1.status_code == 503
            assert r2.status_code == 503
            assert r1.json()["status"] == "degraded"
            assert probe.await_count == 1

            # Cache expiry triggers fresh probe and transitions back to 200
            reset_readiness_cache()
            probe.return_value = (True, "connected")
            r3 = await client.get("/api/v1/health/ready")
            assert r3.status_code == 200
            assert r3.json()["status"] == "ready"
            assert probe.await_count == 2


async def test_b32b_redis_and_sandbox_readiness_accuracy() -> None:
    # Sandbox URL without token MUST NOT report sandbox_configured=True
    sbx_no_token = _prod_settings(
        sandbox_service_url="http://sandbox.internal:8080",
        sandbox_auth_token="",
    )
    st = sbx_no_token.provider_status()
    assert st["sandbox_service_url"] is True
    assert st["sandbox_auth_token"] is False
    assert st["sandbox_configured"] is False
    assert "SANDBOX_AUTH_TOKEN" in sbx_no_token.missing_credentials()

    sbx_full = _prod_settings(
        sandbox_service_url="http://sandbox.internal:8080",
        sandbox_auth_token="synth-token",
    )
    assert sbx_full.provider_status()["sandbox_configured"] is True
    assert sbx_full.provider_status()["redis_rate_limit"] is True

    # Missing Redis in production -> /health/ready returns 503 and hides missing_credentials!
    prod_no_redis = _prod_settings(redis_rest_url="", redis_rest_token="")
    assert prod_no_redis.provider_status()["redis_rate_limit"] is False
    assert "REDIS_REST_URL / REDIS_REST_TOKEN" in prod_no_redis.missing_credentials()

    with patch("app.main.get_settings", return_value=prod_no_redis):
        prod_app = create_app()
    with patch("app.api.health.get_settings", return_value=prod_no_redis), patch(
        "app.api.health.check_database_connection", new=AsyncMock(return_value=(True, "connected"))
    ):
        async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.test") as client:
            resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["configured_providers"]["redis_rate_limit"] is False
    assert body["missing_credentials"] == []


# ---------------------------------------------------------------------------
# B3-2D — Production /status redaction vs dev diagnostics preserved
# ---------------------------------------------------------------------------


async def test_b32d_status_endpoints_redact_in_prod_and_preserve_in_dev() -> None:
    endpoints = [
        "/api/v1/agriculture/status",
        "/api/v1/code/status",
        "/api/v1/documents/status",
        "/api/v1/exam-prep/status",
        "/api/v1/study/status",
        "/api/v1/chat/status",
        "/api/v1/research/status",
        "/api/v1/weather/status",
    ]

    # Development keeps diagnostics
    dev = _dev_settings()
    with patch("app.main.get_settings", return_value=dev):
        dev_app = create_app()
    dev_app.dependency_overrides[get_settings] = lambda: dev
    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://test") as client:
        for path in endpoints:
            r = await client.get(path)
            assert r.status_code == 200, path
            data = r.json()
            assert data["missing_env_vars"], f"Expected dev diagnostics on {path}"
            if path == "/api/v1/documents/status":
                assert isinstance(data["chunk_size"], int)
                assert isinstance(data["min_similarity"], float)

    # Production suppresses env var names, search_diagnostic, and internal RAG parameters
    prod = _prod_settings()
    with patch("app.main.get_settings", return_value=prod):
        prod_app = create_app()
    prod_app.dependency_overrides[get_settings] = lambda: prod

    def _redis_ok(_: HttpxRequest) -> HttpxResponse:
        return HttpxResponse(200, json={"result": [1, 0]})

    async with AsyncClient(transport=MockTransport(_redis_ok)) as mock_redis:
        with patch("app.security.rate_limit.get_shared_async_client", return_value=mock_redis):
            async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.test") as client:
                for path in endpoints:
                    r = await client.get(path)
                    assert r.status_code == 200, path
                    data = r.json()
                    assert data["missing_env_vars"] == [], f"Leaked env vars on {path}: {data}"
                    if path == "/api/v1/agriculture/status":
                        assert data["search_diagnostic"] is None
                    if path == "/api/v1/documents/status":
                        assert data["chunk_size"] is None
                        assert data["chunk_overlap"] is None
                        assert data["top_k"] is None
                        assert data["min_similarity"] is None


# ---------------------------------------------------------------------------
# B3-2C & B3-2E — Weather auth, independent IP/user limits, sanitized errors
# ---------------------------------------------------------------------------


class _FakeWeatherProvider:
    provider_name = "open-meteo"

    def __init__(self, *, configured: bool = True, error: Exception | None = None) -> None:
        self._configured = configured
        self._error = error

    def is_configured(self) -> bool:
        return self._configured

    async def get_current(self, city: str, *, units: str = "metric") -> CurrentWeather:
        if self._error:
            raise self._error
        return CurrentWeather(
            city=city,
            country="IN",
            coordinates=None,
            temperature=28.0,
            feels_like=29.0,
            humidity=50,
            pressure=1010,
            wind_speed=3.0,
            weather_condition="Clear",
            description="Clear sky",
            observation_timestamp="2026-12-29T12:00:00Z",
            units=units,
            provider=self.provider_name,
        )

    async def get_forecast(self, city: str, *, units: str = "metric"):
        if self._error:
            raise self._error
        raise NotImplementedError


async def test_b32c_weather_auth_and_independent_ip_user_rate_limits() -> None:
    settings = _dev_settings(
        trust_proxy_headers=True,
        trusted_proxy_cidrs="127.0.0.1/32",
        rate_limit_per_minute=10,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-b32-token",
    )
    with patch("app.main.get_settings", return_value=settings):
        test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings
    test_app.dependency_overrides[get_weather_provider] = lambda: _FakeWeatherProvider()

    recorded_keys: list[str] = []

    def _redis_handler(req: HttpxRequest) -> HttpxResponse:
        payload = json.loads(req.content.decode("utf-8"))
        recorded_keys.append(payload[3])
        return HttpxResponse(200, json={"result": [1, 0]})

    uid = str(uuid4())
    headers = {"Authorization": f"Bearer {_hs256(uid)}", "X-Forwarded-For": "198.51.100.50"}

    async with AsyncClient(transport=MockTransport(_redis_handler)) as mock_redis:
        with patch("app.security.rate_limit.get_shared_async_client", return_value=mock_redis):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                # Unauthenticated /current & /forecast MUST return 401
                assert (await client.get("/api/v1/weather/current?city=Hyderabad")).status_code == 401
                assert (await client.get("/api/v1/weather/forecast?city=Hyderabad")).status_code == 401

                # Authenticated request succeeds and executes IP check THEN user check
                recorded_keys.clear()
                ok = await client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
                assert ok.status_code == 200
                assert recorded_keys == [
                    "sarvaai:rl:api:ip:198.51.100.50",
                    f"sarvaai:rl:api:user:{uid}",
                ]


async def test_b32e_weather_errors_are_sanitized() -> None:
    settings = _dev_settings(weather_provider="openweathermap", weather_api_key="")
    with patch("app.main.get_settings", return_value=settings):
        test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings
    headers = {"Authorization": f"Bearer {_hs256()}"}

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        r503 = await client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
        assert r503.status_code == 503
        msg503 = r503.json()["error"]["message"]
        assert msg503 == "Weather service is not configured."
        assert "backend/.env" not in msg503
        assert "WEATHER_API_KEY" not in msg503

        test_app.dependency_overrides[get_weather_provider] = lambda: _FakeWeatherProvider(
            error=WeatherRequestError("OpenWeatherMap HTTP 500 secret-detail")
        )
        r502 = await client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
        assert r502.status_code == 502
        msg502 = r502.json()["error"]["message"]
        assert "secret-detail" not in msg502
        assert "HTTP 500" not in msg502

        test_app.dependency_overrides[get_weather_provider] = lambda: _FakeWeatherProvider(
            error=WeatherTimeoutError("Open-Meteo socket detail")
        )
        r504 = await client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
        assert r504.status_code == 504
        assert "socket detail" not in r504.json()["error"]["message"]

        test_app.dependency_overrides[get_weather_provider] = lambda: _FakeWeatherProvider(
            error=WeatherCityNotFoundError("Location 'NoSuchPlace' not found.")
        )
        r404 = await client.get("/api/v1/weather/current?city=NoSuchPlace", headers=headers)
        assert r404.status_code == 404
        assert "not found" in r404.json()["error"]["message"].lower()
