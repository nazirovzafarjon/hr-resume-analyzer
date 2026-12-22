/**
 * Environment-driven configuration (see .env.example).
 *
 * Authentication lives in the CRM app, so the landing only needs to know where
 * that app runs. The one backend call it makes is the public Contact form.
 */

import type { Language } from "./routes";

function trimTrailingSlash(value: string): string {
  return value.replace(/\/+$/, "");
}

/** Origin of the CRM app (crm/). */
export const APP_URL = trimTrailingSlash(
  import.meta.env.VITE_APP_URL?.trim() || "http://localhost:5173",
);

/** Base URL of the FastAPI backend (same value as the CRM's VITE_API_BASE_URL). */
export const API_BASE_URL = trimTrailingSlash(
  import.meta.env.VITE_API_BASE_URL?.trim() || "http://localhost:8000/api",
);

/** Public address of this site; empty in development. */
export const SITE_URL = trimTrailingSlash(import.meta.env.VITE_SITE_URL?.trim() ?? "");

/** Real contact address, or null when none is configured. */
export const CONTACT_EMAIL: string | null =
  import.meta.env.VITE_CONTACT_EMAIL?.trim() || null;

/**
 * Non-secret cookie the CRM sets while a user is signed in (see
 * crm/src/auth/tokenStorage.ts). It only picks which buttons to show; the CRM
 * still validates the real session when the visitor gets there.
 */
export const SESSION_HINT_COOKIE = "resumeAnalyzer.signedIn";

/**
 * Entry points into the CRM app: the HR workspace (login, register,
 * dashboard) and the Candidate Portal (its own sign-in and account).
 *
 * `ui_lang` carries this page's language over: the CRM runs on another origin,
 * so it cannot read the choice from this site's localStorage.
 */
export const appLinksFor = (language: Language) => ({
  login: `${APP_URL}/login?ui_lang=${language}`,
  register: `${APP_URL}/register?ui_lang=${language}`,
  workspace: `${APP_URL}/dashboard?ui_lang=${language}`,
  candidateLogin: `${APP_URL}/candidate/login?ui_lang=${language}`,
  candidateRegister: `${APP_URL}/candidate/register?ui_lang=${language}`,
});
