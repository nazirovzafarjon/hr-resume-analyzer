import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import JobCreatePage from "./JobCreatePage";
import { renderInDataRouter, fakeJwt } from "../../test/utils";
import { resetAIUsage } from "../../hooks/useAIUsage";
import { saveTokens } from "../../auth/tokenStorage";
import type { AIUsage } from "../../types/user";

vi.mock("../../services/jobsService", () => ({
  analyzeVacancy: vi.fn(),
  createJob: vi.fn(),
  publishApplicationForm: vi.fn(),
}));
vi.mock("../../services/settingsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/settingsService")>()),
  getAIUsage: vi.fn(),
}));

import * as jobsService from "../../services/jobsService";
import { getAIUsage } from "../../services/settingsService";

function jobsLeft(remaining: number): AIUsage {
  return {
    mode: "platform",
    cv_checks: { limit: 20, used: 0, remaining: 20 },
    job_analyses: { limit: 2, used: 2 - remaining, remaining },
    resets_at: new Date(Date.UTC(2027, 0, 1, 12)).toISOString(),
    cv_check_cost: 1,
    cv_upload_cost: 0.5,
  };
}

async function fillBasics() {
  fireEvent.change(await screen.findByLabelText(/Company name/), { target: { value: "Acme" } });
  fireEvent.change(screen.getByLabelText(/^Position/), { target: { value: "Developer" } });
}

describe("JobCreatePage: the monthly AI limit", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetAIUsage();
    saveTokens(fakeJwt({ role: "user" }), "refresh-token");
  });

  it("shows the cost and what is left next to the AI button", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(jobsLeft(1));
    renderInDataRouter(<JobCreatePage />, { path: "/jobs/create" });

    expect(
      await screen.findByText("AI analysis uses 1 AI job creation. Left this month: 1 of 2."),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Analyse with AI" })).toHaveProperty("disabled", false);
  });

  it("turns the AI button off when none are left, and job creation without AI still works", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(jobsLeft(0));
    renderInDataRouter(<JobCreatePage />, { path: "/jobs/create" });
    await fillBasics();

    expect(await screen.findByText(/free AI job creations are used up/)).toBeTruthy();
    const analyse = screen.getByRole("button", { name: "Analyse with AI" });
    expect(analyse).toHaveProperty("disabled", true);

    // Enter in a field submits the form: still no AI call.
    fireEvent.submit(analyse.closest("form")!);
    expect(jobsService.analyzeVacancy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Continue without AI" }));
    expect(await screen.findByRole("button", { name: /Create Job/ })).toBeTruthy();
  });

  it("refreshes the limit after an analysis", async () => {
    vi.mocked(getAIUsage).mockResolvedValue(jobsLeft(2));
    vi.mocked(jobsService.analyzeVacancy).mockResolvedValue({
      company_name: "Acme",
      position: "Developer",
      description: "",
      required_skills: "",
      required_experience: "",
      application_fields: null,
    });
    renderInDataRouter(<JobCreatePage />, { path: "/jobs/create" });
    await fillBasics();
    await screen.findByText(/Left this month: 2 of 2/);

    fireEvent.click(screen.getByRole("button", { name: "Analyse with AI" }));
    await waitFor(() => expect(jobsService.analyzeVacancy).toHaveBeenCalled());
    await waitFor(() => expect(getAIUsage).toHaveBeenCalledTimes(2));
  });
});
