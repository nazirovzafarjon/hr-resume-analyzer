import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

vi.mock("../../services/candidateEmailService", () => ({
  trackApplication: vi.fn(),
  optOutOfCandidateEmails: vi.fn(),
  claimTrackedApplication: vi.fn(),
}));
// A stored candidate session loads its profile; keep that off the network.
vi.mock("../../services/candidatePortalService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/candidatePortalService")>()),
  fetchCandidateProfile: vi.fn(() => new Promise(() => {})),
}));

import {
  claimTrackedApplication,
  optOutOfCandidateEmails,
  trackApplication,
  type TrackedApplication,
} from "../../services/candidateEmailService";
import CandidateTrackPage from "./CandidateTrackPage";
import CandidateEmailSettingsPage from "./CandidateEmailSettingsPage";
import { saveCandidateTokens } from "../../auth/tokenStorage";
import { ApiError } from "../../utils/apiError";
import { renderWithProviders } from "../../test/utils";

const track = vi.mocked(trackApplication);
const optOut = vi.mocked(optOutOfCandidateEmails);
const claim = vi.mocked(claimTrackedApplication);

const TOKEN = "signed.track.token-for-tests";
const TRACKED: TrackedApplication = {
  position: "Backend developer",
  company_name: "Acme",
  status: "hr_review",
  submitted_at: "2026-12-07T10:00:00Z",
  language: "en",
  emails_stopped: false,
  linked: false,
};

function renderTrack(search = `?token=${TOKEN}&lang=en`) {
  return renderWithProviders(<CandidateTrackPage />, {
    path: `/candidate/track${search}`,
    routes: [{ path: "/candidate/applications/:id", element: <p>Portal application</p> }],
  });
}

describe("CandidateTrackPage", () => {
  beforeEach(() => {
    track.mockReset();
    claim.mockReset();
    localStorage.clear();
  });

  it("shows the application and offers sign-up with a way back", async () => {
    track.mockResolvedValue(TRACKED);
    renderTrack();

    expect(await screen.findByText("Backend developer")).toBeTruthy();
    expect(track).toHaveBeenCalledWith(TOKEN);
    expect(screen.getByText("Acme")).toBeTruthy();
    const register = screen.getByRole("link", { name: "Sign up" }) as HTMLAnchorElement;
    expect(decodeURIComponent(register.getAttribute("href") ?? "")).toBe(
      `/candidate/register?next=/candidate/track?token=${TOKEN}&lang=en`,
    );
    expect(screen.queryByRole("button", { name: "Add to my account" })).toBeNull();
  });

  it("shows the interviews ahead with a safe link to join", async () => {
    track.mockResolvedValue({
      ...TRACKED,
      status: "interview_scheduled",
      interviews: [
        { scheduled_at: "2026-12-20T09:30:00Z", duration_minutes: 45, meeting_link: "https://meet.example.com/abc" },
        { scheduled_at: "2026-12-22T09:30:00Z", duration_minutes: 30, meeting_link: null },
      ],
    });
    renderTrack();

    const join = (await screen.findByRole("link", { name: /Join/ })) as HTMLAnchorElement;
    expect(join.getAttribute("href")).toBe("https://meet.example.com/abc");
    expect(join.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getAllByText("Interview")).toHaveLength(2);
    expect(screen.getByText(/Dec 20, 2026/)).toBeTruthy();
  });

  it("hides a hidden company and says when emails were stopped", async () => {
    track.mockResolvedValue({ ...TRACKED, company_name: null, emails_stopped: true });
    renderTrack();

    expect(await screen.findByText("Not shown")).toBeTruthy();
    expect(screen.getByText("We won't send more emails to this address.")).toBeTruthy();
  });

  it("explains an expired link", async () => {
    track.mockRejectedValue(new ApiError(410, "This link is no longer valid."));
    renderTrack();
    expect(await screen.findByText("This link has expired or is not valid.")).toBeTruthy();
  });

  it("lets a signed-in candidate add it to their account", async () => {
    saveCandidateTokens("candidate-access", "candidate-refresh");
    track.mockResolvedValue(TRACKED);
    claim.mockResolvedValue({ application_id: 7 });
    renderTrack();

    fireEvent.click(await screen.findByRole("button", { name: "Add to my account" }));

    await waitFor(() => expect(claim).toHaveBeenCalledWith(TOKEN));
    expect(await screen.findByText("Portal application")).toBeTruthy();
  });

  it("shows why a claim was refused", async () => {
    saveCandidateTokens("candidate-access", "candidate-refresh");
    track.mockResolvedValue(TRACKED);
    claim.mockRejectedValue(new ApiError(403, "This application was sent to another email address."));
    renderTrack();

    fireEvent.click(await screen.findByRole("button", { name: "Add to my account" }));

    expect(await screen.findByText("This application was sent to another email address.")).toBeTruthy();
  });
});

describe("CandidateEmailSettingsPage", () => {
  beforeEach(() => {
    optOut.mockReset();
    localStorage.clear();
  });

  function renderSettings() {
    renderWithProviders(<CandidateEmailSettingsPage />, {
      path: `/candidate/email-settings?token=${TOKEN}&lang=en`,
    });
  }

  it("does nothing until the candidate chooses", () => {
    renderSettings();
    expect(optOut).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "This is not me" })).toBeTruthy();
  });

  it("records 'not me'", async () => {
    optOut.mockResolvedValue({ status: "not_me" });
    renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "This is not me" }));

    expect(await screen.findByText(/flagged it for HR to fix/)).toBeTruthy();
    expect(optOut).toHaveBeenCalledWith(TOKEN, "not_me");
  });

  it("stops the emails", async () => {
    optOut.mockResolvedValue({ status: "opted_out" });
    renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "Stop these emails" }));

    expect(await screen.findByText("Done, these emails won't come anymore.")).toBeTruthy();
    expect(optOut).toHaveBeenCalledWith(TOKEN, "unsubscribe");
  });

  it("explains an invalid link", async () => {
    optOut.mockRejectedValue(new ApiError(410, "gone"));
    renderSettings();

    fireEvent.click(screen.getByRole("button", { name: "Stop these emails" }));

    expect(await screen.findByText("This link has expired or is not valid.")).toBeTruthy();
  });
});
