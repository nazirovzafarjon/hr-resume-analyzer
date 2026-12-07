/**
 * The translation catalogs: every namespace of all four languages, loaded
 * with dynamic imports and merged per language. LanguageProvider reads them.
 */
import { TRANSLATION_NAMESPACES } from "../translations/namespaces";
import type { Language } from "./languages";

export type TranslationModules = Record<Language, Record<string, unknown>>;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Deep-merges `source` into `target` (mutates and returns `target`).
 *
 * Several namespace files legitimately share root-level keys (e.g. both
 * `-dashboard.json` and `-interviews.json` export a `stats` object). A
 * shallow `merged[key] = value` would let the later file silently replace
 * the earlier one's whole object instead of combining them, which used to
 * make DashboardPage's `t("stats.*")` calls resolve against interviews'
 * stats and leak raw keys. Deep-merging keeps both.
 */
function deepMerge(
  target: Record<string, unknown>,
  source: Record<string, unknown>,
): Record<string, unknown> {
  for (const key of Object.keys(source)) {
    const existing = target[key];
    const incoming = source[key];
    target[key] =
      isPlainObject(existing) && isPlainObject(incoming)
        ? deepMerge({ ...existing }, incoming)
        : incoming;
  }
  return target;
}

async function loadLangModule(lang: Language): Promise<Record<string, unknown>> {
  const modules = await Promise.all(
    TRANSLATION_NAMESPACES.map(suffix => import(`../translations/${lang}${suffix}.json`).then(m => m.default))
  );

  // Deep-merge all modules into one object (see deepMerge doc comment —
  // shared root keys like `stats` must combine, not overwrite).
  const merged: Record<string, unknown> = {};
  for (const mod of modules) {
    if (mod) {
      deepMerge(merged, mod);
    }
  }
  return merged;
}

export const NO_TRANSLATIONS: TranslationModules = { en: {}, uz: {}, ru: {}, kiril: {} };

/** The catalogs once loaded: one copy per page, shared by every provider. */
let loaded: TranslationModules | null = null;
let pendingTranslations: Promise<TranslationModules> | null = null;

/**
 * Load all four language packs (once; later calls share the same result).
 *
 * A provider mounted after the first load, such as one the error boundary
 * remounts, starts translated instead of flashing raw keys. A failed load is
 * not cached, so the next provider tries again. Tests call this in their
 * setup, so every render starts translated and no assertion races the load.
 */
export function preloadTranslations(): Promise<TranslationModules> {
  pendingTranslations ??= Promise.all([
    loadLangModule("en"),
    loadLangModule("uz"),
    loadLangModule("ru"),
    loadLangModule("kiril"),
  ]).then(
    ([en, uz, ru, kiril]) => (loaded = { en, uz, ru, kiril }),
    (error: unknown) => {
      console.error("Failed to load translations:", error);
      pendingTranslations = null;
      return NO_TRANSLATIONS;
    },
  );
  return pendingTranslations;
}

/** The catalogs if they have loaded, else null. */
export function loadedTranslations(): TranslationModules | null {
  return loaded;
}
