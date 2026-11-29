/**
 * Telegram Mini App support: the CRM opened inside Telegram from the bot.
 *
 * Telegram starts the page with its launch parameters in the URL fragment
 * (`#tgWebAppData=…`). Telegram's SDK script turns them into
 * `window.Telegram.WebApp` and talks to the Telegram client (back button,
 * colors, closing). The SDK is loaded only for such launches, so a regular
 * browser visit never downloads a third-party script.
 *
 * `initData` is the signed proof of the Telegram user; the backend checks
 * its signature before it trusts any of it (see the API's
 * services/telegram/webapp.py). `initDataUnsafe` is the same data unchecked:
 * fine for cosmetics such as the language, never for decisions.
 */

export type TelegramColorScheme = "light" | "dark";

/** The part of `Telegram.WebApp` the CRM uses. */
export type TelegramWebApp = {
  initData: string;
  initDataUnsafe: { user?: { id: number; language_code?: string } };
  version: string;
  platform: string;
  colorScheme: TelegramColorScheme;
  isVersionAtLeast: (version: string) => boolean;
  ready: () => void;
  expand: () => void;
  close: () => void;
  disableVerticalSwipes?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  onEvent: (event: string, handler: () => void) => void;
  offEvent: (event: string, handler: () => void) => void;
  BackButton: {
    show: () => void;
    hide: () => void;
    onClick: (handler: () => void) => void;
    offClick: (handler: () => void) => void;
  };
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

export const TELEGRAM_SDK_URL = "https://telegram.org/js/telegram-web-app.js";
/** The SDK keeps the launch parameters here, so a reload stays a Mini App. */
const SDK_LAUNCH_KEY = "__telegram__initParams";
const SDK_TIMEOUT_MS = 5000;

function readSession(key: string): string | null {
  try {
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

/** True when Telegram opened this page (known before the SDK has loaded). */
export function isTelegramLaunch(): boolean {
  return /(^#|&)tgWebApp(Data|Platform|Version)=/.test(window.location.hash) || readSession(SDK_LAUNCH_KEY) !== null;
}

/**
 * The Mini App bridge, or null in a regular browser. The SDK defines
 * `Telegram.WebApp` even outside Telegram, so an empty `initData` means "not
 * a Mini App".
 */
export function getMiniApp(): TelegramWebApp | null {
  const app = window.Telegram?.WebApp;
  return app && app.initData ? app : null;
}

export function isMiniApp(): boolean {
  return getMiniApp() !== null;
}

/**
 * True inside Telegram's mobile in-app browser even when the launch data is
 * gone: Telegram injects this bridge object into every page it opens. Happens
 * when something in between (such as ngrok's free-plan notice page) reloaded
 * the page without Telegram's URL fragment.
 */
export function isTelegramWebview(): boolean {
  return "TelegramWebviewProxy" in window;
}

/**
 * Load Telegram's SDK once. Resolves with the bridge, or null when it cannot
 * be loaded in time: the CRM then simply runs as a website.
 */
export function loadTelegramSdk(): Promise<TelegramWebApp | null> {
  if (window.Telegram?.WebApp) return Promise.resolve(getMiniApp());
  return new Promise((resolve) => {
    const script = document.createElement("script");
    const timer = window.setTimeout(() => resolve(null), SDK_TIMEOUT_MS);
    const finish = () => {
      window.clearTimeout(timer);
      resolve(getMiniApp());
    };
    script.src = TELEGRAM_SDK_URL;
    script.async = true;
    script.onload = finish;
    script.onerror = finish;
    document.head.appendChild(script);
  });
}

/** The Telegram user's language when it is one the CRM speaks. */
export function telegramLanguage(): "uz" | "ru" | "en" | null {
  const code = getMiniApp()?.initDataUnsafe.user?.language_code?.toLowerCase() ?? "";
  const base = code.split("-")[0];
  return base === "uz" || base === "ru" || base === "en" ? base : null;
}

/** `rgb(…)`/`rgba(…)` → `#rrggbb`, the only color format Telegram accepts. */
export function toHexColor(color: string): string | null {
  const match = color.match(/^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/i);
  if (!match) return /^#[0-9a-f]{6}$/i.test(color) ? color.toLowerCase() : null;
  return `#${match
    .slice(1, 4)
    .map((part) => Number(part).toString(16).padStart(2, "0"))
    .join("")}`;
}

/**
 * Paint Telegram's header and background in the CRM's page color, so the
 * app does not look like a website framed by Telegram's own theme.
 */
export function matchTelegramChrome(app: TelegramWebApp): void {
  if (!app.isVersionAtLeast("6.1")) return;
  // The theme variable switches with data-theme at once; the body color
  // would still be mid-transition right after a theme change.
  const color = toHexColor(
    window.getComputedStyle(document.documentElement).getPropertyValue("--color-background").trim(),
  );
  if (!color) return;
  try {
    app.setHeaderColor?.(color);
    app.setBackgroundColor?.(color);
  } catch {
    // Older clients reject some colors; their default look is fine.
  }
}

/**
 * First-paint setup: tell Telegram the app is ready, use the full height and
 * keep vertical swipes for scrolling (not for closing the app by accident).
 */
export function startMiniApp(app: TelegramWebApp): void {
  app.ready();
  app.expand();
  if (app.isVersionAtLeast("7.7")) app.disableVerticalSwipes?.();
}
