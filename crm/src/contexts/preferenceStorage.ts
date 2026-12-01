/**
 * Reads and writes the visitor's interface preferences (theme, language).
 *
 * Browser storage can be missing or throw on access (Safari with "Block all
 * cookies", a sandboxed iframe, a full quota). A preference must never take
 * the app down with it: a failed read means "no preference yet", and a failed
 * write keeps the choice for this visit only. Callers still validate what
 * they read, because anything in storage may have been edited by hand.
 */

export function readPreference(key: string): string | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writePreference(key: string, value: string): void {
  try {
    if (typeof localStorage !== "undefined") localStorage.setItem(key, value);
  } catch {
    // Storage is unavailable: the choice still applies until the page closes.
  }
}
