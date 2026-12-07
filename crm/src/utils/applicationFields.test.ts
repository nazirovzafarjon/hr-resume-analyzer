import { describe, expect, it } from "vitest";
import { buildDefaultApplicationFields, reviewFieldsFromAnalysis } from "./applicationFields";
import { FORM_LANGUAGES } from "../types/applicationForm";

const KEYS = [
  "full_name",
  "email",
  "phone",
  "resume",
  "years_of_experience",
  "github_url",
  "linkedin_url",
  "portfolio_url",
];

describe("buildDefaultApplicationFields", () => {
  it("writes the starter questions in the chosen language", () => {
    expect(buildDefaultApplicationFields("uz").map((f) => f.label)).toEqual([
      "To'liq ism",
      "Elektron pochta",
      "Telefon raqami",
      "Rezyume",
      "Ish tajribasi (yil)",
      "GitHub profili",
      "LinkedIn profili",
      "Portfolio havolasi",
    ]);
    expect(buildDefaultApplicationFields("ru")[0].label).toBe("Полное имя");
    expect(buildDefaultApplicationFields("kiril")[0].label).toBe("Тўлиқ исм");
  });

  it("stays in English without a language", () => {
    expect(buildDefaultApplicationFields()[0].label).toBe("Full name");
  });

  it.each(FORM_LANGUAGES)("keeps the English keys and types in %s", (language) => {
    const fields = buildDefaultApplicationFields(language);
    expect(fields.map((f) => f.key)).toEqual(KEYS);
    expect(fields.map((f) => f.type)).toEqual([
      "text", "email", "phone", "file", "number", "url", "url", "url",
    ]);
    expect(fields.every((f) => f.label.trim().length > 0)).toBe(true);
    expect(fields.map((f) => f.order)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
    expect(new Set(fields.map((f) => f.id)).size).toBe(fields.length);
  });
});

describe("reviewFieldsFromAnalysis", () => {
  it("falls back to the starter set in the form's language", () => {
    const fields = reviewFieldsFromAnalysis(null, "ru");
    expect(fields[1].label).toBe("Электронная почта");
  });

  it("keeps the AI's questions and keys when there are any", () => {
    const fields = reviewFieldsFromAnalysis(
      [{ key: "full_name", label: "To'liq ismingiz", type: "text", required: true }],
      "uz",
    );
    expect(fields).toHaveLength(1);
    expect(fields[0]).toMatchObject({ key: "full_name", label: "To'liq ismingiz", required: true });
  });
});
