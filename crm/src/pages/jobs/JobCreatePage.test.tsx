import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import JobCreatePage from "./JobCreatePage";
import { renderWithProviders } from "../../test/utils";

vi.mock("../../services/jobsService", () => ({
  analyzeVacancy: vi.fn(),
  createJob: vi.fn(),
  publishApplicationForm: vi.fn(),
}));

import * as jobsService from "../../services/jobsService";

const analysis = {
  company_name: "Acme",
  position: "Marketolog",
  description: "",
  required_skills: "",
  required_experience: "",
  application_fields: null,
};

async function fillBasics() {
  fireEvent.change(await screen.findByLabelText(/Company name/), { target: { value: "Acme" } });
  fireEvent.change(screen.getByLabelText(/^Position/), { target: { value: "Marketolog" } });
}

describe("JobCreatePage: application form language", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("asks for the form language, starting at the interface language", async () => {
    renderWithProviders(<JobCreatePage />, { path: "/jobs/create" });
    expect(await screen.findByText(/Which language should candidates see/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "English", pressed: true })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Русский", pressed: false })).toBeTruthy();
  });

  it("sends the chosen language to the AI and starts the form in it", async () => {
    vi.mocked(jobsService.analyzeVacancy).mockResolvedValue(analysis);
    renderWithProviders(<JobCreatePage />, { path: "/jobs/create" });
    await fillBasics();

    fireEvent.click(screen.getByRole("button", { name: "Русский" }));
    fireEvent.click(screen.getByRole("button", { name: "Analyse with AI" }));

    await waitFor(() =>
      expect(jobsService.analyzeVacancy).toHaveBeenCalledWith(expect.stringContaining("Acme"), "ru"),
    );
    // No usable AI questions: the starter set comes in the chosen language.
    expect(await screen.findByText("Полное имя")).toBeTruthy();
    expect(screen.getByText("Электронная почта")).toBeTruthy();
  });

  it("stores the language with the form when the job is created", async () => {
    vi.mocked(jobsService.analyzeVacancy).mockResolvedValue(analysis);
    vi.mocked(jobsService.createJob).mockResolvedValue({
      id: 7,
      application_form: { public_token: "tok" },
    } as Awaited<ReturnType<typeof jobsService.createJob>>);
    renderWithProviders(<JobCreatePage />, { path: "/jobs/create" });
    await fillBasics();

    fireEvent.click(screen.getByRole("button", { name: "O'zbekcha" }));
    fireEvent.click(screen.getByRole("button", { name: "Continue without AI" }));
    expect(await screen.findByText("To'liq ism")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Create Job/ }));

    await waitFor(() => expect(jobsService.createJob).toHaveBeenCalled());
    const payload = vi.mocked(jobsService.createJob).mock.calls[0][0];
    expect(payload.application_form?.language).toBe("uz");
    expect(payload.application_form?.fields[0]).toMatchObject({ key: "full_name", label: "To'liq ism" });
    expect(jobsService.analyzeVacancy).not.toHaveBeenCalled();
  });
});
