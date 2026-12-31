import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Vision from "../pages/Vision";
import type { VisionStatusResponse } from "../types/api";

const mockFetchVisionStatus = vi.fn<() => Promise<VisionStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../contexts/PreferencesContext", () => ({
  usePreferences: () => ({ language: "both", setLanguage: vi.fn() }),
}));

vi.mock("../services/api", () => ({
  fetchVisionStatus: () => mockFetchVisionStatus(),
  analyzeImageApi: vi.fn(),
}));

const baseStatus: VisionStatusResponse = {
  configured: false,
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  supported_extensions: [".png", ".jpg", ".jpeg", ".webp"],
  supported_modes: ["describe", "ocr", "study_notes", "analyze"],
  max_image_size_mb: 10,
  missing_env_vars: [],
};

describe("Vision page", () => {
  beforeEach(() => {
    mockFetchVisionStatus.mockReset();
  });

  it("shows generic server message when missing_env_vars is empty", async () => {
    mockFetchVisionStatus.mockResolvedValue({ ...baseStatus, missing_env_vars: [] });

    render(<Vision />);

    expect(
      await screen.findByText(/Vision analysis is not currently configured on the server\./i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend\/\.env/i)).not.toBeInTheDocument();
  });

  it("shows missing env var name when backend reports it in non-production", async () => {
    mockFetchVisionStatus.mockResolvedValue({
      ...baseStatus,
      missing_env_vars: ["VISION_PROVIDER_KEY"],
    });

    render(<Vision />);

    expect(
      await screen.findByText(/Configure VISION_PROVIDER_KEY in backend\/\.env/i)
    ).toBeInTheDocument();
  });

  it("rejects unsupported file formats client-side with a clear error", async () => {
    mockFetchVisionStatus.mockResolvedValue({ ...baseStatus, configured: true });

    render(<Vision />);

    const input = await screen.findByLabelText(/Image Upload/i);
    const badFile = new File(["<svg></svg>"], "vector.svg", { type: "image/svg+xml" });
    fireEvent.change(input, { target: { files: [badFile] } });

    expect(await screen.findByRole("alert")).toHaveTextContent(/Unsupported image format/i);
  });
});
