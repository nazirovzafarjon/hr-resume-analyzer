import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import ApplyPage from "./ApplyPage";
import { renderWithProviders } from "../../test/utils";
import type { PublicApplication } from "../../types/applicationForm";

vi.mock("../../services/publicService", () => ({
  getPublicApplication: vi.fn(),
  submitPublicApplication: vi.fn(),
}));

import * as publicService from "../../services/publicService";

const STORAGE_KEY = "resume-analyzer-language";

function application(language: PublicApplication["language"]): PublicApplication {
  return {
    job: {
      company_name: "Acme",
      position: "Маркетолог",
      description: "",
      required_skills: "",
      required_experience: "",
    },
    fields: [
      {
        id: "fld_1",
        key: "full_name",
        label: "Полное имя",
        type: "text",
        required: true,
        description: "",
        options: [],
        order: 0,
      },
    ],
    language,
  };
}

function renderApply() {
  renderWithProviders(<ApplyPage />, { path: "/apply/tok", pattern: "/apply/:token" });
}

describe("ApplyPage: page language", () => {
  afterEach(() => {
    document.documentElement.lang = "";
  });

  it("opens in the form's language without remembering it as the visitor's choice", async () => {
    vi.mocked(publicService.getPublicApplication).mockResolvedValue(application("ru"));
    renderApply();

    await screen.findByText("Полное имя");
    await waitFor(() => expect(document.documentElement.lang).toBe("ru"));
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("keeps a language the visitor picked themselves", async () => {
    localStorage.setItem(STORAGE_KEY, "uz");
    vi.mocked(publicService.getPublicApplication).mockResolvedValue(application("ru"));
    renderApply();

    await screen.findByText("Полное имя");
    expect(document.documentElement.lang).toBe("uz");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("uz");
  });

  it("follows the visitor's language for forms without one", async () => {
    vi.mocked(publicService.getPublicApplication).mockResolvedValue(application(null));
    renderApply();

    await screen.findByText("Полное имя");
    expect(document.documentElement.lang).toBe("en");
  });
});

describe("ApplyPage: consent", () => {
  it("sends nothing until the applicant agrees to the data processing", async () => {
    vi.mocked(publicService.getPublicApplication).mockResolvedValue(application("en"));
    vi.mocked(publicService.submitPublicApplication).mockResolvedValue(undefined as never);
    renderApply();

    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "Alex" } });
    const submit = screen.getByRole("button", { name: "Submit Application" });
    fireEvent.click(submit);
    await screen.findByText(/confirm that you agree/);
    expect(publicService.submitPublicApplication).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(submit);
    await waitFor(() => expect(publicService.submitPublicApplication).toHaveBeenCalledTimes(1));
  });
});
