import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import AIProviderSettings from "./AIProviderSettings";
import { getAIProvider } from "../../services/settingsService";
import { renderWithProviders } from "../../test/utils";
import type { AIProviderSettings as Status } from "../../types/user";

vi.mock("../../services/settingsService", () => ({
  getAIProvider: vi.fn(),
  saveAIProvider: vi.fn(),
  removeAIProvider: vi.fn(),
  testAIProvider: vi.fn(),
  getAIUsage: vi.fn(() => Promise.reject(new Error("offline"))),
}));

const base: Status = {
  configured: false,
  source: "default",
  provider: null,
  model_id: null,
  masked_api_key: null,
  updated_at: null,
  can_save: true,
  required: false,
  user_config_enabled: true,
  supported_providers: ["openrouter", "groq", "gemini"],
  base_url: null,
  monthly_cv_limit: null,
  cv_checks_used_this_month: 0,
  monthly_job_limit: null,
  job_analyses_used_this_month: 0,
  quota_resets_at: null,
};

function renderWith(status: Partial<Status>) {
  vi.mocked(getAIProvider).mockResolvedValueOnce({ ...base, ...status });
  renderWithProviders(<AIProviderSettings />);
}

describe("AIProviderSettings status", () => {
  it("says AI is off until configured when the server requires an own provider", async () => {
    renderWith({ required: true });
    expect(await screen.findByText("Not configured")).toBeTruthy();
    expect(screen.getByText(/run only with your own provider/)).toBeTruthy();
    expect(screen.getByText(/run with your API key and model/)).toBeTruthy();
    expect(screen.queryByText(/YolLab Free Plan/)).toBeNull();
  });

  it("shows Free Plan mode and hides the custom key form and badge by default", async () => {
    renderWith({
      required: false,
      source: "default",
      monthly_cv_limit: 20,
      cv_checks_used_this_month: 7,
      monthly_job_limit: 2,
      job_analyses_used_this_month: 1,
      quota_resets_at: "2027-01-01T00:00:00Z",
    });
    expect(await screen.findByText(/7 of 20 AI CV checks and 1 of 2 AI job creations used/)).toBeTruthy();
    expect(screen.queryByText("Using your custom provider")).toBeNull();
    expect(document.querySelector('input[type="password"]')).toBeNull();
  });

  it("reveals the custom API key form only when switching to Custom API Key mode", async () => {
    renderWith({
      required: false,
      source: "default",
      monthly_cv_limit: 20,
      cv_checks_used_this_month: 0,
      monthly_job_limit: 2,
      job_analyses_used_this_month: 0,
    });
    const customToggle = await screen.findByRole("button", { name: "Custom API Key" });
    fireEvent.click(customToggle);
    expect(document.querySelector('input[type="password"]')).not.toBeNull();
    expect(screen.getByText(/no monthly limits/)).toBeTruthy();
  });

  it("says own API keys are not available yet and never shows the key form while they are off", async () => {
    renderWith({ user_config_enabled: false, monthly_cv_limit: 100, monthly_job_limit: 3 });
    const customToggle = await screen.findByRole("button", { name: "Custom API Key" });
    fireEvent.click(customToggle);
    fireEvent.click(await screen.findByRole("button", { name: "Use my own API key" }));
    expect(document.querySelector('input[type="password"]')).toBeNull();
    expect((await screen.findAllByText(/not available yet/)).length).toBeGreaterThan(0);
  });

  it("shows the user's own provider without exposing the key", async () => {
    renderWith({
      required: false,
      configured: true,
      source: "custom",
      provider: "openrouter",
      model_id: "deepseek/deepseek-v4.1-flash",
      masked_api_key: "••••••••4f2a",
    });
    expect(await screen.findByText("Using your custom provider")).toBeTruthy();
    const keyInput = document.querySelector('input[type="password"]') as HTMLInputElement;
    expect(keyInput.value).toBe(""); // the saved key is never pre-filled
  });
});
