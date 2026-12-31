import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Weather from "../pages/Weather";
import type { WeatherStatusResponse } from "../types/api";

const mockFetchWeatherStatus = vi.fn<() => Promise<WeatherStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../services/api", () => ({
  fetchWeatherStatus: () => mockFetchWeatherStatus(),
  fetchCurrentWeather: vi.fn(),
  fetchWeatherForecast: vi.fn(),
}));

const baseStatus: WeatherStatusResponse = {
  configured: false,
  provider: "openweathermap",
  units: "metric",
  supported_features: [],
  missing_env_vars: [],
};

describe("Weather status banner", () => {
  beforeEach(() => {
    mockFetchWeatherStatus.mockReset();
  });

  it("shows generic server message when missing_env_vars is empty", async () => {
    mockFetchWeatherStatus.mockResolvedValue({ ...baseStatus, missing_env_vars: [] });

    render(<Weather />);

    expect(
      await screen.findByText(
        /Active provider "openweathermap" is not currently configured on the server\./i
      )
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend\/\.env/i)).not.toBeInTheDocument();
  });

  it("shows missing env vars when backend reports them in non-production", async () => {
    mockFetchWeatherStatus.mockResolvedValue({
      ...baseStatus,
      missing_env_vars: ["WEATHER_API_KEY"],
    });

    render(<Weather />);

    expect(
      await screen.findByText(
        /Active provider "openweathermap" requires WEATHER_API_KEY in backend\/\.env\./i
      )
    ).toBeInTheDocument();
  });
});
