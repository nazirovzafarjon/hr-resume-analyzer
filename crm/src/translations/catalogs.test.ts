import { describe, expect, it } from "vitest";
import type { Language } from "../contexts/LanguageContext";
import { TRANSLATION_NAMESPACES } from "./namespaces";

/**
 * Keeps every language catalog in step with English.
 *
 * `t()` falls back to English when a key is missing, so a key added only to
 * the `en-*.json` files quietly shows English to Uzbek and Russian users.
 * These checks turn that into a failing test.
 */

const LANGUAGES: Language[] = ["en", "uz", "kiril", "ru"];
const TRANSLATED = LANGUAGES.filter((lang) => lang !== "en");

// Same pattern LanguageContext's interpolate() replaces: {name} or {{name}}.
const PLACEHOLDER = /\{{1,2}(\w+)\}{1,2}/g;

// Placeholders a translation may leave out. The English ordinal suffix
// ("st", "nd", "th") has no counterpart in the other languages.
const ENGLISH_ONLY_PLACEHOLDERS: Record<string, string[]> = {
  "assessment.percentile_suffix": ["ordinal"],
};

const catalogs = import.meta.glob<Record<string, unknown>>("./*.json", {
  eager: true,
  import: "default",
});

function catalog(lang: Language, suffix: string): Record<string, unknown> {
  const file = `./${lang}${suffix}.json`;
  const content = catalogs[file];
  if (!content) throw new Error(`Missing catalog ${file}`);
  return content;
}

/** Flattens nested objects into dotted keys: { a: { b: "x" } } -> a.b. */
function flatten(node: unknown, prefix = "", out = new Map<string, unknown>()) {
  if (typeof node === "object" && node !== null && !Array.isArray(node)) {
    for (const [key, value] of Object.entries(node)) {
      flatten(value, prefix ? `${prefix}.${key}` : key, out);
    }
  } else {
    out.set(prefix, node);
  }
  return out;
}

function placeholders(key: string, value: unknown): string[] {
  if (typeof value !== "string") return [];
  const optional = ENGLISH_ONLY_PLACEHOLDERS[key] ?? [];
  const names = Array.from(value.matchAll(PLACEHOLDER), (match) => match[1]);
  return [...new Set(names)].filter((name) => !optional.includes(name)).sort();
}

it("has one catalog file per language and namespace, and no others", () => {
  const expected = LANGUAGES.flatMap((lang) =>
    TRANSLATION_NAMESPACES.map((suffix) => `./${lang}${suffix}.json`),
  );
  expect(Object.keys(catalogs).sort()).toEqual(expected.sort());
});

describe.each(TRANSLATION_NAMESPACES.map((suffix) => ({ suffix, file: `<lang>${suffix}.json` })))(
  "$file",
  ({ suffix }) => {
    const english = flatten(catalog("en", suffix));

    it.each(TRANSLATED)("%s has exactly the English keys", (lang) => {
      const keys = flatten(catalog(lang, suffix));
      expect({
        missing: [...english.keys()].filter((key) => !keys.has(key)),
        extra: [...keys.keys()].filter((key) => !english.has(key)),
      }).toEqual({ missing: [], extra: [] });
    });

    it.each(LANGUAGES)("%s has no empty or non-text values", (lang) => {
      const bad = [...flatten(catalog(lang, suffix))]
        .filter(([, value]) => typeof value !== "string" || value.trim() === "")
        .map(([key]) => key);
      expect(bad).toEqual([]);
    });

    it.each(TRANSLATED)("%s keeps the English {placeholders}", (lang) => {
      const translated = flatten(catalog(lang, suffix));
      const mismatched = [...english]
        .filter(([key]) => translated.has(key))
        .filter(
          ([key, value]) =>
            placeholders(key, value).join() !== placeholders(key, translated.get(key)).join(),
        )
        .map(([key]) => key);
      expect(mismatched).toEqual([]);
    });
  },
);
