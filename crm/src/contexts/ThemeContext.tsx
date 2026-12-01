import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { getMiniApp, matchTelegramChrome } from "../telegram/miniApp";
import { readPreference, writePreference } from "./preferenceStorage";

export type Theme = "light" | "dark" | "system";

type ThemeContextValue = {
  theme: Theme;
  resolvedTheme: "light" | "dark";
  setTheme: (theme: Theme) => void;
};

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

const THEME_STORAGE_KEY = "resume-analyzer-theme";

/** The stored preference, or "system" when there is none or it is not a known value. */
function getPreferredTheme(): Theme {
  const stored = readPreference(THEME_STORAGE_KEY);
  return stored === "light" || stored === "dark" || stored === "system" ? stored : "system";
}

function resolveTheme(theme: Theme): "light" | "dark" {
  if (theme === "system") {
    // Inside Telegram "system" means Telegram's theme: the app may be dark
    // while the phone is light, and the CRM should match what is around it.
    const miniApp = typeof window !== "undefined" ? getMiniApp() : null;
    if (miniApp) return miniApp.colorScheme === "dark" ? "dark" : "light";
    if (typeof window !== "undefined" && window.matchMedia) {
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    return "light";
  }
  return theme;
}

function applyTheme(resolved: "light" | "dark", preference: Theme): void {
  if (typeof document === "undefined") return;
  document.documentElement.setAttribute("data-theme", resolved);
  // Exposed for the OS-level browser UI (form controls, scrollbars) and for
  // debugging; index.css already declares the matching color-scheme.
  document.documentElement.setAttribute("data-theme-preference", preference);
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(getPreferredTheme);
  const [resolvedTheme, setResolvedTheme] = useState<"light" | "dark">(
    () => resolveTheme(getPreferredTheme())
  );

  useEffect(() => {
    const resolved = resolveTheme(theme);
    setResolvedTheme(resolved);
    applyTheme(resolved, theme);
  }, [theme]);

  useEffect(() => {
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handleChange = () => {
      if (theme === "system") {
        const resolved = resolveTheme("system");
        setResolvedTheme(resolved);
        applyTheme(resolved, "system");
      }
    };

    mediaQuery.addEventListener("change", handleChange);
    const miniApp = getMiniApp();
    miniApp?.onEvent("themeChanged", handleChange);
    return () => {
      mediaQuery.removeEventListener("change", handleChange);
      miniApp?.offEvent("themeChanged", handleChange);
    };
  }, [theme]);

  // Telegram draws its header around the app: give it the page's color.
  useEffect(() => {
    const miniApp = getMiniApp();
    if (miniApp) matchTelegramChrome(miniApp);
  }, [resolvedTheme]);

  const setTheme = (newTheme: Theme) => {
    setThemeState(newTheme);
    writePreference(THEME_STORAGE_KEY, newTheme);
  };

  return (
    <ThemeContext.Provider value={{ theme, resolvedTheme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext);
  if (!context) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return context;
}