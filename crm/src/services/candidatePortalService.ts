/**
 * Candidate Portal API calls (`/api/candidate/*`).
 *
 * Every protected call uses the candidate session of the shared API client
 * (`session: "candidate"`): separate tokens, refresh endpoint and sign-out
 * event from the HR workspace.
 */
import {
  forgetRegistrationKey,
  getRegistrationKey,
  rememberRegistrationKey,
} from "../auth/registrationKey";
import { apiRequest } from "./apiClient";
import type {
  CandidateApplicationDetail,
  CandidateApplicationSummary,
  CandidateAuthResult,
  CandidateDashboard,
  CandidateInterview,
  CandidateProfile,
  CandidateTokens,
} from "../types/candidatePortal";

const candidate = { auth: true, session: "candidate" } as const;

export async function registerCandidate(payload: {
  email: string;
  full_name: string;
  password: string;
  phone?: string | null;
}): Promise<CandidateAuthResult> {
  const result = await apiRequest<CandidateAuthResult>("/candidate/auth/register", {
    method: "POST",
    body: payload,
  });
  rememberRegistrationKey("candidate", result.registration_key);
  return result;
}

export async function loginCandidate(payload: {
  email: string;
  password: string;
}): Promise<CandidateAuthResult> {
  const result = await apiRequest<CandidateAuthResult>("/candidate/auth/login", {
    method: "POST",
    body: payload,
  });
  rememberRegistrationKey("candidate", result.registration_key);
  return result;
}

export function loginCandidateWithGoogle(code: string, redirectUri?: string): Promise<CandidateAuthResult> {
  return apiRequest("/candidate/auth/google", {
    method: "POST",
    body: { code, redirect_uri: redirectUri },
  });
}

/** POST /api/candidate/auth/refresh — rotate the candidate refresh token. */
export function refreshCandidateTokens(refreshToken?: string | null): Promise<CandidateTokens> {
  return apiRequest("/candidate/auth/refresh", {
    method: "POST",
    // Without a token in hand the HttpOnly cookie carries it.
    body: refreshToken ? { refresh_token: refreshToken } : {},
  });
}

/**
 * POST /api/candidate/auth/verify-email — confirm the candidate email.
 *
 * ApiError(409, code PASSWORD_REQUIRED) means this browser did not start the
 * sign-up: ask for a password and call again with it.
 */
export async function verifyCandidateEmail(
  token: string,
  password?: string,
): Promise<CandidateAuthResult> {
  const result = await apiRequest<CandidateAuthResult>("/candidate/auth/verify-email", {
    method: "POST",
    body: { token, password, registration_key: getRegistrationKey("candidate") },
  });
  forgetRegistrationKey("candidate");
  return result;
}

/** POST /api/candidate/auth/resend-verification — email a fresh link (throttled). */
export function resendCandidateVerification(email: string): Promise<{ message: string }> {
  return apiRequest("/candidate/auth/resend-verification", {
    method: "POST",
    body: { email },
  });
}

export function logoutCandidate(refreshToken: string | null): Promise<void> {
  return apiRequest("/candidate/auth/logout", {
    ...candidate,
    method: "POST",
    body: refreshToken ? { refresh_token: refreshToken } : undefined,
  });
}

export function requestCandidatePasswordReset(email: string): Promise<{ message: string }> {
  return apiRequest("/candidate/auth/forgot-password", { method: "POST", body: { email } });
}

export function resetCandidatePassword(token: string, newPassword: string): Promise<CandidateAuthResult> {
  return apiRequest("/candidate/auth/reset-password", {
    method: "POST",
    body: { token, new_password: newPassword },
  });
}

export function fetchCandidateProfile(): Promise<CandidateProfile> {
  return apiRequest("/candidate/profile", candidate);
}

export function updateCandidateProfile(changes: {
  full_name?: string;
  email?: string;
  phone?: string | null;
  /** Needed with a new `email`. */
  current_password?: string;
}): Promise<CandidateProfile> {
  return apiRequest("/candidate/profile", { ...candidate, method: "PATCH", body: changes });
}

/**
 * POST /candidate/profile/email/confirm — switch to the pending email with its
 * code. Older sessions end; the answer carries this device's fresh pair too.
 */
export function confirmCandidateEmailChange(
  code: string,
): Promise<CandidateProfile & CandidateTokens> {
  return apiRequest("/candidate/profile/email/confirm", { ...candidate, method: "POST", body: { code } });
}

/** DELETE /candidate/profile/email/pending — forget a pending email change. */
export function cancelCandidateEmailChange(): Promise<CandidateProfile> {
  return apiRequest("/candidate/profile/email/pending", { ...candidate, method: "DELETE" });
}

export function changeCandidatePassword(currentPassword: string, newPassword: string): Promise<CandidateTokens> {
  return apiRequest("/candidate/profile/password", {
    ...candidate,
    method: "PATCH",
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function deleteCandidateAccount(password: string): Promise<void> {
  return apiRequest("/candidate/profile/delete", {
    ...candidate,
    method: "POST",
    body: { current_password: password },
  });
}

export function uploadCandidateProfileImage(file: File): Promise<CandidateProfile> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest("/candidate/profile/image", { ...candidate, method: "POST", body, formData: true });
}

export function removeCandidateProfileImage(): Promise<CandidateProfile> {
  return apiRequest("/candidate/profile/image", { ...candidate, method: "DELETE" });
}

export function fetchCandidateDashboard(): Promise<CandidateDashboard> {
  return apiRequest("/candidate/dashboard", candidate);
}

export function fetchCandidateApplications(): Promise<CandidateApplicationSummary[]> {
  return apiRequest("/candidate/applications", candidate);
}

export function fetchCandidateApplication(id: number): Promise<CandidateApplicationDetail> {
  return apiRequest(`/candidate/applications/${id}`, candidate);
}

export function downloadCandidateResume(id: number): Promise<Blob> {
  return apiRequest(`/candidate/applications/${id}/resume`, { ...candidate, responseType: "blob" });
}

export function fetchCandidateInterviews(): Promise<CandidateInterview[]> {
  return apiRequest("/candidate/interviews", candidate);
}

export function fetchCandidateInterview(id: number): Promise<CandidateInterview> {
  return apiRequest(`/candidate/interviews/${id}`, candidate);
}
