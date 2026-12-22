import { createContext, useContext, useState, useCallback, useEffect, type ReactNode } from "react";
import { telegramLanguage } from "../telegram/miniApp";
import { LANGUAGE_STORAGE_KEY, storedLanguage } from "./languageStorage";
import { loadedTranslations, NO_TRANSLATIONS, preloadTranslations, type TranslationModules } from "./translationCatalog";
import { isLanguage, LANGUAGE_LABELS, LANGUAGE_META, type Language } from "./languages";
import { writePreference } from "./preferenceStorage";

export type { Language };

type SetLanguageOptions = {
  /**
   * `false` shows the page in `lang` without remembering it as the visitor's
   * choice (e.g. an application form opening in its own language).
   */
  persist?: boolean;
};

type LanguageContextValue = {
  language: Language;
  setLanguage: (lang: Language, options?: SetLanguageOptions) => void;
  t: (key: string, params?: Record<string, string | number>) => string;
  isLoading: boolean;
};

const LanguageContext = createContext<LanguageContextValue | undefined>(undefined);

function getPreferredLanguage(): Language {
  if (typeof window !== "undefined") {
    const stored = storedLanguage();
    if (stored) {
      return stored;
    }
    // Opened from the landing site: keep its language, also after the URL changes.
    const fromLanding = new URLSearchParams(window.location.search).get("ui_lang");
    if (isLanguage(fromLanding)) {
      writePreference(LANGUAGE_STORAGE_KEY, fromLanding);
      return fromLanding;
    }
    // Opened from the bot: start in the language the user's Telegram speaks.
    const fromTelegram = telegramLanguage();
    if (fromTelegram) return fromTelegram;
  }
  return "en";
}

function deepGet(obj: unknown, path: string): string | undefined {
  const keys = path.split(".");
  let current: unknown = obj;
  
  for (const key of keys) {
    if (current && typeof current === "object" && key in current) {
      current = (current as Record<string, unknown>)[key];
    } else {
      return undefined;
    }
  }
  
  return typeof current === "string" ? current : undefined;
}

function interpolate(template: string, params?: Record<string, string | number>): string {
  if (!params) return template;
  return template.replace(/\{{1,2}(\w+)\}{1,2}/g, (_, key) => {
    return params[key]?.toString() ?? `{${key}}`;
  });
}

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<Language>(getPreferredLanguage);
  const [translations, setTranslations] = useState<TranslationModules>(() => loadedTranslations() ?? NO_TRANSLATIONS);
  const [isLoading, setIsLoading] = useState(() => loadedTranslations() === null);

  // All four language packs are fetched once, up front: switching language is
  // then a pure state update, so the whole UI re-renders instantly with no
  // network round-trip.
  useEffect(() => {
    if (!isLoading) return;
    let cancelled = false;
    void preloadTranslations().then((all) => {
      if (cancelled) return;
      setTranslations(all);
      setIsLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [isLoading]);

  // Keep the document language in sync (screen readers, spellcheck, hyphenation).
  useEffect(() => {
    if (typeof document === "undefined") return;
    document.documentElement.lang = LANGUAGE_META[language].htmlLang;
  }, [language]);

  const setLanguage = useCallback((lang: Language, options?: SetLanguageOptions) => {
    setLanguageState(lang);
    if (options?.persist !== false) {
      writePreference(LANGUAGE_STORAGE_KEY, lang);
    }
  }, []);

  const t = useCallback(
    (key: string, params?: Record<string, string | number>): string => {
      const translation = deepGet(translations, `${language}.${key}`) 
        || deepGet(translations, `en.${key}`)
        || key;
      return interpolate(translation as string, params);
    },
    [translations, language]
  );

  return (
    <LanguageContext.Provider value={{ language, setLanguage, t, isLoading }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage(): LanguageContextValue {
  const context = useContext(LanguageContext);
  if (!context) {
    throw new Error("useLanguage must be used within a LanguageProvider");
  }
  return context;
}

export { LANGUAGE_LABELS };