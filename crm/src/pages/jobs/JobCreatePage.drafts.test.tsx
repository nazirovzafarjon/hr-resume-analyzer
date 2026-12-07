import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import JobCreatePage from "./JobCreatePage";
import { fakeJwt, renderInDataRouter } from "../../test/utils";
import { clearToken, saveTokens } from "../../auth/tokenStorage";
import { ApiError } from "../../utils/apiError";
import type { JobDraft, JobDraftData } from "../../types/job";

vi.mock("../../services/jobsService", () => ({
  analyzeVacancy: vi.fn(),
  createJob: vi.fn(),
  publishApplicationForm: vi.fn(),
  createJobDraft: vi.fn(),
  updateJobDraft: vi.fn(),
  fetchJobDraft: vi.fn(),
}));

import * as jobsService from "../../services/jobsService";

const OTHER_PAGES = [
  { path: "/jobs", element: <p>Jobs page</p> },
  { path: "/settings", element: <p>Settings page</p> },
];

function renderCreatePage(path = "/jobs/create") {
  return renderInDataRouter(<JobCreatePage />, { path, routes: OTHER_PAGES });
}

function savedDraft(data: Partial<JobDraftData>, id = 5): JobDraft {
  const full: JobDraftData = {
    step: "input",
    form_language: "en",
    company_name: "",
    position: "",
    description: "",
    required_experience: "",
    required_skills: [],
    ai_instructions: "",
    requirement_file_name: null,
    requirement_file_size: null,
    requirement_file_text: "",
    review: null,
    form_fields: [],
    ...data,
  };
  return {
    id,
    company_name: full.company_name,
    position: full.position,
    step: full.step,
    created_at: "2026-12-07T10:00:00Z",
    updated_at: "2026-12-07T10:00:00Z",
    data: full,
  };
}

async function typeCompanyAndPosition() {
  fireEvent.change(await screen.findByLabelText(/Company name/), { target: { value: "Acme" } });
  fireEvent.change(screen.getByLabelText(/^Position/), { target: { value: "Marketolog" } });
}

describe("JobCreatePage: leaving with unsaved work", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    saveTokens(fakeJwt({ role: "user" }), "refresh-token");
  });

  it("leaves freely while nothing was typed", async () => {
    const { router } = renderCreatePage();
    await screen.findByLabelText(/Company name/);
    await router.navigate("/settings");
    expect(await screen.findByText("Settings page")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers to save the job as a draft, then leaves to where HR was going", async () => {
    vi.mocked(jobsService.createJobDraft).mockResolvedValue(
      savedDraft({ company_name: "Acme", position: "Marketolog" }),
    );
    const { router } = renderCreatePage();
    await typeCompanyAndPosition();

    void router.navigate("/settings");
    const dialog = await screen.findByRole("dialog", { name: "Save this job as a draft?" });
    expect(screen.queryByText("Settings page")).toBeNull();

    fireEvent.click(within(dialog).getByRole("button", { name: "Save as draft" }));

    expect(await screen.findByText("Settings page")).toBeTruthy();
    expect(jobsService.createJobDraft).toHaveBeenCalledTimes(1);
    expect(vi.mocked(jobsService.createJobDraft).mock.calls[0][0]).toMatchObject({
      step: "input",
      form_language: "en",
      company_name: "Acme",
      position: "Marketolog",
      review: null,
      form_fields: [],
    });
  });

  it("leaves without saving when HR says so", async () => {
    const { router } = renderCreatePage();
    await typeCompanyAndPosition();

    void router.navigate("/settings");
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Leave without saving" }));

    expect(await screen.findByText("Settings page")).toBeTruthy();
    expect(jobsService.createJobDraft).not.toHaveBeenCalled();
  });

  it("stays on the page with everything typed", async () => {
    const { router } = renderCreatePage();
    await typeCompanyAndPosition();

    void router.navigate("/jobs");
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Stay on page" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect((screen.getByLabelText(/Company name/) as HTMLInputElement).value).toBe("Acme");
    expect(router.state.location.pathname).toBe("/jobs/create");
  });

  it("stays when saving the draft fails, so nothing is lost", async () => {
    vi.mocked(jobsService.createJobDraft).mockRejectedValue(new ApiError(500, "boom"));
    const { router } = renderCreatePage();
    await typeCompanyAndPosition();

    void router.navigate("/settings");
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Save as draft" }));

    await waitFor(() => expect(jobsService.createJobDraft).toHaveBeenCalled());
    // Saving finished (the button reads "Save as draft" again) and HR is still here.
    expect(await within(dialog).findByRole("button", { name: "Save as draft" })).toBeTruthy();
    expect(router.state.location.pathname).toBe("/jobs/create");
    expect(screen.queryByText("Settings page")).toBeNull();
  });

  it("offers the draft when the AI is not set up and HR opens the AI settings", async () => {
    vi.mocked(jobsService.analyzeVacancy).mockRejectedValue(
      new ApiError(503, "Set up an AI provider first."),
    );
    vi.mocked(jobsService.createJobDraft).mockResolvedValue(
      savedDraft({ company_name: "Acme", position: "Marketolog" }),
    );
    renderCreatePage();
    await typeCompanyAndPosition();
    fireEvent.click(screen.getByRole("button", { name: "Analyse with AI" }));

    fireEvent.click(await screen.findByRole("link", { name: "AI provider settings" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Save as draft" }));

    expect(await screen.findByText("Settings page")).toBeTruthy();
    expect(vi.mocked(jobsService.createJobDraft).mock.calls[0][0]).toMatchObject({
      step: "input",
      company_name: "Acme",
    });
  });

  it("does not hold the navigation once the session has ended", async () => {
    const { router } = renderCreatePage();
    await typeCompanyAndPosition();

    clearToken();
    await router.navigate("/jobs");
    expect(await screen.findByText("Jobs page")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("saves a draft from the form's own button and opens the Jobs page", async () => {
    vi.mocked(jobsService.createJobDraft).mockResolvedValue(savedDraft({ company_name: "Acme" }));
    renderCreatePage();
    await typeCompanyAndPosition();

    fireEvent.click(screen.getByRole("button", { name: "Save as draft" }));

    expect(await screen.findByText("Jobs page")).toBeTruthy();
    expect(jobsService.createJobDraft).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("JobCreatePage: resuming a draft", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    saveTokens(fakeJwt({ role: "user" }), "refresh-token");
  });

  const reviewDraft = savedDraft({
    step: "review",
    form_language: "ru",
    company_name: "Acme",
    position: "Marketolog",
    review: {
      company_name: "Acme Corp",
      position: "Senior Marketolog",
      description: "Lead campaigns.",
      required_skills: "SEO, SMM",
      required_experience: "3+ years",
      manual_entry: true,
    },
    form_fields: [
      {
        id: "fld_1a2b3c4d",
        key: "full_name",
        label: "Полное имя",
        type: "text",
        required: true,
        description: "",
        options: [],
        order: 0,
      },
    ],
  });

  it("opens the draft on the step it was saved on", async () => {
    vi.mocked(jobsService.fetchJobDraft).mockResolvedValue(reviewDraft);
    renderCreatePage("/jobs/create?draft=5");

    expect(await screen.findByDisplayValue("Senior Marketolog")).toBeTruthy();
    expect(screen.getByDisplayValue("Acme Corp")).toBeTruthy();
    expect(screen.getByText("Полное имя")).toBeTruthy();
    expect(jobsService.fetchJobDraft).toHaveBeenCalledWith(5);
  });

  it("leaves an untouched draft without asking", async () => {
    vi.mocked(jobsService.fetchJobDraft).mockResolvedValue(reviewDraft);
    const { router } = renderCreatePage("/jobs/create?draft=5");
    await screen.findByDisplayValue("Senior Marketolog");

    await router.navigate("/jobs");
    expect(await screen.findByText("Jobs page")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("saves changes into the same draft", async () => {
    vi.mocked(jobsService.fetchJobDraft).mockResolvedValue(reviewDraft);
    vi.mocked(jobsService.updateJobDraft).mockResolvedValue(reviewDraft);
    const { router } = renderCreatePage("/jobs/create?draft=5");
    fireEvent.change(await screen.findByDisplayValue("Senior Marketolog"), {
      target: { value: "Lead Marketolog" },
    });

    void router.navigate("/jobs");
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/This draft has unsaved changes/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Save as draft" }));

    expect(await screen.findByText("Jobs page")).toBeTruthy();
    expect(jobsService.createJobDraft).not.toHaveBeenCalled();
    const [id, data] = vi.mocked(jobsService.updateJobDraft).mock.calls[0];
    expect(id).toBe(5);
    expect(data.step).toBe("review");
    expect(data.review).toMatchObject({ position: "Lead Marketolog", manual_entry: true });
    expect(data.form_fields).toHaveLength(1);
  });

  it("creates the job from the draft and tells the backend which draft it was", async () => {
    vi.mocked(jobsService.fetchJobDraft).mockResolvedValue(reviewDraft);
    vi.mocked(jobsService.createJob).mockResolvedValue({
      id: 9,
      application_form: { public_token: "tok" },
    } as Awaited<ReturnType<typeof jobsService.createJob>>);
    renderCreatePage("/jobs/create?draft=5");
    await screen.findByDisplayValue("Senior Marketolog");

    fireEvent.click(screen.getByRole("button", { name: /Create Job/ }));

    await waitFor(() => expect(jobsService.createJob).toHaveBeenCalled());
    const payload = vi.mocked(jobsService.createJob).mock.calls[0][0];
    expect(payload).toMatchObject({ position: "Senior Marketolog", draft_id: 5 });
    expect(payload.application_form?.language).toBe("ru");
  });

  it("starts a fresh job when the draft cannot be opened", async () => {
    vi.mocked(jobsService.fetchJobDraft).mockRejectedValue(new ApiError(404, "Draft not found"));
    const { router } = renderCreatePage("/jobs/create?draft=77");

    expect(((await screen.findByLabelText(/Company name/)) as HTMLInputElement).value).toBe("");
    await waitFor(() => expect(router.state.location.search).toBe(""));
  });

  it("saves as a new draft when the old one was deleted meanwhile", async () => {
    const inputDraft = savedDraft({ company_name: "Acme", position: "Marketolog" });
    vi.mocked(jobsService.fetchJobDraft).mockResolvedValue(inputDraft);
    vi.mocked(jobsService.updateJobDraft).mockRejectedValue(new ApiError(404, "Draft not found"));
    vi.mocked(jobsService.createJobDraft).mockResolvedValue(savedDraft({ position: "Marketing lead" }, 6));
    renderCreatePage("/jobs/create?draft=5");
    fireEvent.change(await screen.findByDisplayValue("Marketolog"), {
      target: { value: "Marketing lead" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save as draft" }));

    expect(await screen.findByText("Jobs page")).toBeTruthy();
    expect(jobsService.updateJobDraft).toHaveBeenCalledWith(5, expect.anything());
    expect(vi.mocked(jobsService.createJobDraft).mock.calls[0][0].position).toBe("Marketing lead");
  });
});
