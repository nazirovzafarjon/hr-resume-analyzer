import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import AIUsageIndicator from "./AIUsageIndicator";
import AIUsageCard from "./AIUsageCard";
import AICostHint from "./AICostHint";
import { refreshAIUsage, resetAIUsage, useAIUsage } from "../../hooks/useAIUsage";
import { useAIActionCost, type AIAction } from "../../hooks/useAIActionCost";
import { clearToken, saveTokens } from "../../auth/tokenStorage";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import type { AIUsage } from "../../types/user";

vi.mock("../../services/settingsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/settingsService")>()),
  getAIUsage: vi.fn(),
}));

import { getAIUsage } from "../../services/settingsService";

const NEXT_MONTH = new Date(Date.UTC(2027, 0, 1, 12)).toISOString();

function platform(cv: [number, number, number], jobs: [number, number, number]): AIUsage {
  return {
    mode: "platform",
    cv_checks: { limit: cv[0], used: cv[1], remaining: cv[2] },
    job_analyses: { limit: jobs[0], used: jobs[1], remaining: jobs[2] },
    resets_at: NEXT_MONTH,
    cv_check_cost: 1,
    cv_upload_cost: 0.5,
  };
}

const OWN_KEY: AIUsage = {
  mode: "custom",
  cv_checks: null,
  job_analyses: null,
  resets_at: null,
  cv_check_cost: 1,
  cv_upload_cost: 0.5,
};

beforeEach(() => {
  resetAIUsage();
  vi.mocked(getAIUsage).mockReset();
  saveTokens(fakeJwt({ role: "user" }), "refresh-token");
});

describe("AI limit in the header", () => {
  it("shows what is left of the free CV checks and AI job creations", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 3.5, 16.5], [2, 1, 1]));
    renderWithProviders(<AIUsageIndicator />);

    const link = await screen.findByRole("link", { name: /16\.5 of 20 CV checks left/ });
    expect(link.getAttribute("href")).toBe("/settings?tab=ai");
    expect(link.getAttribute("aria-label")).toContain("1 of 2 AI job creations left");
    expect(link.getAttribute("aria-label")).toContain("Renews on Jan 1.");
    expect(link.className).toContain("ai-usage-pill--low");
  });

  it("turns red when a limit is used up", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 4, 16], [2, 2, 0]));
    renderWithProviders(<AIUsageIndicator />);
    expect((await screen.findByRole("link", { name: /AI limit/ })).className).toContain("ai-usage-pill--empty");
  });

  it("says there is no limit with the user's own key", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(OWN_KEY);
    renderWithProviders(<AIUsageIndicator />);
    expect(await screen.findByRole("link", { name: "Your own key, no limit" })).toBeTruthy();
    expect(screen.getByText("Own key")).toBeTruthy();
  });

  it("warns when AI is not set up", async () => {
    vi.mocked(getAIUsage).mockResolvedValue({ ...OWN_KEY, mode: "unavailable" });
    renderWithProviders(<AIUsageIndicator />);
    expect(await screen.findByText("AI is off")).toBeTruthy();
  });

  it("shows nothing when the limit cannot be loaded", async () => {
    vi.mocked(getAIUsage).mockRejectedValue(new Error("offline"));
    const { container } = renderWithProviders(<AIUsageIndicator />);
    await waitFor(() => expect(getAIUsage).toHaveBeenCalled());
    expect(container.querySelector(".ai-usage-pill")).toBeNull();
  });
});

describe("AI limit card on the dashboard", () => {
  it("shows used and left for both limits", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 3.5, 16.5], [2, 1, 1]));
    renderWithProviders(<AIUsageCard />);

    expect(await screen.findByText("AI CV checks")).toBeTruthy();
    expect(screen.getByText("16.5 of 20 left")).toBeTruthy();
    expect(screen.getByText("3.5 of 20 used this month")).toBeTruthy();
    const bar = screen.getByRole("progressbar", { name: "AI CV checks" });
    expect(bar.getAttribute("aria-valuenow")).toBe("3.5");
    expect(screen.getByText("AI job creations")).toBeTruthy();
    expect(screen.getByText(/uses 1, the AI read of an uploaded CV uses 0\.5/)).toBeTruthy();
  });

  it("explains the user's own key has no limit", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(OWN_KEY);
    renderWithProviders(<AIUsageCard />);
    expect(await screen.findByText("Your own key, no limit")).toBeTruthy();
  });
});

function Probe({ action, count }: { action: AIAction; count?: number }) {
  const cost = useAIActionCost(action, count);
  return (
    <>
      <AICostHint cost={cost} />
      <button disabled={cost.blocked}>run</button>
    </>
  );
}

describe("cost next to an AI button", () => {
  it("says how much of the CV checks the queued uploads fit", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 18.5, 1.5], [2, 0, 2]));
    renderWithProviders(<Probe action="cvUpload" count={5} />);
    expect(
      await screen.findByText(/Only 1\.5 CV checks are left this month: AI reads the first 3 of these 5 CVs/),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "run" })).toHaveProperty("disabled", false);
  });

  it("never blocks a CV upload: past the limit the drafts are filled by hand", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 20, 0], [2, 0, 2]));
    renderWithProviders(<Probe action="cvUpload" count={2} />);
    expect(await screen.findByText(/uploaded without AI/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "run" })).toHaveProperty("disabled", false);
  });

  it("blocks a full CV check when the checks are used up, with a way out", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 19.5, 0.5], [2, 0, 2]));
    renderWithProviders(<Probe action="cvCheck" />);
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("used up"));
    expect(screen.getByRole("link", { name: "AI settings" }).getAttribute("href")).toBe("/settings?tab=ai");
    expect(screen.getByRole("button", { name: "run" })).toHaveProperty("disabled", true);
  });

  it("shows what is left before an AI action", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 2, 18], [2, 0, 2]));
    renderWithProviders(<Probe action="cvCheck" />);
    expect(await screen.findByText("An AI check uses 1 CV check. Left this month: 18 of 20.")).toBeTruthy();
  });
});

function Reader() {
  const { usage } = useAIUsage();
  return <p data-testid="mode">{usage?.mode ?? "none"}</p>;
}

describe("the shared AI limit", () => {
  it("is not requested without a signed-in session", async () => {
    clearToken();
    renderWithProviders(<Reader />);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(getAIUsage).not.toHaveBeenCalled();
  });

  it("runs one request at a time and one more after it, never more", async () => {
    let answer: (value: AIUsage) => void = () => {};
    vi.mocked(getAIUsage).mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    const first = refreshAIUsage();
    void refreshAIUsage();
    void refreshAIUsage();
    await Promise.resolve();
    answer(OWN_KEY);
    await waitFor(() => expect(getAIUsage).toHaveBeenCalledTimes(2));
    answer(OWN_KEY);
    await first;
    expect(getAIUsage).toHaveBeenCalledTimes(2);
  });

  it("drops an answer that belongs to the previous session", async () => {
    let answer: (value: AIUsage) => void = () => {};
    vi.mocked(getAIUsage).mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    vi.mocked(getAIUsage).mockResolvedValue(platform([20, 0, 20], [2, 0, 2]));
    renderWithProviders(<Reader />);
    await waitFor(() => expect(getAIUsage).toHaveBeenCalledTimes(1));

    resetAIUsage();
    answer(OWN_KEY);
    await refreshAIUsage();
    await waitFor(() => expect(screen.getByTestId("mode").textContent).toBe("platform"));
  });
});
