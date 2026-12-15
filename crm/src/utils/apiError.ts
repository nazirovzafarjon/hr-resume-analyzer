/**
 * Error handling for API requests.
 *
 * `ApiError` carries an HTTP status so callers can branch on it (e.g. show
 * "Invalid email or password" only for a 401 on login). `getErrorMessage`
 * turns any thrown value into a safe, user-friendly message without ever
 * leaking stack traces or backend internals.
 */

/** Raised by the API client whenever a request does not succeed. */
export class ApiError extends Error {
  readonly status: number;
  /** Optional machine-readable code from the backend (e.g. EMAIL_VERIFICATION_REQUIRED). */
  readonly code?: string;
  /** Seconds the server asked us to wait (`Retry-After` on a 429/503), if it said. */
  readonly retryAfterSeconds?: number;

  constructor(status: number, message: string, code?: string, retryAfterSeconds?: number) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

/**
 * Parse a `Retry-After` header given in seconds. The HTTP-date form and
 * anything odd give `undefined`, so callers fall back to their own wait.
 */
export function parseRetryAfter(value: string | null | undefined): number | undefined {
  if (!value || !/^\d{1,6}$/.test(value.trim())) return undefined;
  return Number(value.trim());
}

const NETWORK_MESSAGE =
  "Unable to connect to the server. Please check your connection and try again.";
const SERVER_MESSAGE = "Something went wrong. Please try again.";

/**
 * Map any thrown value to a user-facing message.
 *
 * - Network failures (status 0) and server errors (5xx) are always generic.
 * - Client errors (4xx) may surface the backend's `detail`, which is a
 *   meaningful message (e.g. "A user with this email already exists").
 */
/** True when confirming an email needs a password first (see auth/registrationKey.ts). */
export function isPasswordRequired(error: unknown): boolean {
  return error instanceof ApiError && error.code === "PASSWORD_REQUIRED";
}

/** Whole minutes to show for a 429's Retry-After (15 when the server gave none). */
export function retryAfterMinutes(error: ApiError): number {
  return Math.max(1, Math.ceil((error.retryAfterSeconds ?? 15 * 60) / 60));
}

export function getErrorMessage(
  error: unknown,
  fallback = SERVER_MESSAGE,
): string {
  if (error instanceof ApiError) {
    if (error.status === 0 || error.status >= 500) {
      return error.status === 0 ? NETWORK_MESSAGE : SERVER_MESSAGE;
    }
    return error.message || fallback;
  }
  return fallback;
}

/**
 * `getErrorMessage` for AI endpoints.
 *
 * Their 502/503/504 answers are the AI provider's failure, not ours, and carry
 * a safe explanation the user has to act on ("Your AI provider rejected the
 * API key … API key expired.", "AI service did not respond in time"). Hiding
 * it behind "Something went wrong" sends users hunting for a bug that is
 * really an expired key. A 500 (our own bug) and a body without a `detail`
 * (e.g. a proxy's error page) still get the generic message.
 */
export function getAiErrorMessage(
  error: unknown,
  fallback = SERVER_MESSAGE,
): string {
  if (
    error instanceof ApiError &&
    error.status >= 502 &&
    error.status <= 504 &&
    error.message &&
    error.message !== SERVER_MESSAGE
  ) {
    return error.message;
  }
  return getErrorMessage(error, fallback);
}
