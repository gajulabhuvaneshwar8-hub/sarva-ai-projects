import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Voice from "../pages/Voice";
import type { VoiceStatusResponse } from "../types/api";

const mockFetchVoiceStatus = vi.fn<() => Promise<VoiceStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../contexts/PreferencesContext", () => ({
  usePreferences: () => ({ language: "both", setLanguage: vi.fn() }),
}));

vi.mock("../services/api", () => ({
  fetchVoiceStatus: () => mockFetchVoiceStatus(),
  processVoiceAudioApi: vi.fn(),
}));

const baseStatus: VoiceStatusResponse = {
  configured: false,
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  supported_extensions: [".wav", ".mp3", ".webm", ".ogg", ".m4a"],
  supported_modes: ["respond", "transcribe"],
  max_audio_size_mb: 10,
  missing_env_vars: [],
};

describe("Voice page", () => {
  beforeEach(() => {
    mockFetchVoiceStatus.mockReset();
  });

  it("shows generic server message when missing_env_vars is empty", async () => {
    mockFetchVoiceStatus.mockResolvedValue({ ...baseStatus, missing_env_vars: [] });

    render(<Voice />);

    expect(
      await screen.findByText(/Voice processing is not currently configured on the server\./i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend\/\.env/i)).not.toBeInTheDocument();
  });

  it("shows missing env var name when backend reports it in non-production", async () => {
    mockFetchVoiceStatus.mockResolvedValue({
      ...baseStatus,
      missing_env_vars: ["VOICE_PROVIDER_KEY"],
    });

    render(<Voice />);

    expect(
      await screen.findByText(/Configure VOICE_PROVIDER_KEY in backend\/\.env/i)
    ).toBeInTheDocument();
  });

  it("rejects unsupported audio formats client-side with a clear error", async () => {
    mockFetchVoiceStatus.mockResolvedValue({ ...baseStatus, configured: true });

    render(<Voice />);

    const input = await screen.findByLabelText(/Audio Upload/i);
    const badFile = new File(["plain text"], "notes.txt", { type: "text/plain" });
    fireEvent.change(input, { target: { files: [badFile] } });

    expect(await screen.findByRole("alert")).toHaveTextContent(/Unsupported audio format/i);
  });
});
