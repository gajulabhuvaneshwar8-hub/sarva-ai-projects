import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Astrology from "../pages/Astrology";
import type { AstrologyStatusResponse } from "../types/api";

const mockFetchAstrologyStatus = vi.fn<() => Promise<AstrologyStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../contexts/PreferencesContext", () => ({
  usePreferences: () => ({ language: "both", setLanguage: vi.fn() }),
}));

vi.mock("../services/api", () => ({
  fetchAstrologyStatus: () => mockFetchAstrologyStatus(),
  generateAstrologyReadingApi: vi.fn(),
}));

const baseStatus: AstrologyStatusResponse = {
  configured: false,
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  supported_modes: ["daily_horoscope", "birth_chart", "compatibility", "ask"],
  zodiac_signs: [
    { id: "aries", english: "Aries", vedic: "Mesha", telugu: "మేషం" },
    { id: "leo", english: "Leo", vedic: "Simha", telugu: "సింహం" },
  ],
  missing_env_vars: [],
};

describe("Astrology page", () => {
  beforeEach(() => {
    mockFetchAstrologyStatus.mockReset();
  });

  it("shows generic server message when missing_env_vars is empty", async () => {
    mockFetchAstrologyStatus.mockResolvedValue({ ...baseStatus, missing_env_vars: [] });

    render(<Astrology />);

    expect(
      await screen.findByText(/Astrology readings are not currently configured on the server\./i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend\/\.env/i)).not.toBeInTheDocument();
  });

  it("shows missing env var name when backend reports it in non-production", async () => {
    mockFetchAstrologyStatus.mockResolvedValue({
      ...baseStatus,
      missing_env_vars: ["ASTROLOGY_PROVIDER_KEY"],
    });

    render(<Astrology />);

    expect(
      await screen.findByText(/Configure ASTROLOGY_PROVIDER_KEY in backend\/\.env/i)
    ).toBeInTheDocument();
  });

  it("switches modes and renders birth chart and compatibility fields", async () => {
    mockFetchAstrologyStatus.mockResolvedValue({ ...baseStatus, configured: true });

    render(<Astrology />);

    expect(await screen.findByLabelText(/Zodiac Sign \(Rashi\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Compatibility/i }));
    expect(screen.getByLabelText(/Second Sign \(Rashi\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Birth Chart \/ Kundali/i }));
    expect(screen.getByLabelText(/Date of Birth/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Ask Astrology/i }));
    expect(screen.getByLabelText(/Your Astrology Question/i)).toBeInTheDocument();
  });
});
