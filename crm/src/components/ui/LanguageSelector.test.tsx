import { describe, expect, it } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import LanguageSelector from "./LanguageSelector";
import { LanguageProvider, useLanguage } from "../../contexts/LanguageContext";

const LANGUAGE_KEY = "resume-analyzer-language";

/** Some translated interface text next to the selector, to see the UI switch. */
function TranslatedProbe() {
  const { t } = useLanguage();
  return <p data-testid="probe">{t("shell.fallbackName")}</p>;
}

function renderSelector() {
  return render(
    <LanguageProvider>
      <LanguageSelector />
      <TranslatedProbe />
    </LanguageProvider>,
  );
}

/**
 * The trigger showing `code`, once translations have loaded: until then its
 * label starts with the raw key "shell.selectLanguage".
 */
function findTrigger(code: string) {
  return screen.findByRole("button", { name: new RegExp(`^(?!shell\\.).+\\(${code}\\)$`) });
}

function flagOf(element: HTMLElement): string | null {
  return element.querySelector("svg.language-flag")?.getAttribute("data-flag") ?? null;
}

/** Regional-indicator symbols: what an emoji flag (🇺🇿) is made of. */
const EMOJI_FLAG = /[\u{1F1E6}-\u{1F1FF}]/u;

describe("LanguageSelector", () => {
  it("shows a flag, the short code and a caret, without the full name", async () => {
    localStorage.setItem(LANGUAGE_KEY, "uz");
    renderSelector();

    const trigger = await findTrigger("UZ");
    expect(trigger.getAttribute("aria-label")).toBe("Tilni tanlash: O'zbekcha (UZ)");
    expect(trigger.textContent).toBe("UZ");
    expect(flagOf(trigger)).toBe("uz");
    expect(trigger.querySelector(".language-selector-caret")).not.toBeNull();
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("lists the four languages with their flags and native names", async () => {
    localStorage.setItem(LANGUAGE_KEY, "uz");
    renderSelector();

    const trigger = await findTrigger("UZ");
    fireEvent.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");

    const options = within(screen.getByRole("menu")).getAllByRole("menuitemradio");
    expect(options.map((option) => option.textContent)).toEqual([
      "O'zbekcha",
      "Ўзбекча",
      "Русский",
      "English",
    ]);
    expect(options.map(flagOf)).toEqual(["uz", "uz", "ru", "gb"]);
    expect(options.map((option) => option.querySelector("[lang]")?.getAttribute("lang"))).toEqual([
      "uz",
      "uz-Cyrl",
      "ru",
      "en",
    ]);
    expect(options.map((option) => option.getAttribute("aria-checked"))).toEqual([
      "true",
      "false",
      "false",
      "false",
    ]);
  });

  it("keeps Latin and Cyrillic Uzbek as separate choices", async () => {
    localStorage.setItem(LANGUAGE_KEY, "uz");
    renderSelector();

    fireEvent.click(await findTrigger("UZ"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Ўзбекча" }));

    const trigger = await findTrigger("ЎЗ");
    expect(trigger.textContent).toBe("ЎЗ");
    expect(flagOf(trigger)).toBe("uz");
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe("kiril");
    expect(document.documentElement.lang).toBe("uz-Cyrl");

    fireEvent.click(trigger);
    expect(screen.getByRole("menuitemradio", { name: "Ўзбекча" }).getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("menuitemradio", { name: "O'zbekcha" }).getAttribute("aria-checked")).toBe("false");
  });

  it("switches the interface at once and closes the menu", async () => {
    localStorage.setItem(LANGUAGE_KEY, "en");
    renderSelector();

    expect(await screen.findByText("HR user")).not.toBeNull();
    fireEvent.click(await findTrigger("EN"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Русский" }));

    expect(screen.getByTestId("probe").textContent).toBe("HR-специалист");
    expect(screen.queryByRole("menu")).toBeNull();
    expect((await findTrigger("RU")).getAttribute("aria-label")).toBe("Выбрать язык: Русский (RU)");
    expect(document.documentElement.lang).toBe("ru");
  });

  it("keeps the language after a reload", async () => {
    localStorage.setItem(LANGUAGE_KEY, "en");
    const first = renderSelector();
    fireEvent.click(await findTrigger("EN"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "O'zbekcha" }));
    first.unmount();

    renderSelector();

    expect(await findTrigger("UZ")).not.toBeNull();
    expect(screen.getByTestId("probe").textContent).toBe("HR xodimi");
  });

  it.each(["xx", "UZ", "__proto__", "toString", '"ru"'])(
    "falls back to the default for an unsupported stored language (%j)",
    async (stored) => {
      localStorage.setItem(LANGUAGE_KEY, stored);
      renderSelector();

      expect(await findTrigger("EN")).not.toBeNull();
      expect(screen.getByTestId("probe").textContent).toBe("HR user");
    },
  );

  it("draws SVG flags, never emoji flags", async () => {
    localStorage.setItem(LANGUAGE_KEY, "kiril");
    renderSelector();

    fireEvent.click(await findTrigger("ЎЗ"));

    expect(document.body.textContent).not.toMatch(EMOJI_FLAG);
    expect(document.querySelectorAll("svg.language-flag")).toHaveLength(5);
    for (const flag of document.querySelectorAll("svg.language-flag")) {
      expect(flag.getAttribute("aria-hidden")).toBe("true");
    }
  });
});
