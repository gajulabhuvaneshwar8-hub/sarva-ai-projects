"""Modular live weather provider abstraction (Open-Meteo default, OpenWeatherMap optional)."""

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import re
import threading
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

_CITY_RE = re.compile(r"^[\w\s.,'-]{2,100}$", re.UNICODE)
_RETRYABLE_STATUS = {500, 502, 503, 504}
_WEATHER_POOL_LIMITS = httpx.Limits(
    max_connections=20,
    max_keepalive_connections=10,
    keepalive_expiry=30.0,
)
_weather_client_lock = threading.Lock()
_weather_async_client_loop: asyncio.AbstractEventLoop | None = None
_weather_async_client: httpx.AsyncClient | None = None


def get_shared_weather_async_client(*, timeout_seconds: float = 15.0) -> httpx.AsyncClient:
    """Return a lazily created pooled AsyncClient bound to the current running event loop."""
    global _weather_async_client_loop, _weather_async_client
    loop = asyncio.get_running_loop()
    with _weather_client_lock:
        if (
            _weather_async_client is not None
            and _weather_async_client_loop is loop
            and not _weather_async_client.is_closed
        ):
            return _weather_async_client
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=_WEATHER_POOL_LIMITS,
            follow_redirects=False,
            trust_env=True,
        )
        _weather_async_client_loop = loop
        _weather_async_client = client
        return client


async def async_close_weather_client() -> None:
    """Safely and idempotently close the pooled weather AsyncClient owned by the current loop."""
    global _weather_async_client_loop, _weather_async_client
    running_loop = asyncio.get_running_loop()
    with _weather_client_lock:
        client = _weather_async_client
        owner_loop = _weather_async_client_loop
        _weather_async_client = None
        _weather_async_client_loop = None
    if (
        client is not None
        and owner_loop is running_loop
        and not owner_loop.is_closed()
        and not client.is_closed
    ):
        await client.aclose()


def reset_weather_client_state() -> None:
    """Drop any cached weather AsyncClient reference (used in tests)."""
    global _weather_async_client_loop, _weather_async_client
    with _weather_client_lock:
        _weather_async_client_loop = None
        _weather_async_client = None

# Standard WMO weather interpretation codes returned by Open-Meteo.
_WMO_WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear", "Clear sky"),
    1: ("Clear", "Mainly clear"),
    2: ("Clouds", "Partly cloudy"),
    3: ("Clouds", "Overcast"),
    45: ("Fog", "Fog"),
    48: ("Fog", "Depositing rime fog"),
    51: ("Drizzle", "Light drizzle"),
    53: ("Drizzle", "Moderate drizzle"),
    55: ("Drizzle", "Dense drizzle"),
    56: ("Drizzle", "Light freezing drizzle"),
    57: ("Drizzle", "Dense freezing drizzle"),
    61: ("Rain", "Slight rain"),
    63: ("Rain", "Moderate rain"),
    65: ("Rain", "Heavy rain"),
    66: ("Rain", "Light freezing rain"),
    67: ("Rain", "Heavy freezing rain"),
    71: ("Snow", "Slight snow fall"),
    73: ("Snow", "Moderate snow fall"),
    75: ("Snow", "Heavy snow fall"),
    77: ("Snow", "Snow grains"),
    80: ("Showers", "Slight rain showers"),
    81: ("Showers", "Moderate rain showers"),
    82: ("Showers", "Violent rain showers"),
    85: ("Snow", "Slight snow showers"),
    86: ("Snow", "Heavy snow showers"),
    95: ("Thunderstorm", "Thunderstorm"),
    96: ("Thunderstorm", "Thunderstorm with slight hail"),
    99: ("Thunderstorm", "Thunderstorm with heavy hail"),
}


class WeatherProviderError(Exception):
    """Base error for weather provider failures."""


class WeatherNotConfiguredError(WeatherProviderError):
    """Raised when required weather credentials are missing or provider is unsupported."""


class WeatherCityNotFoundError(WeatherProviderError):
    """Raised when the requested location cannot be found."""


class WeatherTimeoutError(WeatherProviderError):
    """Raised when the weather provider request times out."""


class WeatherRequestError(WeatherProviderError):
    """Raised when the weather provider returns an error or invalid payload."""


@dataclass(frozen=True)
class Coordinates:
    lat: float
    lon: float


@dataclass(frozen=True)
class GeocodedLocation:
    name: str
    country: str | None
    country_code: str | None
    admin1: str | None
    coordinates: Coordinates
    timezone: str | None


@dataclass(frozen=True)
class CurrentWeather:
    city: str
    country: str | None
    coordinates: Coordinates | None
    temperature: float
    feels_like: float | None
    humidity: int | None
    pressure: int | None
    wind_speed: float | None
    weather_condition: str
    description: str
    observation_timestamp: str
    units: str
    provider: str
    timezone: str | None = None
    timezone_offset_seconds: int | None = None


@dataclass(frozen=True)
class ForecastPoint:
    timestamp: str
    temperature: float
    feels_like: float | None
    humidity: int | None
    wind_speed: float | None
    condition: str
    description: str
    precipitation_probability: int | None = None


@dataclass(frozen=True)
class DailyForecastPoint:
    date: str
    temperature_max: float
    temperature_min: float
    precipitation_probability_max: int | None
    wind_speed_max: float | None
    condition: str
    description: str


@dataclass(frozen=True)
class WeatherForecast:
    city: str
    country: str | None
    coordinates: Coordinates | None
    timezone_offset_seconds: int | None
    units: str
    provider: str
    forecast_interval: str
    forecast_horizon: str
    items: list[ForecastPoint]
    daily_items: list[DailyForecastPoint] = field(default_factory=list)
    timezone: str | None = None


def validate_city_name(city: str) -> str:
    """Validate and normalize a city query string."""
    cleaned = " ".join((city or "").strip().split())
    if not _CITY_RE.match(cleaned):
        raise ValueError("Enter a valid city or district name (2–100 characters).")
    return cleaned


def normalize_units(units: str) -> str:
    """Normalize weather units to supported values ('metric' or 'imperial')."""
    return "imperial" if (units or "").strip().lower() == "imperial" else "metric"


def wmo_code_to_condition(code: int | float | None) -> tuple[str, str]:
    """Map an Open-Meteo WMO weather code to (condition, description)."""
    if code is None:
        return ("Unknown", "Unavailable")
    try:
        key = int(code)
    except (TypeError, ValueError):
        return ("Unknown", "Unavailable")
    return _WMO_WEATHER_CODES.get(key, ("Unknown", f"WMO code {key}"))


def _unix_to_iso(ts: int | float | None) -> str:
    """Convert Unix epoch seconds to timezone-aware UTC ISO-8601; never invent current time."""
    if ts is None:
        return ""
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def normalize_observation_timestamp(
    raw_time: str | None,
    *,
    tz_name: str | None = None,
    tz_offset_seconds: int | None = None,
) -> str:
    """Attach explicit source timezone/offset to a naive provider observation timestamp.

    - Never interprets a naive local timestamp as UTC.
    - Never fabricates the current time when the timestamp is missing.
    - Preserves already timezone-aware timestamps verbatim (normalized to ISO-8601).
    """
    if not raw_time or not str(raw_time).strip():
        return ""
    text = str(raw_time).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if dt.tzinfo is not None:
        return dt.isoformat()
    if tz_name and tz_name.strip():
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tz_name.strip()))
            return dt.isoformat()
        except ZoneInfoNotFoundError:
            pass
    if tz_offset_seconds is not None:
        dt = dt.replace(tzinfo=timezone(timedelta(seconds=int(tz_offset_seconds))))
        return dt.isoformat()
    # Ambiguous naive timestamp: return untouched so downstream marks freshness as uncertain.
    return text


def _safe_list_value(values: Any, index: int) -> Any:
    if not isinstance(values, list) or index >= len(values):
        return None
    return values[index]


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


async def _get_json_with_retry(
    *,
    url: str,
    params: dict[str, Any],
    timeout_seconds: float,
    max_retries: int,
    provider_label: str,
) -> dict[str, Any]:
    """Perform a GET request with bounded retries and safe error messages."""
    last_exc: Exception | None = None
    client = get_shared_weather_async_client(timeout_seconds=timeout_seconds)
    req_timeout = httpx.Timeout(timeout_seconds)
    for attempt in range(max_retries + 1):
        try:
            response = await client.get(url, params=params, timeout=req_timeout)
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.4 * (attempt + 1))
                continue
            raise WeatherTimeoutError(f"{provider_label} request timed out.") from exc
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.4 * (attempt + 1))
                continue
            raise WeatherRequestError(f"Unable to reach the {provider_label} API.") from exc

        if response.status_code == 404:
            raise WeatherCityNotFoundError(f"Requested location was not found by {provider_label}.")
        if response.status_code in {401, 403}:
            logger.warning("%s returned HTTP %s", provider_label, response.status_code)
            raise WeatherRequestError("Weather service rejected the upstream request.")
        if response.status_code == 429:
            logger.warning("%s returned HTTP 429 rate limit", provider_label)
            raise WeatherRequestError(
                "Weather service is temporarily rate-limited. Please try again later."
            )
        if response.status_code in _RETRYABLE_STATUS and attempt < max_retries:
            await asyncio.sleep(0.4 * (attempt + 1))
            continue
        if response.status_code >= 400:
            logger.warning("%s returned HTTP %s", provider_label, response.status_code)
            raise WeatherRequestError("Weather service returned an upstream error.")

        try:
            data = response.json()
        except ValueError as exc:
            raise WeatherRequestError(f"{provider_label} returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise WeatherRequestError(f"{provider_label} returned an invalid payload.")
        return data

    raise WeatherRequestError(f"{provider_label} request failed after retries.") from last_exc


class WeatherProvider(ABC):
    provider_name: str
    supported_features: list[str]

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials are present."""

    @abstractmethod
    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        """Retrieve live current weather conditions."""

    @abstractmethod
    async def get_forecast(self, city: str, units: str = "metric") -> WeatherForecast:
        """Retrieve provider-supported forecast entries."""


class OpenMeteoProvider(WeatherProvider):
    """Open-Meteo Geocoding + Forecast API adapter (no API key required).

    Provides live current weather, hourly forecasts, and 7-day daily forecasts.
    """

    provider_name = "open-meteo"
    supported_features = [
        "current_weather",
        "hourly_forecast",
        "7day_daily_forecast",
        "geocoding",
        "metric",
        "imperial",
    ]
    _GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
    _FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
    _CURRENT_FIELDS = (
        "temperature_2m,relative_humidity_2m,apparent_temperature,"
        "surface_pressure,weather_code,wind_speed_10m"
    )
    _HOURLY_FIELDS = (
        "temperature_2m,relative_humidity_2m,apparent_temperature,"
        "precipitation_probability,weather_code,wind_speed_10m"
    )
    _DAILY_FIELDS = (
        "weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max,wind_speed_10m_max"
    )

    def __init__(self, timeout_seconds: float = 15.0, max_retries: int = 1) -> None:
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        # Open-Meteo's Geocoding and Forecast APIs require no API key.
        return True

    async def geocode_city(self, city: str) -> GeocodedLocation:
        """Resolve a city or district name to coordinates via Open-Meteo Geocoding."""
        clean_city = validate_city_name(city)
        data = await _get_json_with_retry(
            url=self._GEOCODING_URL,
            params={
                "name": clean_city,
                "count": 1,
                "language": "en",
                "format": "json",
            },
            timeout_seconds=self._timeout,
            max_retries=self._max_retries,
            provider_label="Open-Meteo Geocoding",
        )
        results = data.get("results")
        if not isinstance(results, list) or not results:
            raise WeatherCityNotFoundError(
                f"Location '{clean_city}' was not found by Open-Meteo Geocoding."
            )
        top = results[0]
        if not isinstance(top, dict):
            raise WeatherRequestError("Open-Meteo Geocoding returned an invalid location entry.")

        lat = _safe_float(top.get("latitude"))
        lon = _safe_float(top.get("longitude"))
        if lat is None or lon is None:
            raise WeatherRequestError(
                "Open-Meteo Geocoding response missing latitude/longitude."
            )

        return GeocodedLocation(
            name=str(top.get("name") or clean_city),
            country=(
                str(top["country"])
                if top.get("country") is not None
                else (str(top["country_code"]) if top.get("country_code") is not None else None)
            ),
            country_code=str(top["country_code"]) if top.get("country_code") is not None else None,
            admin1=str(top["admin1"]) if top.get("admin1") is not None else None,
            coordinates=Coordinates(lat=lat, lon=lon),
            timezone=str(top["timezone"]) if top.get("timezone") is not None else None,
        )

    def _unit_params(self, units: str) -> tuple[str, dict[str, str]]:
        safe_units = normalize_units(units)
        if safe_units == "imperial":
            return safe_units, {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph"}
        return safe_units, {"temperature_unit": "celsius", "wind_speed_unit": "ms"}

    async def _fetch_forecast_payload(
        self,
        location: GeocodedLocation,
        units: str,
        *,
        include_current: bool = True,
        include_forecast: bool = True,
    ) -> tuple[str, dict[str, Any]]:
        safe_units, unit_params = self._unit_params(units)
        params: dict[str, Any] = {
            "latitude": location.coordinates.lat,
            "longitude": location.coordinates.lon,
            "timezone": "auto",
            "forecast_days": 7,
            **unit_params,
        }
        if include_current:
            params["current"] = self._CURRENT_FIELDS
        if include_forecast:
            params["hourly"] = self._HOURLY_FIELDS
            params["daily"] = self._DAILY_FIELDS

        data = await _get_json_with_retry(
            url=self._FORECAST_URL,
            params=params,
            timeout_seconds=self._timeout,
            max_retries=self._max_retries,
            provider_label="Open-Meteo",
        )
        return safe_units, data

    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        location = await self.geocode_city(city)
        safe_units, data = await self._fetch_forecast_payload(
            location,
            units,
            include_current=True,
            include_forecast=False,
        )
        current = data.get("current")
        if not isinstance(current, dict):
            raise WeatherRequestError("Open-Meteo response missing current weather data.")
        temperature = _safe_float(current.get("temperature_2m"))
        if temperature is None:
            raise WeatherRequestError("Open-Meteo response missing temperature data.")

        condition, description = wmo_code_to_condition(current.get("weather_code"))
        tz_offset = _safe_int(data.get("utc_offset_seconds"))
        tz_name = str(data["timezone"]) if data.get("timezone") is not None else location.timezone
        raw_obs = current.get("time")
        obs_time = normalize_observation_timestamp(
            str(raw_obs) if raw_obs is not None else None,
            tz_name=tz_name,
            tz_offset_seconds=tz_offset,
        )

        return CurrentWeather(
            city=location.name,
            country=location.country,
            coordinates=location.coordinates,
            temperature=temperature,
            feels_like=_safe_float(current.get("apparent_temperature")),
            humidity=_safe_int(current.get("relative_humidity_2m")),
            pressure=_safe_int(current.get("surface_pressure")),
            wind_speed=_safe_float(current.get("wind_speed_10m")),
            weather_condition=condition,
            description=description,
            observation_timestamp=obs_time,
            units=safe_units,
            provider=self.provider_name,
            timezone=tz_name,
            timezone_offset_seconds=tz_offset,
        )

    async def get_forecast(self, city: str, units: str = "metric") -> WeatherForecast:
        location = await self.geocode_city(city)
        safe_units, data = await self._fetch_forecast_payload(
            location,
            units,
            include_current=False,
            include_forecast=True,
        )

        hourly = data.get("hourly") if isinstance(data.get("hourly"), dict) else {}
        h_times = hourly.get("time") if isinstance(hourly.get("time"), list) else []
        h_temp = hourly.get("temperature_2m")
        h_feels = hourly.get("apparent_temperature")
        h_humidity = hourly.get("relative_humidity_2m")
        h_wind = hourly.get("wind_speed_10m")
        h_precip = hourly.get("precipitation_probability")
        h_code = hourly.get("weather_code")

        hourly_points: list[ForecastPoint] = []
        for idx, ts in enumerate(h_times):
            temp = _safe_float(_safe_list_value(h_temp, idx))
            if ts is None or temp is None:
                continue
            condition, description = wmo_code_to_condition(_safe_list_value(h_code, idx))
            hourly_points.append(
                ForecastPoint(
                    timestamp=str(ts),
                    temperature=temp,
                    feels_like=_safe_float(_safe_list_value(h_feels, idx)),
                    humidity=_safe_int(_safe_list_value(h_humidity, idx)),
                    wind_speed=_safe_float(_safe_list_value(h_wind, idx)),
                    condition=condition,
                    description=description,
                    precipitation_probability=_safe_int(_safe_list_value(h_precip, idx)),
                )
            )

        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
        d_times = daily.get("time") if isinstance(daily.get("time"), list) else []
        d_max = daily.get("temperature_2m_max")
        d_min = daily.get("temperature_2m_min")
        d_precip = daily.get("precipitation_probability_max")
        d_wind = daily.get("wind_speed_10m_max")
        d_code = daily.get("weather_code")

        daily_points: list[DailyForecastPoint] = []
        for idx, day in enumerate(d_times):
            t_max = _safe_float(_safe_list_value(d_max, idx))
            t_min = _safe_float(_safe_list_value(d_min, idx))
            if day is None or t_max is None or t_min is None:
                continue
            condition, description = wmo_code_to_condition(_safe_list_value(d_code, idx))
            daily_points.append(
                DailyForecastPoint(
                    date=str(day),
                    temperature_max=t_max,
                    temperature_min=t_min,
                    precipitation_probability_max=_safe_int(_safe_list_value(d_precip, idx)),
                    wind_speed_max=_safe_float(_safe_list_value(d_wind, idx)),
                    condition=condition,
                    description=description,
                )
            )

        if not hourly_points and not daily_points:
            raise WeatherRequestError("Open-Meteo did not return usable forecast data.")

        tz_offset = _safe_int(data.get("utc_offset_seconds"))
        tz_name = str(data["timezone"]) if data.get("timezone") is not None else location.timezone

        return WeatherForecast(
            city=location.name,
            country=location.country,
            coordinates=location.coordinates,
            timezone_offset_seconds=tz_offset,
            timezone=tz_name,
            units=safe_units,
            provider=self.provider_name,
            forecast_interval="hourly",
            forecast_horizon="7-day",
            items=hourly_points,
            daily_items=daily_points,
        )


class OpenWeatherMapProvider(WeatherProvider):
    """Optional OpenWeatherMap v2.5 REST API adapter (requires WEATHER_API_KEY).

    Provides live current weather and 3-hour-interval 5-day forecasts.
    Never logs request URLs containing the API key.
    """

    provider_name = "openweathermap"
    supported_features = ["current_weather", "5day_3hour_forecast", "metric", "imperial"]
    _BASE_URL = "https://api.openweathermap.org/data/2.5"

    def __init__(
        self,
        api_key: str,
        timeout_seconds: float = 15.0,
        max_retries: int = 1,
    ) -> None:
        self._api_key = api_key.strip()
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def _fetch_json(self, path: str, city: str, units: str) -> dict[str, Any]:
        if not self.is_configured():
            raise WeatherNotConfiguredError("Weather service is not configured.")

        safe_units = normalize_units(units)
        url = f"{self._BASE_URL}/{path}"
        params = {"q": city, "appid": self._api_key, "units": safe_units}
        try:
            return await _get_json_with_retry(
                url=url,
                params=params,
                timeout_seconds=self._timeout,
                max_retries=self._max_retries,
                provider_label="OpenWeatherMap",
            )
        except WeatherCityNotFoundError as exc:
            raise WeatherCityNotFoundError(
                f"Location '{city}' was not found by OpenWeatherMap."
            ) from exc

    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        clean_city = validate_city_name(city)
        safe_units = normalize_units(units)
        data = await self._fetch_json("weather", clean_city, safe_units)

        main = data.get("main") or {}
        weather_list = data.get("weather") or [{}]
        w0 = weather_list[0] if isinstance(weather_list[0], dict) else {}
        wind = data.get("wind") or {}
        coord_raw = data.get("coord")
        coords = (
            Coordinates(lat=float(coord_raw["lat"]), lon=float(coord_raw["lon"]))
            if isinstance(coord_raw, dict) and "lat" in coord_raw and "lon" in coord_raw
            else None
        )
        if "temp" not in main:
            raise WeatherRequestError("Weather provider response missing temperature data.")

        tz_offset_raw = data.get("timezone")
        tz_offset = _safe_int(tz_offset_raw)
        return CurrentWeather(
            city=str(data.get("name") or clean_city),
            country=(data.get("sys") or {}).get("country"),
            coordinates=coords,
            temperature=float(main["temp"]),
            feels_like=float(main["feels_like"]) if "feels_like" in main else None,
            humidity=int(main["humidity"]) if "humidity" in main else None,
            pressure=int(main["pressure"]) if "pressure" in main else None,
            wind_speed=float(wind["speed"]) if "speed" in wind else None,
            weather_condition=str(w0.get("main") or "Unknown"),
            description=str(w0.get("description") or "").capitalize(),
            observation_timestamp=_unix_to_iso(data.get("dt")),
            units=safe_units,
            provider=self.provider_name,
            timezone="UTC" if data.get("dt") is not None else None,
            timezone_offset_seconds=tz_offset,
        )

    async def get_forecast(self, city: str, units: str = "metric") -> WeatherForecast:
        clean_city = validate_city_name(city)
        safe_units = normalize_units(units)
        data = await self._fetch_json("forecast", clean_city, safe_units)

        city_info = data.get("city") or {}
        coord_raw = city_info.get("coord")
        coords = (
            Coordinates(lat=float(coord_raw["lat"]), lon=float(coord_raw["lon"]))
            if isinstance(coord_raw, dict) and "lat" in coord_raw and "lon" in coord_raw
            else None
        )
        entries = data.get("list") or []
        points: list[ForecastPoint] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            main = entry.get("main") or {}
            if "temp" not in main:
                continue
            weather_list = entry.get("weather") or [{}]
            w0 = weather_list[0] if isinstance(weather_list[0], dict) else {}
            wind = entry.get("wind") or {}
            points.append(
                ForecastPoint(
                    timestamp=_unix_to_iso(entry.get("dt")),
                    temperature=float(main["temp"]),
                    feels_like=float(main["feels_like"]) if "feels_like" in main else None,
                    humidity=int(main["humidity"]) if "humidity" in main else None,
                    wind_speed=float(wind["speed"]) if "speed" in wind else None,
                    condition=str(w0.get("main") or "Unknown"),
                    description=str(w0.get("description") or "").capitalize(),
                )
            )

        return WeatherForecast(
            city=str(city_info.get("name") or clean_city),
            country=city_info.get("country"),
            coordinates=coords,
            timezone_offset_seconds=city_info.get("timezone"),
            units=safe_units,
            provider=self.provider_name,
            forecast_interval="3-hour",
            forecast_horizon="5-day",
            items=points,
        )


def build_weather_provider(settings: Settings) -> WeatherProvider:
    provider = settings.weather_provider.strip().lower()
    if provider == "open-meteo":
        return OpenMeteoProvider()
    if provider == "openweathermap":
        return OpenWeatherMapProvider(api_key=settings.weather_api_key.get_secret_value())
    raise WeatherNotConfiguredError("Configured weather provider is not supported.")


def get_weather_status(settings: Settings) -> dict:
    provider = settings.weather_provider.strip().lower()
    if provider == "open-meteo":
        return {
            "configured": True,
            "provider": "open-meteo",
            "units": settings.weather_units,
            "supported_features": OpenMeteoProvider.supported_features,
            "missing_env_vars": [],
        }
    if provider == "openweathermap":
        key_present = bool(settings.weather_api_key.get_secret_value().strip())
        return {
            "configured": key_present,
            "provider": "openweathermap",
            "units": settings.weather_units,
            "supported_features": OpenWeatherMapProvider.supported_features,
            "missing_env_vars": [] if key_present else ["WEATHER_API_KEY"],
        }
    return {
        "configured": False,
        "provider": provider,
        "units": settings.weather_units,
        "supported_features": [],
        "missing_env_vars": ["WEATHER_PROVIDER (use 'open-meteo' or 'openweathermap')"],
    }
