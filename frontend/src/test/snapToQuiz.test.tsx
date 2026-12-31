import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SnapToQuiz } from "../components/exam/SnapToQuiz";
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

const quizResponse: VisionAnalyzeResponse = {
  mode: "analyze",
  language_preference: "both",
  mime_type: "image/png",
  size_bytes: 2048,
  prompt: "mcqs",
  sections: {
    english: "1. What is Ohm's law?\nA) V=IR\n**Correct Answer:** A",
    telugu: "1. ఓం నియమం ఏమిటి?",
    additional: null,
  },
  plain_text: "What is Ohm's law?",
  provider: "gemini",
  model: "gemini-3.5-flash-lite",
  tokens_used: 120,
  latency_ms: 350,
};

describe("SnapToQuiz", () => {
  beforeEach(() => {
    mockAnalyzeImageApi.mockReset();
    mockFetchVisionStatus.mockReset();
    mockFetchVisionStatus.mockResolvedValue(visionStatus);
    globalThis.URL.createObjectURL = vi.fn(() => "blob:notes-preview");
    globalThis.URL.revokeObjectURL = vi.fn();
  });

  it("renders upload, camera, output mode, and question count controls", async () => {
    render(<SnapToQuiz />);

    expect(
      await screen.findByLabelText(/Upload Notes \/ Textbook Photo/i)
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Use Camera/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^MCQs/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Flashcards/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Quick Summary/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /5 Questions/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /10 Questions/i })).toBeInTheDocument();
  });

  it("submits selected notes image with analyze mode and displays generated output", async () => {
    mockAnalyzeImageApi.mockResolvedValue(quizResponse);

    render(<SnapToQuiz />);

    await screen.findByLabelText(/Upload Notes \/ Textbook Photo/i);

    fireEvent.click(screen.getByRole("button", { name: /10 Questions/i }));

    const input = screen.getByLabelText(/Upload Notes \/ Textbook Photo/i);
    const notesFile = new File(["fake-png"], "notes.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [notesFile] } });

    expect(await screen.findByAltText(/Selected notes preview/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Generate$/i }));

    await waitFor(() => {
      expect(mockAnalyzeImageApi).toHaveBeenCalledTimes(1);
    });

    const [token, payload] = mockAnalyzeImageApi.mock.calls[0];
    expect(token).toBe("test-token");
    expect(payload.mode).toBe("analyze");
    expect(payload.language_preference).toBe("both");
    expect(payload.file).toBe(notesFile);
    expect(payload.prompt).toMatch(/exactly 10 multiple-choice questions/i);

    expect(await screen.findByText(/What is Ohm's law\?/i)).toBeInTheDocument();
    expect(screen.getByText(/ఓం నియమం ఏమిటి\?/i)).toBeInTheDocument();
  });
});
