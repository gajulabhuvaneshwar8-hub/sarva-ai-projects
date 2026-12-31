import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Agriculture from "../pages/Agriculture";
import type { VisionAnalyzeResponse, VisionStatusResponse } from "../types/api";

const mockAnalyzeImageApi = vi.fn();
const mockFetchVisionStatus = vi.fn<() => Promise<VisionStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../contexts/PreferencesContext", () => ({
  usePreferences: () => ({ language: "both", setLanguage: vi.fn() }),
}));

vi.mock("../services/api", () => ({
  ApiError: class ApiError extends Error {
    status: number;
    retryAfterSeconds: number | null;
    constructor(message: string, status: number, _code = "api_error", retryAfter: number | null = null) {
      super(message);
      this.status = status;
      this.retryAfterSeconds = retryAfter;
    }
  },
  fetchAgricultureStatus: vi.fn().mockResolvedValue({
    configured: true,
    research_configured: true,
    weather_configured: true,
    missing_env_vars: [],
    search_diagnostic: null,
  }),
  askAgricultureApi: vi.fn(),
  fetchVisionStatus: () => mockFetchVisionStatus(),
  analyzeImageApi: (...args: unknown[]) => mockAnalyzeImageApi(...args),
}));

const visionStatus: VisionStatusResponse = {
  configured: true,
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  supported_extensions: [".png", ".jpg", ".jpeg", ".webp"],
  supported_modes: ["describe", "ocr", "study_notes", "analyze"],
  max_image_size_mb: 10,
  missing_env_vars: [],
};

const scanResponse: VisionAnalyzeResponse = {
  mode: "analyze",
  language_preference: "both",
  mime_type: "image/jpeg",
  size_bytes: 1234,
  prompt: "scan",
  sections: {
    english: "1. Likely rice blast detected.\n3. Improve drainage and spacing.",
    telugu: "1. వరి అగ్గి తెగులు లక్షణాలు కనిపిస్తున్నాయి.",
    additional: "Verify with local KVK before spraying.",
  },
  plain_text: "Likely rice blast detected.",
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  tokens_used: 90,
  latency_ms: 420,
};

describe("Crop Disease Scanner in Agriculture page", () => {
  beforeEach(() => {
    mockAnalyzeImageApi.mockReset();
    mockFetchVisionStatus.mockReset();
    mockFetchVisionStatus.mockResolvedValue(visionStatus);
    globalThis.URL.createObjectURL = vi.fn(() => "blob:leaf-preview");
    globalThis.URL.revokeObjectURL = vi.fn();
  });

  it("renders Crop Disease Scanner tab with upload and camera controls", async () => {
    render(<Agriculture />);

    fireEvent.click(screen.getByRole("tab", { name: /Crop Disease Scanner/i }));

    expect(await screen.findByLabelText(/Upload Leaf Photo/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Use Camera/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Crop Name/i)).toBeInTheDocument();
  });

  it("submits selected leaf photo to Vision API with agronomic prompt and displays result", async () => {
    mockAnalyzeImageApi.mockResolvedValue(scanResponse);

    render(<Agriculture />);

    fireEvent.click(screen.getByRole("tab", { name: /Crop Disease Scanner/i }));

    fireEvent.change(await screen.findByLabelText(/Crop Name/i), {
      target: { value: "Rice" },
    });

    const input = screen.getByLabelText(/Upload Leaf Photo/i);
    const leafFile = new File(["fake-jpeg"], "leaf.jpg", { type: "image/jpeg" });
    fireEvent.change(input, { target: { files: [leafFile] } });

    expect(await screen.findByAltText(/Selected leaf preview/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Scan Leaf/i }));

    await waitFor(() => {
      expect(mockAnalyzeImageApi).toHaveBeenCalledTimes(1);
    });

    const [token, payload] = mockAnalyzeImageApi.mock.calls[0];
    expect(token).toBe("test-token");
    expect(payload.mode).toBe("analyze");
    expect(payload.language_preference).toBe("both");
    expect(payload.file).toBe(leafFile);
    expect(payload.prompt).toMatch(/User-specified crop: Rice\./i);
    expect(payload.prompt).toMatch(/organic\/home remedy/i);
    expect(payload.prompt).toMatch(/do NOT invent numerical pesticide dosages/i);

    expect(await screen.findByText(/Likely rice blast detected/i)).toBeInTheDocument();
    expect(screen.getByText(/వరి అగ్గి తెగులు/i)).toBeInTheDocument();
    expect(screen.getByText(/Verify with local KVK/i)).toBeInTheDocument();
  });
});
