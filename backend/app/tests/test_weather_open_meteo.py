"""Unit and API tests for the Open-Meteo weather provider (no API key required)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import jwt
import pytest
from httpx import AsyncClient

from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.weather.providers import (
    OpenMeteoProvider,
    WeatherCityNotFoundError,
    WeatherRequestError,
    WeatherTimeoutError,
    build_weather_provider,
    get_weather_status,
    normalize_units,
    wmo_code_to_condition,
)


_TEST_JWT_SECRET = "open-meteo-test-secret-key-at-least-32-bytes!!"


def _default_open_meteo_settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "weather_api_key": "",
        "weather_units": "metric",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_jwt_secret": _TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _auth_headers() -> dict[str, str]:
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        _TEST_JWT_SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


_GEOCODING_OK = {
    "results": [
        {
            "name": "Hyderabad",
            "country": "India",
            "country_code": "IN",
            "admin1": "Telangana",
            "latitude": 17.38405,
            "longitude": 78.45636,
            "timezone": "Asia/Kolkata",
        }
    ]
}

_CURRENT_OK_METRIC = {
    "latitude": 17.375,
    "longitude": 78.5,
    "utc_offset_seconds": 19800,
    "timezone": "Asia/Kolkata",
    "current": {
        "time": "2026-12-26T14:30",
        "temperature_2m": 28.4,
        "relative_humidity_2m": 48,
        "apparent_temperature": 29.1,
        "surface_pressure": 954.6,
        "weather_code": 2,
        "wind_speed_10m": 3.2,
    },
}

_FORECAST_OK_IMPERIAL = {
    "latitude": 17.375,
    "longitude": 78.5,
    "utc_offset_seconds": 19800,
    "timezone": "Asia/Kolkata",
    "hourly": {
        "time": ["2026-12-26T14:00", "2026-12-26T15:00"],
        "temperature_2m": [83.1, 81.5],
        "relative_humidity_2m": [48, 52],
        "apparent_temperature": [84.4, 82.0],
        "precipitation_probability": [10, 20],
        "weather_code": [2, 61],
        "wind_speed_10m": [7.2, 8.5],
    },
    "daily": {
        "time": [
            "2026-12-26",
            "2026-12-27",
            "2026-12-28",
            "2026-12-29",
            "2026-12-30",
            "2026-12-31",
            "2027-01-01",
        ],
        "weather_code": [0, 1, 2, 3, 61, 80, 95],
        "temperature_2m_max": [84.0, 85.0, 83.0, 80.0, 78.0, 79.0, 81.0],
        "temperature_2m_min": [62.0, 63.0, 61.0, 60.0, 59.0, 60.0, 62.0],
        "precipitation_probability_max": [5, 10, 20, 40, 70, 55, 80],
        "wind_speed_10m_max": [9.0, 10.5, 8.0, 11.2, 12.0, 10.0, 14.5],
    },
}


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_open_meteo_is_default_and_requires_no_api_key() -> None:
    settings = Settings(environment="test", weather_api_key="")
    # Explicitly pass default provider in case local .env sets openweathermap.
    default_settings = Settings(_env_file=None, environment="test")
    assert default_settings.weather_provider == "open-meteo"
    assert "WEATHER_API_KEY" not in default_settings.missing_credentials()
    assert default_settings.provider_status()["weather"] is True

    provider = build_weather_provider(default_settings)
    assert isinstance(provider, OpenMeteoProvider)
    assert provider.is_configured() is True

    status = get_weather_status(default_settings)
    assert status["configured"] is True
    assert status["provider"] == "open-meteo"
    assert status["missing_env_vars"] == []
    assert "7day_daily_forecast" in status["supported_features"]
    assert "hourly_forecast" in status["supported_features"]

    # Ensure openweathermap still reports missing key only when explicitly selected.
    owm_settings = Settings(
        _env_file=None,
        environment="test",
        weather_provider="openweathermap",
        weather_api_key="",
    )
    assert "WEATHER_API_KEY" in owm_settings.missing_credentials()
    assert owm_settings.provider_status()["weather"] is False
    # Avoid unused warning for settings created above.
    assert settings.environment == "test"


def test_wmo_codes_and_unit_normalization() -> None:
    assert wmo_code_to_condition(0) == ("Clear", "Clear sky")
    assert wmo_code_to_condition(2) == ("Clouds", "Partly cloudy")
    assert wmo_code_to_condition(45) == ("Fog", "Fog")
    assert wmo_code_to_condition(53) == ("Drizzle", "Moderate drizzle")
    assert wmo_code_to_condition(61) == ("Rain", "Slight rain")
    assert wmo_code_to_condition(73) == ("Snow", "Moderate snow fall")
    assert wmo_code_to_condition(80) == ("Showers", "Slight rain showers")
    assert wmo_code_to_condition(95) == ("Thunderstorm", "Thunderstorm")
    assert wmo_code_to_condition(None) == ("Unknown", "Unavailable")
    assert wmo_code_to_condition(999) == ("Unknown", "WMO code 999")

    assert normalize_units("imperial") == "imperial"
    assert normalize_units("IMPERIAL") == "imperial"
    assert normalize_units("metric") == "metric"
    assert normalize_units("kelvin") == "metric"


async def test_open_meteo_geocoding_and_current_weather_metric() -> None:
    provider = OpenMeteoProvider(max_retries=0)
    captured_calls: list[tuple[str, dict]] = []

    async def fake_get(self, url, params=None, **kwargs):
        captured_calls.append((url, dict(params or {})))
        if "geocoding-api.open-meteo.com" in url:
            return httpx.Response(200, json=_GEOCODING_OK)
        return httpx.Response(200, json=_CURRENT_OK_METRIC)

    with patch("httpx.AsyncClient.get", new=fake_get):
        current = await provider.get_current("Hyderabad", units="metric")

    assert current.city == "Hyderabad"
    assert current.country == "India"
    assert current.coordinates is not None
    assert current.coordinates.lat == pytest.approx(17.38405)
    assert current.coordinates.lon == pytest.approx(78.45636)
    assert current.temperature == pytest.approx(28.4)
    assert current.feels_like == pytest.approx(29.1)
    assert current.humidity == 48
    assert current.pressure == 955
    assert current.wind_speed == pytest.approx(3.2)
    assert current.weather_condition == "Clouds"
    assert current.description == "Partly cloudy"
    assert current.units == "metric"
    assert current.provider == "open-meteo"

    assert len(captured_calls) == 2
    assert captured_calls[1][1]["temperature_unit"] == "celsius"
    assert captured_calls[1][1]["wind_speed_unit"] == "ms"
    assert "appid" not in captured_calls[1][1]


async def test_open_meteo_forecast_hourly_and_7day_imperial() -> None:
    provider = OpenMeteoProvider(max_retries=0)
    captured_params: list[dict] = []

    async def fake_get(self, url, params=None, **kwargs):
        captured_params.append(dict(params or {}))
        if "geocoding-api.open-meteo.com" in url:
            return httpx.Response(200, json=_GEOCODING_OK)
        return httpx.Response(200, json=_FORECAST_OK_IMPERIAL)

    with patch("httpx.AsyncClient.get", new=fake_get):
        fc = await provider.get_forecast("Hyderabad", units="imperial")

    assert fc.provider == "open-meteo"
    assert fc.units == "imperial"
    assert fc.forecast_interval == "hourly"
    assert fc.forecast_horizon == "7-day"
    assert fc.timezone == "Asia/Kolkata"
    assert fc.timezone_offset_seconds == 19800
    assert len(fc.items) == 2
    assert fc.items[0].temperature == pytest.approx(83.1)
    assert fc.items[1].condition == "Rain"
    assert fc.items[1].precipitation_probability == 20
    assert len(fc.daily_items) == 7
    assert fc.daily_items[0].temperature_max == pytest.approx(84.0)
    assert fc.daily_items[0].temperature_min == pytest.approx(62.0)
    assert fc.daily_items[6].condition == "Thunderstorm"
    assert fc.daily_items[6].precipitation_probability_max == 80

    assert captured_params[1]["temperature_unit"] == "fahrenheit"
    assert captured_params[1]["wind_speed_unit"] == "mph"
    assert captured_params[1]["forecast_days"] == 7


async def test_open_meteo_error_handling() -> None:
    provider = OpenMeteoProvider(max_retries=0)

    # Empty geocoding results -> 404 city not found
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(200, json={"generationtime_ms": 0.2})),
    ):
        with pytest.raises(WeatherCityNotFoundError):
            await provider.get_current("NoSuchPlaceXYZ")

    # Missing coordinates in geocoding result -> 502 request error
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(200, json={"results": [{"name": "Bad"}]})),
    ):
        with pytest.raises(WeatherRequestError):
            await provider.geocode_city("BadPlace")

    # Timeout -> WeatherTimeoutError
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(side_effect=httpx.TimeoutException("timed out")),
    ):
        with pytest.raises(WeatherTimeoutError):
            await provider.get_current("Hyderabad")

    # Network error -> WeatherRequestError
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(side_effect=httpx.ConnectError("network down")),
    ):
        with pytest.raises(WeatherRequestError):
            await provider.get_current("Hyderabad")

    # Upstream 500 -> WeatherRequestError
    with patch(
        "httpx.AsyncClient.get",
        new=AsyncMock(return_value=httpx.Response(500, json={"error": True})),
    ):
        with pytest.raises(WeatherRequestError):
            await provider.get_current("Hyderabad")

    # Missing forecast arrays -> WeatherRequestError (no fabricated data)
    async def fake_empty_forecast(self, url, params=None, **kwargs):
        if "geocoding-api.open-meteo.com" in url:
            return httpx.Response(200, json=_GEOCODING_OK)
        return httpx.Response(200, json={"hourly": {"time": []}, "daily": {"time": []}})

    with patch("httpx.AsyncClient.get", new=fake_empty_forecast):
        with pytest.raises(WeatherRequestError):
            await provider.get_forecast("Hyderabad")


async def test_weather_endpoints_with_open_meteo_default(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _default_open_meteo_settings(
        weather_provider="open-meteo",
        weather_api_key="",
    )

    status_resp = await async_client.get("/api/v1/weather/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["configured"] is True
    assert status_data["provider"] == "open-meteo"
    assert status_data["missing_env_vars"] == []

    real_get = httpx.AsyncClient.get

    async def fake_get(self, url, params=None, **kwargs):
        url_str = str(url)
        if "geocoding-api.open-meteo.com" in url_str:
            return httpx.Response(200, json=_GEOCODING_OK)
        if "api.open-meteo.com" in url_str:
            if params and "current" in params:
                return httpx.Response(200, json=_CURRENT_OK_METRIC)
            return httpx.Response(200, json=_FORECAST_OK_IMPERIAL)
        return await real_get(self, url, params=params, **kwargs)

    with patch("httpx.AsyncClient.get", new=fake_get):
        headers = _auth_headers()
        cur_resp = await async_client.get(
            "/api/v1/weather/current?city=Hyderabad&units=metric",
            headers=headers,
        )
        fc_resp = await async_client.get(
            "/api/v1/weather/forecast?city=Hyderabad&units=imperial",
            headers=headers,
        )

    assert cur_resp.status_code == 200
    cur_data = cur_resp.json()
    assert cur_data["provider"] == "open-meteo"
    assert cur_data["city"] == "Hyderabad"
    assert cur_data["temperature"] == pytest.approx(28.4)

    assert fc_resp.status_code == 200
    fc_data = fc_resp.json()
    assert fc_data["provider"] == "open-meteo"
    assert fc_data["forecast_interval"] == "hourly"
    assert fc_data["forecast_horizon"] == "7-day"
    assert fc_data["timezone"] == "Asia/Kolkata"
    assert len(fc_data["items"]) == 2
    assert len(fc_data["daily_items"]) == 7
