/**
 * Links in the emails a candidate gets about their application.
 *
 * The signed token from the link is the only credential and travels in the
 * request body. Every bad or expired token answers 410.
 */
import { apiRequest } from "./apiClient";
import type { CandidateStatus } from "../types/candidatePortal";
import type { Language } from "../contexts/LanguageContext";

/** An interview that is still ahead. */
export type TrackedInterview = {
  scheduled_at: string;
  duration_minutes: number;
  meeting_link: string | null;
};

export type TrackedApplication = {
  position: string;
  /** null when the vacancy hides the company name. */
  company_name: string | null;
  status: CandidateStatus;
  submitted_at: string;
  /** Language of the email. */
  language: Language;
  /** The address asked for no more of these emails. */
  emails_stopped: boolean;
  /** Already linked to a YolLab account. */
  linked: boolean;
  /** Soonest first. */
  interviews?: TrackedInterview[];
};

export type OptOutReason = "not_me" | "unsubscribe";

/** POST /api/public/candidate-email/track (no session). */
export function trackApplication(token: string): Promise<TrackedApplication> {
  return apiRequest<TrackedApplication>("/public/candidate-email/track", {
    method: "POST",
    body: { token },
  });
}

/** POST /api/public/candidate-email/opt-out (no session). */
export function optOutOfCandidateEmails(
  token: string,
  reason: OptOutReason,
): Promise<{ status: "not_me" | "opted_out" }> {
  return apiRequest("/public/candidate-email/opt-out", { method: "POST", body: { token, reason } });
}

/** POST /api/candidate/applications/claim — link it to the signed-in candidate. */
export function claimTrackedApplication(token: string): Promise<{ application_id: number }> {
  return apiRequest("/candidate/applications/claim", {
    method: "POST",
    body: { token },
    auth: true,
    session: "candidate",
  });
}
