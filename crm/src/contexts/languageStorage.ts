/**
 * Where the visitor's own interface-language choice is kept. Separate from
 * LanguageContext.tsx so that file only exports components and hooks.
 */
import type { Language } from "./LanguageContext";

export const LANGUAGE_STORAGE_KEY = "resume-analyzer-language";

export function isLanguage(value: unknown): value is Language {
  return value === "uz" || value === "en" || value === "ru" || value === "kiril";
}

/** The language the visitor picked themselves, or `null` when they have not. */
export function storedLanguage(): Language | null {
  if (typeof localStorage === "undefined") return null;
  const stored = localStorage.getItem(LANGUAGE_STORAGE_KEY);
  return isLanguage(stored) ? stored : null;
}

/** True once the visitor has picked an interface language themselves. */
export function hasChosenLanguage(): boolean {
  return storedLanguage() !== null;
}
