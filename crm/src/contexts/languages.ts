/**
 * The interface languages the CRM offers: one typed table that the language
 * provider, the stored-value check and the language selector all read.
 *
 * `LANGUAGE_META` is a `Record` over `Language`, so adding a language without
 * its entry (or an entry for a language that does not exist) is a type error.
 */

export type Language = "uz" | "kiril" | "ru" | "en";

/** Flag artwork drawn by <LanguageFlag />. Both Uzbek scripts share one flag. */
export type FlagId = "uz" | "ru" | "gb";

export type LanguageMeta = {
  /** The language's own name for itself: never translated. */
  nativeName: string;
  /** Short code shown in the header (Latin and Cyrillic Uzbek differ here). */
  shortCode: string;
  flag: FlagId;
  /** BCP 47 tag for `<html lang>` and `lang` attributes. */
  htmlLang: string;
};

export const LANGUAGE_META: Record<Language, LanguageMeta> = {
  uz: { nativeName: "O'zbekcha", shortCode: "UZ", flag: "uz", htmlLang: "uz" },
  kiril: { nativeName: "Ўзбекча", shortCode: "ЎЗ", flag: "uz", htmlLang: "uz-Cyrl" },
  ru: { nativeName: "Русский", shortCode: "RU", flag: "ru", htmlLang: "ru" },
  en: { nativeName: "English", shortCode: "EN", flag: "gb", htmlLang: "en" },
};

/** Order of the language menu: both Uzbek scripts first, then Russian and English. */
export const LANGUAGE_ORDER: readonly Language[] = ["uz", "kiril", "ru", "en"];

/** Each language's own name, for lists that show a language by name. */
export const LANGUAGE_LABELS: Record<Language, string> = {
  uz: LANGUAGE_META.uz.nativeName,
  kiril: LANGUAGE_META.kiril.nativeName,
  ru: LANGUAGE_META.ru.nativeName,
  en: LANGUAGE_META.en.nativeName,
};

/** True for a supported language identifier; anything else (stored, typed, sent) is not. */
export function isLanguage(value: unknown): value is Language {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(LANGUAGE_META, value);
}
