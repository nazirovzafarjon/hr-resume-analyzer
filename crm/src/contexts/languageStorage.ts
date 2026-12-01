/**
 * Where the visitor's own interface-language choice is kept. Separate from
 * LanguageContext.tsx so that file only exports components and hooks.
 */
import { isLanguage, type Language } from "./languages";
import { readPreference } from "./preferenceStorage";

export const LANGUAGE_STORAGE_KEY = "resume-analyzer-language";

export { isLanguage };

/** The language the visitor picked themselves, or `null` when they have not. */
export function storedLanguage(): Language | null {
  const stored = readPreference(LANGUAGE_STORAGE_KEY);
  return isLanguage(stored) ? stored : null;
}

/** True once the visitor has picked an interface language themselves. */
export function hasChosenLanguage(): boolean {
  return storedLanguage() !== null;
}
