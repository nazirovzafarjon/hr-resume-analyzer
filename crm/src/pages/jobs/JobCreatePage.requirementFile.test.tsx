import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import JobCreatePage from "./JobCreatePage";
import { renderInDataRouter } from "../../test/utils";
import { ApiError } from "../../utils/apiError";

vi.mock("../../services/jobsService", () => ({
  analyzeVacancy: vi.fn(),
  createJob: vi.fn(),
  publishApplicationForm: vi.fn(),
  readRequirementFile: vi.fn(),
}));

import * as jobsService from "../../services/jobsService";

const analysis = {
  company_name: "Acme",
  position: "Developer",
  description: "",
  required_skills: "",
  required_experience: "",
  application_fields: null,
};

function read(text: string, extra: Partial<jobsService.RequirementFileText> = {}): jobsService.RequirementFileText {
  return { text, file_name: "x", kind: "pdf", ocr: false, pages: 1, pages_read: 1, truncated: false, ...extra };
}

async function pick(file: File) {
  renderInDataRouter(<JobCreatePage />, { path: "/jobs/create" });
  fireEvent.change(await screen.findByLabelText(/Company name/), { target: { value: "Acme" } });
  fireEvent.change(screen.getByLabelText(/^Position/), { target: { value: "Developer" } });
  fireEvent.change(screen.getByTestId("requirement-file-input"), { target: { files: [file] } });
}

const pdf = () => new File(["%PDF-1.7"], "vacancy.pdf", { type: "application/pdf" });

describe("JobCreatePage: requirement file", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("reads a PDF on the server and lets HR edit the text before the AI sees it", async () => {
    vi.mocked(jobsService.readRequirementFile).mockResolvedValue(read("Python, Django, 3 years"));
    vi.mocked(jobsService.analyzeVacancy).mockResolvedValue(analysis);
    await pick(pdf());

    const text = await screen.findByLabelText("Text from the file");
    expect((text as HTMLTextAreaElement).value).toBe("Python, Django, 3 years");
    expect(jobsService.readRequirementFile).toHaveBeenCalledWith(expect.any(File));

    fireEvent.change(text, { target: { value: "Python, Django, 5 years" } });
    fireEvent.click(screen.getByRole("button", { name: "Analyse with AI" }));
    await waitFor(() => expect(jobsService.analyzeVacancy).toHaveBeenCalled());
    const content = vi.mocked(jobsService.analyzeVacancy).mock.calls[0][0];
    expect(content).toContain("Requirement file (vacancy.pdf):\nPython, Django, 5 years");
  });

  it("asks HR to check text recognised in a photo and says when pages were skipped", async () => {
    vi.mocked(jobsService.readRequirementFile).mockResolvedValue(
      read("Talablar: Python", { kind: "png", ocr: true, pages: 9, pages_read: 5, truncated: true }),
    );
    await pick(new File(["png"], "photo.png", { type: "image/png" }));

    expect(await screen.findByText(/recognised from an image or a scan/)).toBeTruthy();
    expect(screen.getByText(/Only the first 5 of 9 pages were read/)).toBeTruthy();
    expect(screen.getByText(/only its beginning is used/)).toBeTruthy();
  });

  it("waits for the text before the analysis can start", async () => {
    let finish: (value: jobsService.RequirementFileText) => void = () => {};
    vi.mocked(jobsService.readRequirementFile).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    await pick(new File(["jpg"], "scan.jpg", { type: "image/jpeg" }));

    expect(await screen.findByText(/Recognising the text in the image/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Analyse with AI" })).toHaveProperty("disabled", true);

    finish(read("Ready"));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Analyse with AI" })).toHaveProperty("disabled", false),
    );
  });

  it("explains a server refusal in the interface language and drops the file", async () => {
    vi.mocked(jobsService.readRequirementFile).mockRejectedValue(
      new ApiError(422, "No text was found in this file.", "no_text"),
    );
    await pick(pdf());

    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "No text was found in this file. If it is a photo, make sure the text is sharp and well lit.",
    );
    expect(screen.queryByText("vacancy.pdf")).toBeNull();
    expect(screen.queryByLabelText("Text from the file")).toBeNull();
  });

  it("refuses an old .doc file without uploading it", async () => {
    await pick(new File(["doc"], "old.doc", { type: "application/msword" }));

    expect((await screen.findByRole("alert")).textContent).toMatch(/Save it as \.docx or PDF/);
    expect(jobsService.readRequirementFile).not.toHaveBeenCalled();
  });

  it("keeps only the latest file when HR picks another one mid-read", async () => {
    let first: (value: jobsService.RequirementFileText) => void = () => {};
    vi.mocked(jobsService.readRequirementFile)
      .mockReturnValueOnce(new Promise((resolve) => (first = resolve)))
      .mockResolvedValueOnce(read("Second file"));
    await pick(pdf());
    fireEvent.click(await screen.findByRole("button", { name: "Remove attached file" }));
    fireEvent.change(screen.getByTestId("requirement-file-input"), {
      target: { files: [new File(["x"], "second.txt", { type: "text/plain" })] },
    });

    expect(((await screen.findByLabelText("Text from the file")) as HTMLTextAreaElement).value).toBe("Second file");
    first(read("First file"));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect((screen.getByLabelText("Text from the file") as HTMLTextAreaElement).value).toBe("Second file");
  });
});
