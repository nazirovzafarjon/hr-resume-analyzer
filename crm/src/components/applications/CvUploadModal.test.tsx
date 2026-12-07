import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import CvUploadModal from "./CvUploadModal";
import { CV_MAX_BYTES, canNotifyCandidate, cvFileProblem } from "../../utils/cvUpload";
import ApplicationSourceBadges from "./ApplicationSourceBadges";
import {
  createApplicationFromCv,
  parseCv,
  type CvDraft,
} from "../../services/applicationsService";
import { ApiError } from "../../utils/apiError";
import { renderWithProviders } from "../../test/utils";
import type { CandidateDetail, CandidateNotificationStatus } from "../../types/candidate";
import type { JobInput } from "../../types/job";

vi.mock("../../services/applicationsService", () => ({
  parseCv: vi.fn(),
  createApplicationFromCv: vi.fn(),
}));

const parse = vi.mocked(parseCv);
const confirm = vi.mocked(createApplicationFromCv);

const JOBS = [
  { id: 3, company_name: "Acme", position: "Backend developer" },
  { id: 4, company_name: "Acme", position: "Data engineer" },
] as JobInput[];

const DRAFT: CvDraft = {
  draft_token: "signed.draft.token",
  expires_at: "2026-12-07T15:00:00Z",
  job_id: 3,
  file_name: "cv.pdf",
  text_available: true,
  ai_status: "completed",
  quota_charged: true,
  name: "Aziz Karimov",
  email: "aziz@example.com",
  phone: "+998 90 123 45 67",
  years_of_experience: 5.5,
  unsure_fields: ["years_of_experience"],
  email_status: "ok",
  email_options: ["aziz@example.com", "aziz.k@mail.uz"],
  phone_options: ["+998 90 123 45 67"],
  duplicates: [],
};

function renderModal({ preselect = true, onSaved = vi.fn() } = {}) {
  renderWithProviders(
    <CvUploadModal onClose={vi.fn()} jobs={JOBS} defaultJobId={preselect ? 3 : undefined} onSaved={onSaved} />,
  );
  return onSaved;
}

const pdf = (name = "cv.pdf", size = 10) => new File(["x".repeat(size)], name, { type: "application/pdf" });
const fileInput = () => screen.getByLabelText(/Drop the CV here|\.pdf$|\.txt$|\.exe$/) as HTMLInputElement;
const readButton = () => screen.getByRole("button", { name: "Read CV" }) as HTMLButtonElement;

async function readDraft(draft: CvDraft = DRAFT) {
  parse.mockResolvedValue(draft);
  fireEvent.change(fileInput(), { target: { files: [pdf()] } });
  fireEvent.click(readButton());
  await screen.findByText("Check the draft");
}

describe("CvUploadModal", () => {
  beforeEach(() => {
    parse.mockReset();
    confirm.mockReset();
  });

  it("reads the CV for the chosen vacancy and shows the draft", async () => {
    renderModal();
    expect(readButton().disabled).toBe(true);

    await readDraft();

    expect(parse).toHaveBeenCalledWith(3, expect.any(File));
    expect((screen.getByLabelText(/Full name/) as HTMLInputElement).value).toBe("Aziz Karimov");
    expect((screen.getByLabelText("Email") as HTMLInputElement).value).toBe("aziz@example.com");
    expect(screen.getByText("AI read the CV. 0.5 of a free CV check was used.")).toBeTruthy();
    expect(screen.getByText(/Also in the CV: aziz.k@mail.uz/)).toBeTruthy();
    const notifyBox = screen.getByLabelText("Email the candidate") as HTMLInputElement;
    expect(notifyBox.checked).toBe(true);
    expect(screen.getByText(/the candidate gets an email that their CV is being reviewed/)).toBeTruthy();
    // Only the field the server was unsure about is highlighted.
    const years = screen.getByLabelText(/Years of experience/) as HTMLInputElement;
    expect(years.className).toContain("field-input--unsure");
    expect((screen.getByLabelText(/Full name/) as HTMLInputElement).className).not.toContain("unsure");
  });

  it("saves the values HR edited", async () => {
    const saved = { id: 42 } as CandidateDetail;
    confirm.mockResolvedValue(saved);
    const onSaved = renderModal();
    await readDraft();

    fireEvent.change(screen.getByLabelText(/Full name/), { target: { value: "  Aziz Karimov Jr " } });
    fireEvent.change(screen.getByLabelText(/Years of experience/), { target: { value: "6,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save application" }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
    expect(confirm).toHaveBeenCalledWith({
      job_id: 3,
      draft_token: "signed.draft.token",
      name: "Aziz Karimov Jr",
      email: "aziz@example.com",
      phone: "+998 90 123 45 67",
      years_of_experience: 6.5,
      notify_candidate: true,
    });
  });

  it("lets HR save without emailing the candidate", async () => {
    confirm.mockResolvedValue({ id: 42 } as CandidateDetail);
    renderModal();
    await readDraft();

    fireEvent.click(screen.getByLabelText("Email the candidate"));
    expect(screen.getByText(/You can send the email later/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save application" }));

    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(confirm.mock.calls[0][0].notify_candidate).toBe(false);
  });

  it("cannot email a candidate without an address", async () => {
    renderModal();
    await readDraft({ ...DRAFT, email: "", email_status: "missing", email_options: [] });

    const notifyBox = screen.getByLabelText("Email the candidate") as HTMLInputElement;
    expect(notifyBox.disabled).toBe(true);
    expect(notifyBox.checked).toBe(false);
    expect(screen.getByText("No email, so the candidate cannot be told.")).toBeTruthy();
  });

  it("needs a name and a sensible number of years", async () => {
    renderModal();
    await readDraft();

    fireEvent.change(screen.getByLabelText(/Full name/), { target: { value: " " } });
    fireEvent.change(screen.getByLabelText(/Years of experience/), { target: { value: "99" } });
    fireEvent.click(screen.getByRole("button", { name: "Save application" }));

    expect(await screen.findByText("Enter the candidate's name.")).toBeTruthy();
    expect(screen.getByText("Enter a number from 0 to 60.")).toBeTruthy();
    expect(confirm).not.toHaveBeenCalled();
  });

  it("explains a draft AI could not fill and warns about duplicates", async () => {
    renderModal();
    await readDraft({
      ...DRAFT,
      ai_status: "limit_reached",
      quota_charged: false,
      name: "",
      email: "",
      email_status: "missing",
      email_options: [],
      unsure_fields: ["name", "email", "years_of_experience"],
      duplicates: [
        {
          application_id: 9,
          job_id: 3,
          position: "Backend developer",
          company_name: "Acme",
          submitted_at: "2026-11-20T10:00:00Z",
          same_job: true,
        },
        {
          application_id: 10,
          job_id: 4,
          position: "Data engineer",
          company_name: "Acme",
          submitted_at: "2026-11-21T10:00:00Z",
          same_job: false,
        },
      ],
    });

    expect(screen.getByText(/free AI checks are used up/)).toBeTruthy();
    expect(screen.getByText(/No email was found in the CV/)).toBeTruthy();
    expect(screen.getByText(/already applied to this vacancy/)).toBeTruthy();
    expect(screen.getByText(/also applied to Data engineer \(Acme\)/)).toBeTruthy();
    const links = screen.getAllByRole("link", { name: "Open" }) as HTMLAnchorElement[];
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/applications/9", "/applications/10"]);
    expect(links[0].rel).toContain("noopener");
  });

  it("refuses unsupported files before uploading", () => {
    renderModal();
    fireEvent.change(fileInput(), { target: { files: [new File(["MZ"], "setup.exe")] } });

    expect(screen.getByText("Only PDF, DOCX, DOC or TXT files.")).toBeTruthy();
    expect(readButton().disabled).toBe(true);
    expect(parse).not.toHaveBeenCalled();
  });

  it("asks for a vacancy when none is preselected", () => {
    renderModal({ preselect: false });
    fireEvent.change(fileInput(), { target: { files: [pdf()] } });
    expect(readButton().disabled).toBe(true);

    fireEvent.change(screen.getByLabelText(/Vacancy/), { target: { value: "4" } });
    expect(readButton().disabled).toBe(false);
  });

  it("starts again from the file when the draft expired", async () => {
    confirm.mockRejectedValue(new ApiError(410, "This CV upload has expired or was already saved."));
    renderModal();
    await readDraft();

    fireEvent.click(screen.getByRole("button", { name: "Save application" }));

    expect(await screen.findByText("This CV upload has expired or was already saved.")).toBeTruthy();
    expect(screen.getByText("Upload a candidate's CV")).toBeTruthy();
    expect(readButton().disabled).toBe(true);
  });
});

describe("canNotifyCandidate", () => {
  const base = { source: "hr_upload" as const, email: "a@example.com" };
  const info = (status: CandidateNotificationStatus) => ({ email: "a@example.com", language: "uz", status });

  it("allows a first email and a retry after a failure or skip", () => {
    expect(canNotifyCandidate({ ...base, candidate_notification: null })).toBe(true);
    expect(canNotifyCandidate({ ...base, candidate_notification: info("failed") })).toBe(true);
    expect(canNotifyCandidate({ ...base, candidate_notification: info("skipped") })).toBe(true);
  });

  it("never emails twice, against a refusal, or without an address", () => {
    for (const status of ["queued", "sent", "delivered", "bounced", "not_me", "opted_out"] as const) {
      expect(canNotifyCandidate({ ...base, candidate_notification: info(status) })).toBe(false);
    }
    expect(canNotifyCandidate({ ...base, email: " " })).toBe(false);
    expect(canNotifyCandidate({ source: "form", email: "a@example.com" })).toBe(false);
  });
});

describe("cvFileProblem", () => {
  it("checks type and size", () => {
    expect(cvFileProblem(pdf("CV.PDF"))).toBeNull();
    expect(cvFileProblem(pdf("cv.docx"))).toBeNull();
    expect(cvFileProblem(pdf("cv.png"))).toBe("fileType");
    expect(cvFileProblem({ name: "cv.pdf", size: CV_MAX_BYTES + 1 } as File)).toBe("fileSize");
  });
});

describe("ApplicationSourceBadges", () => {
  it("marks HR uploads the candidate was not told about", () => {
    renderWithProviders(<ApplicationSourceBadges source="hr_upload" candidate_notified_at={null} />);
    expect(screen.getByText("Uploaded by HR")).toBeTruthy();
    expect(screen.getByText("Candidate not notified")).toBeTruthy();
  });

  it("shows what happened to the candidate email", () => {
    const notification = { email: "a@example.com", language: "uz" };
    const { unmount } = renderWithProviders(
      <ApplicationSourceBadges
        source="hr_upload"
        candidate_notified_at="2026-12-07T10:00:00Z"
        candidate_notification={{ ...notification, status: "delivered" }}
      />,
    );
    expect(screen.getByText("Email delivered")).toBeTruthy();
    expect(screen.queryByText("Candidate not notified")).toBeNull();
    unmount();

    renderWithProviders(
      <ApplicationSourceBadges
        source="hr_upload"
        candidate_notification={{ ...notification, status: "skipped", reason: "daily_limit" }}
      />,
    );
    const badge = screen.getByText("Email not sent");
    expect(badge.closest("[title]")?.getAttribute("title")).toBe(
      "Today's limit of candidate emails is used up. Try again tomorrow.",
    );
  });

  it("tells HR when the address was wrong", () => {
    renderWithProviders(
      <ApplicationSourceBadges
        source="hr_upload"
        candidate_notification={{ email: "a@example.com", language: "uz", status: "not_me" }}
      />,
    );
    expect(screen.getByText("Candidate: not me")).toBeTruthy();
  });

  it("drops the warning once the candidate was notified", () => {
    renderWithProviders(<ApplicationSourceBadges source="hr_upload" candidate_notified_at="2026-12-07T10:00:00Z" />);
    expect(screen.getByText("Uploaded by HR")).toBeTruthy();
    expect(screen.queryByText("Candidate not notified")).toBeNull();
  });

  it("shows nothing for form applications", () => {
    renderWithProviders(<ApplicationSourceBadges source="form" />);
    expect(screen.queryByText("Uploaded by HR")).toBeNull();
    expect(screen.queryByText("Candidate not notified")).toBeNull();
  });
});
