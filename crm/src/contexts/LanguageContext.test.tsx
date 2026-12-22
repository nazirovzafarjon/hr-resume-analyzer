import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { LanguageProvider, useLanguage } from "./LanguageContext";
import { LANGUAGE_STORAGE_KEY, storedLanguage } from "./languageStorage";

function Probe() {
  return <p data-testid="language">{useLanguage().language}</p>;
}

function languageAt(url: string) {
  window.history.replaceState(null, "", url);
  render(
    <LanguageProvider>
      <Probe />
    </LanguageProvider>,
  );
  return screen.getByTestId("language").textContent;
}

describe("language passed by the landing site (?ui_lang=)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("is used and remembered on a first visit", () => {
    expect(languageAt("/register?ui_lang=uz")).toBe("uz");
    expect(storedLanguage()).toBe("uz");
  });

  it("does not replace the visitor's own choice", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "ru");
    expect(languageAt("/login?ui_lang=uz")).toBe("ru");
    expect(storedLanguage()).toBe("ru");
  });

  it("is ignored when unsupported", () => {
    expect(languageAt("/register?ui_lang=xx")).toBe("en");
    expect(storedLanguage()).toBeNull();
  });
});
