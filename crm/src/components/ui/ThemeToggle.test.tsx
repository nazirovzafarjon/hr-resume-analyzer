import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import ThemeToggle from "./ThemeToggle";
import { ThemeProvider } from "../../contexts/ThemeContext";
import { LanguageProvider } from "../../contexts/LanguageContext";

const THEME_KEY = "resume-analyzer-theme";
const LANGUAGE_KEY = "resume-analyzer-language";

/** Pretend the operating system prefers a dark (or light) appearance. */
function osPrefersDark(dark: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: dark && query.includes("dark"),
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
      }) as MediaQueryList,
  );
}

function renderToggle() {
  return render(
    <ThemeProvider>
      <LanguageProvider>
        <ThemeToggle />
      </LanguageProvider>
    </ThemeProvider>,
  );
}

/** The toggle, once translations have loaded (its name is a translated label). */
function findToggle() {
  return screen.findByRole("button", { name: /^Switch to (light|dark) theme$/ });
}

function iconOf(button: HTMLElement): "sun" | "moon" | "other" {
  if (button.querySelector("svg.lucide-sun")) return "sun";
  if (button.querySelector("svg.lucide-moon")) return "moon";
  return "other";
}

const html = () => document.documentElement;

describe("ThemeToggle", () => {
  beforeEach(() => {
    localStorage.setItem(LANGUAGE_KEY, "en");
    osPrefersDark(false);
  });

  it("shows the sun in light mode and switches to dark in one click", async () => {
    localStorage.setItem(THEME_KEY, "light");
    renderToggle();

    const button = await findToggle();
    expect(button).toHaveProperty("type", "button");
    expect(iconOf(button)).toBe("sun");
    expect(button.getAttribute("aria-label")).toBe("Switch to dark theme");
    expect(button.getAttribute("title")).toBe("Switch to dark theme");
    expect(button.hasAttribute("aria-haspopup")).toBe(false);
    expect(html().getAttribute("data-theme")).toBe("light");

    fireEvent.click(button);

    expect(iconOf(button)).toBe("moon");
    expect(button.getAttribute("aria-label")).toBe("Switch to light theme");
    expect(html().getAttribute("data-theme")).toBe("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");
  });

  it("shows the moon in dark mode and switches back to light", async () => {
    localStorage.setItem(THEME_KEY, "dark");
    renderToggle();

    const button = await findToggle();
    expect(iconOf(button)).toBe("moon");

    fireEvent.click(button);

    expect(iconOf(button)).toBe("sun");
    expect(html().getAttribute("data-theme")).toBe("light");
    expect(localStorage.getItem(THEME_KEY)).toBe("light");
  });

  it("shows the theme the OS applies under System, and a click makes the choice explicit", async () => {
    osPrefersDark(true);
    renderToggle();

    const button = await findToggle();
    // Preference "system" + dark OS: the screen is dark, so the moon shows.
    expect(iconOf(button)).toBe("moon");
    expect(html().getAttribute("data-theme")).toBe("dark");
    expect(html().getAttribute("data-theme-preference")).toBe("system");

    fireEvent.click(button);

    expect(localStorage.getItem(THEME_KEY)).toBe("light");
    expect(html().getAttribute("data-theme")).toBe("light");
    expect(html().getAttribute("data-theme-preference")).toBe("light");
    expect(iconOf(button)).toBe("sun");
  });

  it("keeps the choice after a reload", async () => {
    localStorage.setItem(THEME_KEY, "light");
    const first = renderToggle();
    fireEvent.click(await findToggle());
    first.unmount();

    renderToggle();

    expect(iconOf(await findToggle())).toBe("moon");
    expect(html().getAttribute("data-theme")).toBe("dark");
  });

  it.each(["purple", "", "null", '{"theme":"dark"}', "<script>alert(1)</script>"])(
    "treats an unknown stored value (%j) as System",
    async (stored) => {
      localStorage.setItem(THEME_KEY, stored);
      renderToggle();

      expect(iconOf(await findToggle())).toBe("sun");
      expect(html().getAttribute("data-theme-preference")).toBe("system");
    },
  );

  it("still works when browser storage is blocked", async () => {
    vi.spyOn(localStorage, "getItem").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
    vi.spyOn(localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
    renderToggle();

    const button = await findToggle();
    expect(iconOf(button)).toBe("sun");

    fireEvent.click(button);

    // The choice applies for this visit even though it cannot be saved.
    expect(iconOf(button)).toBe("moon");
    expect(html().getAttribute("data-theme")).toBe("dark");
  });

  it("is a native button, so Enter and Space work and it takes focus", async () => {
    renderToggle();
    const button = await findToggle();

    button.focus();
    expect(document.activeElement).toBe(button);
    expect(button.tagName).toBe("BUTTON");
    expect(button.getAttribute("tabindex")).toBeNull();
  });
});
