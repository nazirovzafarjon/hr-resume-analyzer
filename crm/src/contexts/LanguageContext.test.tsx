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

  it("wins over a language saved earlier", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
    expect(languageAt("/login?ui_lang=ru")).toBe("ru");
    expect(storedLanguage()).toBe("ru");
  });

  it("leaves the URL, so a reload keeps a language picked afterwards", () => {
    languageAt("/login?ui_lang=ru&next=%2Fjobs#top");
    expect(window.location.search + window.location.hash).toBe("?next=%2Fjobs#top");
  });

  it("does not touch the saved language when absent", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "ru");
    expect(languageAt("/login")).toBe("ru");
  });

  it("is ignored when unsupported", () => {
    expect(languageAt("/register?ui_lang=xx")).toBe("en");
    expect(storedLanguage()).toBeNull();
  });
});
