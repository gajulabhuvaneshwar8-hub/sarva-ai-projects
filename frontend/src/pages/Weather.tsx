import { useEffect, useState, type FormEvent } from "react";
import {
  CalendarDays,
  Clock,
  CloudRain,
  CloudSun,
  Droplets,
  Gauge,
  Loader2,
  MapPin,
  RefreshCw,
  Thermometer,
  Wind,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { fetchCurrentWeather, fetchWeatherForecast, fetchWeatherStatus } from "../services/api";
import type {
  CurrentWeatherResponse,
  WeatherForecastResponse,
  WeatherStatusResponse,
} from "../types/api";
import { ModuleHeader } from "../components/common/ModuleHeader";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

function formatWeatherTimestamp(timestamp: string): string {
  // Open-Meteo returns naive location-local ISO strings (e.g. "2026-12-26T14:00").
  const naiveMatch = timestamp.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(timestamp);
  if (naiveMatch && !hasOffset) {
    const [, year, month, day, hour, minute] = naiveMatch;
    const utcDate = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute)));
    return utcDate.toLocaleString([], {
      timeZone: "UTC",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }
  const parsed = new Date(timestamp);
  if (Number.isNaN(parsed.getTime())) return timestamp;
  return parsed.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatDayLabel(dateStr: string): string {
  const match = dateStr.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return dateStr;
  const [, year, month, day] = match;
  const utcDate = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  return utcDate.toLocaleDateString([], {
    timeZone: "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export default function Weather() {
  useDocumentTitle("Weather");
  const { accessToken } = useAuth();
  const [city, setCity] = useState("");
  const [lastCity, setLastCity] = useState("");
  const [units, setUnits] = useState<"metric" | "imperial">("metric");
  const [forecastTab, setForecastTab] = useState<"hourly" | "daily">("hourly");
  const [status, setStatus] = useState<WeatherStatusResponse | null>(null);
  const [current, setCurrent] = useState<CurrentWeatherResponse | null>(null);
  const [forecast, setForecast] = useState<WeatherForecastResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchWeatherStatus()
      .then((data) => {
        setStatus(data);
        setUnits(data.units);
      })
      .catch(() => setStatus(null));
  }, []);

  const loadWeather = async (targetCity: string, targetUnits: "metric" | "imperial") => {
    const trimmed = targetCity.trim();
    if (trimmed.length < 2) return;
    if (!accessToken) {
      setCurrent(null);
      setForecast(null);
      setError("Your session has expired. Please sign in again.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [curData, fcData] = await Promise.all([
        fetchCurrentWeather(trimmed, targetUnits, accessToken),
        fetchWeatherForecast(trimmed, targetUnits, accessToken),
      ]);
      setCurrent(curData);
      setForecast(fcData);
      setLastCity(trimmed);
    } catch (err) {
      setCurrent(null);
      setForecast(null);
      setError(err instanceof Error ? err.message : "Unable to fetch live weather data.");
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void loadWeather(city, units);
  };

  const handleUnitsChange = (next: "metric" | "imperial") => {
    setUnits(next);
    if (lastCity) {
      void loadWeather(lastCity, next);
    }
  };

  const tempUnit = units === "imperial" ? "°F" : "°C";
  const windUnit = units === "imperial" ? "mph" : "m/s";
  const hasDaily = Boolean(forecast && forecast.daily_items && forecast.daily_items.length > 0);
  const hasHourly = Boolean(forecast && forecast.items && forecast.items.length > 0);
  const activeTab = hasDaily && forecastTab === "daily" ? "daily" : "hourly";

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={CloudSun}
        title="Weather Assistant"
        teluguTitle="వాతావరణ సమాచారం"
        badge={status?.configured ? `Live · ${status.provider}` : "Setup required"}
        subtitle="Real-time current weather, hourly forecasts, and 7-day daily forecasts powered by Open-Meteo (no API key required)."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Live weather provider not configured"
          description={
            status.missing_env_vars.length > 0
              ? `Active provider "${status.provider}" requires ${status.missing_env_vars.join(", ")} in backend/.env. SarvaAI never displays fabricated weather readings.`
              : `Active provider "${status.provider}" is not currently configured on the server. SarvaAI never displays fabricated weather readings.`
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="flex flex-col gap-3 rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm sm:flex-row sm:items-center"
      >
        <div className="relative flex-1">
          <label htmlFor="weather-location" className="visually-hidden">
            City or district name
          </label>
          <MapPin
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-secondary"
            aria-hidden="true"
          />
          <input
            id="weather-location"
            type="text"
            value={city}
            onChange={(e) => setCity(e.target.value)}
            placeholder="Enter city or district (e.g., Hyderabad, Vijayawada)…"
            className="h-10 w-full rounded-xl border border-surface-border bg-surface-bg pl-9 pr-3 text-sm text-ink-primary placeholder:text-ink-secondary"
          />
        </div>

        <div
          role="group"
          aria-label="Temperature units"
          className="inline-flex rounded-lg border border-surface-border bg-surface-subtle p-0.5 self-start sm:self-auto"
        >
          <button
            type="button"
            aria-pressed={units === "metric"}
            onClick={() => handleUnitsChange("metric")}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              units === "metric"
                ? "bg-surface-card text-brand-primary shadow-sm"
                : "text-ink-secondary hover:text-ink-primary"
            }`}
          >
            °C
          </button>
          <button
            type="button"
            aria-pressed={units === "imperial"}
            onClick={() => handleUnitsChange("imperial")}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              units === "imperial"
                ? "bg-surface-card text-brand-primary shadow-sm"
                : "text-ink-secondary hover:text-ink-primary"
            }`}
          >
            °F
          </button>
        </div>

        <button
          type="submit"
          disabled={loading || city.trim().length < 2 || (status !== null && !status.configured)}
          className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-brand-primary px-5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          {loading ? "Loading…" : "Get Weather"}
        </button>

        {lastCity && (
          <button
            type="button"
            onClick={() => void loadWeather(lastCity, units)}
            disabled={loading}
            aria-label="Refresh weather data"
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-surface-border bg-surface-bg text-ink-secondary hover:text-ink-primary disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
        )}
      </form>

      {error && <ErrorState title="Weather lookup failed" message={error} />}

      {loading ? (
        <LoadingSkeleton lines={4} />
      ) : current ? (
        <div className="space-y-6">
          <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h2 className="text-xl font-bold text-ink-primary">
                  {current.city}
                  {current.country ? `, ${current.country}` : ""}
                </h2>
                <p className="mt-1 text-sm text-ink-secondary">
                  {current.weather_condition}
                  {current.description ? ` · ${current.description}` : ""}
                </p>
                <p className="mt-1 text-xs text-ink-secondary">
                  Source: {current.provider} · Observed:{" "}
                  {formatWeatherTimestamp(current.observation_timestamp)}
                  {forecast?.timezone ? ` (${forecast.timezone})` : ""}
                  {current.coordinates &&
                    ` · (${current.coordinates.lat.toFixed(2)}, ${current.coordinates.lon.toFixed(2)})`}
                </p>
              </div>
              <div className="text-right">
                <p className="text-4xl font-bold tracking-tight text-brand-primary">
                  {current.temperature.toFixed(1)}
                  {tempUnit}
                </p>
                {current.feels_like !== null && (
                  <p className="mt-1 text-xs text-ink-secondary">
                    Feels like {current.feels_like.toFixed(1)}
                    {tempUnit}
                  </p>
                )}
              </div>
            </div>

            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
                <span className="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <Droplets className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
                  Humidity
                </span>
                <p className="mt-1 text-sm font-semibold text-ink-primary">
                  {current.humidity !== null ? `${current.humidity}%` : "N/A"}
                </p>
              </div>
              <div className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
                <span className="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <Wind className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
                  Wind
                </span>
                <p className="mt-1 text-sm font-semibold text-ink-primary">
                  {current.wind_speed !== null ? `${current.wind_speed} ${windUnit}` : "N/A"}
                </p>
              </div>
              <div className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
                <span className="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <Gauge className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
                  Pressure
                </span>
                <p className="mt-1 text-sm font-semibold text-ink-primary">
                  {current.pressure !== null ? `${current.pressure} hPa` : "N/A"}
                </p>
              </div>
              <div className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
                <span className="flex items-center gap-1.5 text-xs text-ink-secondary">
                  <Thermometer className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
                  Units
                </span>
                <p className="mt-1 text-sm font-semibold text-ink-primary">
                  {current.units === "imperial" ? "Imperial (°F)" : "Metric (°C)"}
                </p>
              </div>
            </div>
          </section>

          {forecast && (hasHourly || hasDaily) && (
            <section className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold text-ink-primary">
                    Forecast ({forecast.forecast_interval} · {forecast.forecast_horizon})
                  </h2>
                  <p className="text-xs text-ink-secondary">
                    Source: {forecast.provider}
                    {forecast.timezone ? ` · ${forecast.timezone}` : ""}
                    {forecast.timezone_offset_seconds !== null &&
                      ` (UTC${forecast.timezone_offset_seconds >= 0 ? "+" : ""}${(forecast.timezone_offset_seconds / 3600).toFixed(1)})`}
                  </p>
                </div>

                {hasHourly && hasDaily && (
                  <div
                    role="tablist"
                    aria-label="Forecast view"
                    className="inline-flex rounded-lg border border-surface-border bg-surface-subtle p-0.5"
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === "hourly"}
                      onClick={() => setForecastTab("hourly")}
                      className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium ${
                        activeTab === "hourly"
                          ? "bg-surface-card text-brand-primary shadow-sm"
                          : "text-ink-secondary hover:text-ink-primary"
                      }`}
                    >
                      <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                      Hourly
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === "daily"}
                      onClick={() => setForecastTab("daily")}
                      className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium ${
                        activeTab === "daily"
                          ? "bg-surface-card text-brand-primary shadow-sm"
                          : "text-ink-secondary hover:text-ink-primary"
                      }`}
                    >
                      <CalendarDays className="h-3.5 w-3.5" aria-hidden="true" />
                      7-Day
                    </button>
                  </div>
                )}
              </div>

              {activeTab === "daily" && hasDaily ? (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {forecast.daily_items.map((day) => (
                    <div
                      key={day.date}
                      className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm"
                    >
                      <p className="text-xs font-semibold text-ink-primary">
                        {formatDayLabel(day.date)}
                      </p>
                      <p className="mt-1 text-lg font-bold text-ink-primary">
                        {day.temperature_max.toFixed(1)}
                        {tempUnit}{" "}
                        <span className="text-sm font-normal text-ink-secondary">
                          / {day.temperature_min.toFixed(1)}
                          {tempUnit}
                        </span>
                      </p>
                      <p className="mt-0.5 text-xs text-ink-secondary">{day.description}</p>
                      <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-ink-secondary">
                        {day.precipitation_probability_max !== null && (
                          <span className="inline-flex items-center gap-1">
                            <CloudRain className="h-3 w-3 text-brand-primary" aria-hidden="true" />
                            {day.precipitation_probability_max}% rain
                          </span>
                        )}
                        {day.wind_speed_max !== null && (
                          <span className="inline-flex items-center gap-1">
                            <Wind className="h-3 w-3 text-brand-primary" aria-hidden="true" />
                            {day.wind_speed_max} {windUnit}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                  {forecast.items.slice(0, 24).map((point) => (
                    <div
                      key={point.timestamp}
                      className="rounded-xl border border-surface-border bg-surface-card p-3.5 shadow-sm"
                    >
                      <p className="text-[11px] font-medium text-ink-secondary">
                        {formatWeatherTimestamp(point.timestamp)}
                      </p>
                      <p className="mt-1 text-lg font-bold text-ink-primary">
                        {point.temperature.toFixed(1)}
                        {tempUnit}
                      </p>
                      <p className="text-xs text-ink-secondary">
                        {point.condition}
                        {point.humidity !== null ? ` · ${point.humidity}% RH` : ""}
                      </p>
                      {point.precipitation_probability !== null && (
                        <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-ink-secondary">
                          <CloudRain className="h-3 w-3 text-brand-primary" aria-hidden="true" />
                          {point.precipitation_probability}% chance
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      ) : (
        <EmptyState
          icon={CloudSun}
          title="Search a city for live weather"
          description="Live current observations, hourly forecasts, and 7-day daily forecasts from Open-Meteo appear here with timestamps, coordinates, and source attribution."
        />
      )}
    </div>
  );
}
