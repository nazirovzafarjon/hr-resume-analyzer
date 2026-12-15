/**
 * Remembers that *this browser* started a sign-up that still waits for its
 * email confirmation.
 *
 * The backend returns the key at sign-up and wants it back with the emailed
 * link or code. Anywhere else (another device, or a sign-up a stranger started
 * with your address) it asks for a password instead, so nobody's email can be
 * confirmed onto a password they did not choose. The key alone opens nothing:
 * it is useless without the emailed link or code.
 *
 * localStorage, not sessionStorage: the link opens in a new tab.
 */

export type RegistrationAudience = "hr" | "candidate";

const storageKey = (audience: RegistrationAudience) =>
  `resumeAnalyzer.${audience}.registrationKey`;

export function getRegistrationKey(audience: RegistrationAudience): string | undefined {
  return window.localStorage.getItem(storageKey(audience)) ?? undefined;
}

/** Keep the newest sign-up's key; a response without one changes nothing. */
export function rememberRegistrationKey(
  audience: RegistrationAudience,
  key: string | null | undefined,
): void {
  if (key) window.localStorage.setItem(storageKey(audience), key);
}

export function forgetRegistrationKey(audience: RegistrationAudience): void {
  window.localStorage.removeItem(storageKey(audience));
}
