import { afterEach, describe, expect, it, vi } from "vitest";
import { LANGUAGE_META, LANGUAGE_ORDER, isLanguage, type Language } from "./languages";
import { LANGUAGE_STORAGE_KEY, storedLanguage } from "./languageStorage";
import { readPreference, writePreference } from "./preferenceStorage";
import enUi from "../translations/en-ui.json";
import uzUi from "../translations/uz-ui.json";
import kirilUi from "../translations/kiril-ui.json";
import ruUi from "../translations/ru-ui.json";

describe("language config", () => {
  it("lists every language exactly once, Uzbek Latin and Cyrillic first", () => {
    expect(LANGUAGE_ORDER).toEqual(["uz", "kiril", "ru", "en"]);
    expect([...LANGUAGE_ORDER].sort()).toEqual(Object.keys(LANGUAGE_META).sort());
  });

  it("keeps Latin and Cyrillic Uzbek apart while they share a flag", () => {
    expect(LANGUAGE_META.uz.flag).toBe("uz");
    expect(LANGUAGE_META.kiril.flag).toBe("uz");
    expect(LANGUAGE_META.uz.shortCode).toBe("UZ");
    expect(LANGUAGE_META.kiril.shortCode).toBe("ЎЗ");
    expect(LANGUAGE_META.uz.htmlLang).toBe("uz");
    expect(LANGUAGE_META.kiril.htmlLang).toBe("uz-Cyrl");
  });

  it("gives every language a distinct short code and native name", () => {
    const codes = LANGUAGE_ORDER.map((code) => LANGUAGE_META[code].shortCode);
    const names = LANGUAGE_ORDER.map((code) => LANGUAGE_META[code].nativeName);
    expect(new Set(codes).size).toBe(LANGUAGE_ORDER.length);
    expect(new Set(names).size).toBe(LANGUAGE_ORDER.length);
  });

  it.each(["uz", "kiril", "ru", "en"])("accepts %s", (value) => {
    expect(isLanguage(value)).toBe(true);
  });

  it.each([["UZ"], ["uz-Cyrl"], ["xx"], [""], ["__proto__"], ["toString"], ["constructor"], [null], [undefined], [1], [{}]])(
    "rejects %j",
    (value) => {
      expect(isLanguage(value)).toBe(false);
    },
  );
});

describe("stored preferences", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("ignores a stored language that is not supported", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "__proto__");
    expect(storedLanguage()).toBeNull();
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "kiril");
    expect(storedLanguage()).toBe("kiril");
  });

  it("treats storage that throws as empty instead of failing", () => {
    vi.spyOn(localStorage, "getItem").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
    vi.spyOn(localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    });

    expect(readPreference(LANGUAGE_STORAGE_KEY)).toBeNull();
    expect(storedLanguage()).toBeNull();
    expect(() => writePreference(LANGUAGE_STORAGE_KEY, "ru")).not.toThrow();
  });
});

function leaf(catalog: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>(
    (node, key) => (typeof node === "object" && node !== null ? (node as Record<string, unknown>)[key] : undefined),
    catalog,
  );
}

// Key parity across every catalog is checked by translations/catalogs.test.ts;
// these pin the labels the header itself needs.
describe("header labels (-ui)", () => {
  const catalogs: Record<Language, unknown> = { en: enUi, uz: uzUi, kiril: kirilUi, ru: ruUi };

  it.each(LANGUAGE_ORDER)("%s translates every header label", (language) => {
    for (const key of [
      "appearance.switchToLight",
      "appearance.switchToDark",
      "shell.selectLanguage",
      "shell.accountMenu",
      "shell.fallbackName",
      "palette.groupLanguage",
    ]) {
      const value = leaf(catalogs[language], key);
      expect(typeof value, `${language}: ${key}`).toBe("string");
      expect((value as string).trim(), `${language}: ${key}`).not.toBe("");
    }
  });

  it("writes the Cyrillic labels in Cyrillic, not Latin", () => {
    for (const key of ["appearance.switchToLight", "appearance.switchToDark"]) {
      expect(leaf(kirilUi, key)).toMatch(/^[Ѐ-ӿ\s]+$/);
    }
  });
});
