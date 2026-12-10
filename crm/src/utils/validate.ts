/**
 * Shared client-side validation helpers for the authentication forms.
 *
 * These rules intentionally mirror the backend's actual validation
 * (see `backend/app/schemas/auth.py`, `backend/app/schemas/candidate.py`
 * and `backend/app/core/security.py`). No stricter password policy is
 * invented here on purpose.
 */

/** bcrypt (used by the backend) only hashes the first 72 bytes of a password. */
export const PASSWORD_MAX_LENGTH = 72;

/**
 * Minimum length the backend enforces when a password is chosen
 * (HR RegisterRequest, ResetPasswordRequest, candidate registration).
 * Changing a password from Settings only requires a non-empty value, so that
 * form passes `minLength: 1`.
 */
export const PASSWORD_MIN_LENGTH = 8;

/** Mirrors `RegisterRequest.full_name` (max_length=255). */
export const FULL_NAME_MAX_LENGTH = 255;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Returns true when the value looks like a reasonable email address. */
export function isValidEmail(email: string): boolean {
  return EMAIL_PATTERN.test(email.trim());
}

type Translate = (key: string, params?: Record<string, string | number>) => string;

/**
 * Returns a translated error for a chosen password, or null when it is valid.
 * `minLength` defaults to the backend's rule for a newly chosen password.
 */
export function getPasswordError(
  password: string,
  t: Translate,
  minLength: number = PASSWORD_MIN_LENGTH,
): string | null {
  if (!password) {
    return t("auth.passwordRequired");
  }
  if (password.length < minLength) {
    return t("auth.passwordMinLength", { min: minLength });
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    return t("auth.passwordMaxLength", { max: PASSWORD_MAX_LENGTH });
  }
  return null;
}
