/**
 * Detects "in-app browsers" (WebViews): the page viewer built into Telegram,
 * Instagram, Facebook, TikTok and similar apps.
 *
 * Google refuses OAuth sign-in there on purpose (`disallowed_useragent`, a
 * phishing defence: the host app can read what is typed into the page). The
 * sign-in popup just closes, which looks like a cancelled login. The CRM uses
 * this check to explain the situation and ask for a real browser instead of
 * showing a "Continue with Google" button that cannot work.
 *
 * Detection is best-effort (user-agent sniffing). A false negative only means
 * the old behaviour (the popup fails); a false positive is avoided by only
 * matching known app tokens and the WebView signatures of iOS and Android.
 */

type DetectInput = {
  userAgent: string;
  /** True when Telegram's WebView bridge object exists on `window`. */
  telegramBridge?: boolean;
};

/** App tokens seen in the user agent of well-known in-app browsers. */
const APP_TOKENS =
  /\b(Telegram|Instagram|FBAN|FBAV|FB_IAB|Messenger|Line|MicroMessenger|Snapchat|musical_ly|BytedanceWebview|TikTok|Twitter|LinkedInApp|Pinterest|WhatsApp|VKClient|OKApp)\b/i;

const IOS_DEVICE = /\b(iPhone|iPad|iPod)\b/;
/** Real iOS browsers all carry one of these; a bare WebView carries none. */
const IOS_BROWSER_TOKENS = /\b(Safari|CriOS|FxiOS|EdgiOS|OPiOS|OPT|DuckDuckGo|YaBrowser)\b/;
const ANDROID_WEBVIEW = /; wv\)/;

/** True for a page opened inside another app's built-in browser. */
export function detectInAppBrowser({ userAgent, telegramBridge = false }: DetectInput): boolean {
  if (telegramBridge) return true;
  if (APP_TOKENS.test(userAgent)) return true;
  if (ANDROID_WEBVIEW.test(userAgent)) return true;
  if (IOS_DEVICE.test(userAgent) && /AppleWebKit/.test(userAgent) && !IOS_BROWSER_TOKENS.test(userAgent)) {
    return true;
  }
  return false;
}

/** Evaluates {@link detectInAppBrowser} for the current window (false off-browser). */
export function isInAppBrowser(): boolean {
  if (typeof window === "undefined" || typeof navigator === "undefined") return false;
  return detectInAppBrowser({
    userAgent: navigator.userAgent,
    telegramBridge: "TelegramWebviewProxy" in window,
  });
}

/**
 * `intent://` link that asks Android to open the current page in the default
 * browser. Returns null elsewhere: iOS has no equivalent, so the user is asked
 * to use the app's own "Open in Safari" menu entry instead.
 */
export function androidBrowserIntentUrl(href: string, userAgent: string): string | null {
  if (!/\bAndroid\b/i.test(userAgent)) return null;
  let url: URL;
  try {
    url = new URL(href);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  const scheme = url.protocol.slice(0, -1);
  return `intent://${url.host}${url.pathname}${url.search}#Intent;scheme=${scheme};action=android.intent.action.VIEW;category=android.intent.category.BROWSABLE;end`;
}
