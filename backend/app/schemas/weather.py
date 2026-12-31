"""Pydantic schemas for Stage C Weather API endpoints."""

from pydantic import BaseModel


class CoordinatesResponse(BaseModel):
    lat: float
    lon: float


class WeatherStatusResponse(BaseModel):
    configured: bool
    provider: str
    units: str
    supported_features: list[str]
    missing_env_vars: list[str]


class CurrentWeatherResponse(BaseModel):
    city: str
    country: str | None = None
    coordinates: CoordinatesResponse | None = None
    temperature: float
    feels_like: float | None = None
    humidity: int | None = None
    pressure: int | None = None
    wind_speed: float | None = None
    weather_condition: str
    description: str
    observation_timestamp: str
    units: str
    provider: str
    timezone: str | None = None
    timezone_offset_seconds: int | None = None


class ForecastItemResponse(BaseModel):
    timestamp: str
    temperature: float
    feels_like: float | None = None
    humidity: int | None = None
    wind_speed: float | None = None
    condition: str
    description: str
    precipitation_probability: int | None = None


class DailyForecastItemResponse(BaseModel):
    date: str
    temperature_max: float
    temperature_min: float
    precipitation_probability_max: int | None = None
    wind_speed_max: float | None = None
    condition: str
    description: str


class WeatherForecastResponse(BaseModel):
    city: str
    country: str | None = None
    coordinates: CoordinatesResponse | None = None
    timezone_offset_seconds: int | None = None
    timezone: str | None = None
    units: str
    provider: str
    forecast_interval: str
    forecast_horizon: str
    items: list[ForecastItemResponse]
    daily_items: list[DailyForecastItemResponse] = []
