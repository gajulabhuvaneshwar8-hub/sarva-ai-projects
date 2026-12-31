import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Coding from "../pages/Coding";
import type { CodeStatusResponse } from "../types/api";

const mockFetchCodeStatus = vi.fn<() => Promise<CodeStatusResponse>>();

vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ accessToken: "test-token" }),
}));

vi.mock("../contexts/PreferencesContext", () => ({
  usePreferences: () => ({ language: "en", setLanguage: vi.fn() }),
}));

vi.mock("../services/api", () => ({
  fetchCodeStatus: () => mockFetchCodeStatus(),
  validateCodeApi: vi.fn(),
  executeCodeApi: vi.fn(),
  convertCodeApi: vi.fn(),
}));

const baseStatus: CodeStatusResponse = {
  configured: false,
  supported_languages: ["python"],
  limits: {
    max_code_bytes: 32768,
    timeout_seconds: 10,
    max_memory_mb: 256,
    max_output_bytes: 65536,
  },
  missing_env_vars: [],
};

describe("Coding status banner", () => {
  beforeEach(() => {
    mockFetchCodeStatus.mockReset();
  });

  it("shows generic server message when missing_env_vars is empty", async () => {
    mockFetchCodeStatus.mockResolvedValue({ ...baseStatus, missing_env_vars: [] });

    render(
      <MemoryRouter>
        <Coding />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/Isolated code execution is not currently configured on the server\./i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/backend\/\.env/i)).not.toBeInTheDocument();
  });

  it("shows missing env vars when backend reports them in non-production", async () => {
    mockFetchCodeStatus.mockResolvedValue({
      ...baseStatus,
      missing_env_vars: ["SANDBOX_URL", "SANDBOX_AUTH_TOKEN"],
    });

    render(
      <MemoryRouter>
        <Coding />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/Configure SANDBOX_URL, SANDBOX_AUTH_TOKEN in backend\/\.env/i)
    ).toBeInTheDocument();
  });
});
