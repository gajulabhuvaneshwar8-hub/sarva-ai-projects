"""Stage C (Phase 11) automated tests for Live Weather and Agriculture Assistant."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import jwt
import pytest
from httpx import AsyncClient

from app.api.weather import get_weather_provider
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.ai.providers import LLMProvider, LLMResult
from app.services.research.providers import SearchProvider, SearchResultItem
from app.services.weather.providers import (
    CurrentWeather,
    OpenWeatherMapProvider,
    WeatherCityNotFoundError,
    WeatherProvider,
    WeatherRequestError,
    WeatherTimeoutError,
)

TEST_JWT_SECRET = "stage-c-test-secret-key-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "weather_provider": "openweathermap",
        "weather_api_key": "",
        "weather_units": "metric",
        "search_provider": "tavily",
        "search_api_key": "",
        "gemini_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token() -> str:
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubWeatherProvider(WeatherProvider):
    provider_name = "openweathermap"
    supported_features = ["current_weather", "5day_3hour_forecast"]

    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    def is_configured(self) -> bool:
        return True

    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        if self._error:
            raise self._error
        return CurrentWeather(
            city=city,
            country="IN",
            coordinates=None,
            temperature=30.5,
            feels_like=32.0,
            humidity=65,
            pressure=1010,
            wind_speed=3.4,
            weather_condition="Clouds",
            description="Scattered clouds",
            observation_timestamp="2026-12-26T00:00:00+00:00",
            units=units,
            provider="openweathermap",
        )

    async def get_forecast(self, city: str, units: str = "metric"):
        if self._error:
            raise self._error
        raise NotImplementedError


class _StubSearch(SearchProvider):
    provider_name = "tavily"

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, max_results: int = 5):
        return [
            SearchResultItem(
                title="ICAR Paddy Flowering Advisory",
                url="https://icar.org.in/advisory",
                snippet="Paddy flowering stage requires monitoring humidity and panicle moisture conditions closely.",
                source="icar.org.in",
            )
        ]


class _StubLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        return LLMResult(
            text=(
                "SECTION 1: SIMPLE ENGLISH\n"
                "Monitor humidity closely [1] https://icar.org.in/advisory "
                "and ignore https://fake.example/nope.\n\n"
                "SECTION 2: SIMPLE TELUGU\n"
                "తేమను గమనించండి [1]."
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=15,
            completion_tokens=25,
            total_tokens=40,
            latency_ms=42,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


async def test_weather_status_and_missing_key_returns_503(async_client: AsyncClient) -> None:
    # Optional OpenWeatherMap provider still fails closed when WEATHER_API_KEY is missing.
    app.dependency_overrides[get_settings] = lambda: _settings(
        weather_provider="openweathermap",
        weather_api_key="",
    )
    status_resp = await async_client.get("/api/v1/weather/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["configured"] is False

    headers = {"Authorization": f"Bearer {_token()}"}
    cur = await async_client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
    assert cur.status_code == 503
    fc = await async_client.get("/api/v1/weather/forecast?city=Hyderabad", headers=headers)
    assert fc.status_code == 503


async def test_weather_parses_current_and_forecast_and_handles_errors() -> None:
    provider = OpenWeatherMapProvider(api_key="owm-secret-test-key", max_retries=0)
    current_payload = {
        "name": "Hyderabad",
        "sys": {"country": "IN"},
        "coord": {"lat": 17.38, "lon": 78.48},
        "main": {"temp": 29.2, "feels_like": 30.1, "humidity": 55, "pressure": 1012},
        "wind": {"speed": 4.2},
        "weather": [{"main": "Clear", "description": "clear sky"}],
        "dt": 1735171200,
    }
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(200, json=current_payload)),
    ):
        cur = await provider.get_current("Hyderabad", units="metric")
    assert cur.city == "Hyderabad"
    assert cur.country == "IN"
    assert cur.temperature == 29.2
    assert cur.units == "metric"

    forecast_payload = {
        "city": {"name": "Hyderabad", "country": "IN", "coord": {"lat": 17.38, "lon": 78.48}, "timezone": 19800},
        "list": [
            {
                "dt": 1735182000,
                "main": {"temp": 27.5, "feels_like": 28.0, "humidity": 60},
                "wind": {"speed": 3.0},
                "weather": [{"main": "Clouds", "description": "few clouds"}],
            }
        ],
    }
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(200, json=forecast_payload)),
    ):
        fc = await provider.get_forecast("Hyderabad", units="metric")
    assert fc.forecast_interval == "3-hour"
    assert fc.forecast_horizon == "5-day"
    assert len(fc.items) == 1
    assert fc.timezone_offset_seconds == 19800

    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(404, json={"message": "city not found"})),
    ):
        with pytest.raises(WeatherCityNotFoundError):
            await provider.get_current("NoSuchCityZZZ")

    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(side_effect=httpx.TimeoutException("timeout")),
    ):
        with pytest.raises(WeatherTimeoutError):
            await provider.get_current("Hyderabad")

    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(401, json={"message": "Invalid API key"})),
    ):
        with pytest.raises(WeatherRequestError) as exc_info:
            await provider.get_current("Hyderabad")
    assert "owm-secret-test-key" not in str(exc_info.value)


async def test_weather_endpoint_maps_unknown_city_and_timeout(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(weather_api_key="configured")
    app.dependency_overrides[get_weather_provider] = lambda: _StubWeatherProvider(
        error=WeatherCityNotFoundError("Location not found.")
    )
    headers = {"Authorization": f"Bearer {_token()}"}
    r404 = await async_client.get("/api/v1/weather/current?city=UnknownPlace", headers=headers)
    assert r404.status_code == 404

    app.dependency_overrides[get_weather_provider] = lambda: _StubWeatherProvider(
        error=WeatherTimeoutError("Timed out.")
    )
    r504 = await async_client.get("/api/v1/weather/current?city=Hyderabad", headers=headers)
    assert r504.status_code == 504


async def test_agriculture_requires_auth_and_reports_missing_integrations(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    unauth = await async_client.post(
        "/api/v1/agriculture/ask",
        json={"question": "How to manage paddy irrigation?"},
    )
    assert unauth.status_code == 401

    resp = await async_client.post(
        "/api/v1/agriculture/ask",
        headers={"Authorization": f"Bearer {_token()}"},
        json={
            "question": "What pesticide dosage ml per liter for cotton?",
            "location": "Guntur",
            "language": "both",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ai_available"] is False
    assert data["weather_context"] is None
    assert data["high_risk_detected"] is True
    assert data["high_risk_warning"] is not None
    assert "dosage" in data["high_risk_warning"].lower()
    assert len(data["unavailable_integrations"]) >= 2
    assert "advisory only" in data["disclaimer"].lower()


async def test_agriculture_grounds_research_weather_and_strips_fake_urls(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(
        gemini_api_key="configured",
        search_api_key="configured",
        weather_api_key="configured",
    )
    with (
        patch("app.api.agriculture.build_llm_provider", return_value=_StubLLM()),
        patch("app.api.agriculture.build_search_provider", return_value=_StubSearch()),
        patch("app.api.agriculture.build_weather_provider", return_value=_StubWeatherProvider()),
    ):
        resp = await async_client.post(
            "/api/v1/agriculture/ask",
            headers={"Authorization": f"Bearer {_token()}"},
            json={
                "question": "How does humidity affect paddy flowering?",
                "crop": "Paddy",
                "location": "Guntur",
                "soil_type": "alluvial",
                "growth_stage": "flowering",
                "language": "both",
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ai_available"] is True
    assert data["weather_context"]["city"] == "Guntur"
    assert data["sources"][0]["url"] == "https://icar.org.in/advisory"
    assert "https://icar.org.in/advisory" in data["sections"]["english"]
    assert "https://fake.example/nope" not in data["sections"]["english"]
    assert "తేమ" in data["sections"]["telugu"]
