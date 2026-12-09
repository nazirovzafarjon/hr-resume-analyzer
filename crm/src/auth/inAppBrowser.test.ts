import { describe, expect, it } from "vitest";
import { androidBrowserIntentUrl, detectInAppBrowser } from "./inAppBrowser";

const SAFARI_IOS =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const CHROME_IOS =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/130.0.0.0 Mobile/15E148 Safari/604.1";
const CHROME_ANDROID =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36";
const CHROME_DESKTOP =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36";
// iOS WebViews (Telegram, generic) have no "Safari/" token.
const TELEGRAM_IOS =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148";
const INSTAGRAM_IOS =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 350.0.0.0";
const FACEBOOK_ANDROID =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8 Build/AP1A) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/130.0.0.0 Mobile Safari/537.36 [FB_IAB/FB4A;FBAV/480.0.0.0;]";
const ANDROID_WEBVIEW =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8 Build/AP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/130.0.0.0 Mobile Safari/537.36";

describe("detectInAppBrowser", () => {
  it.each([
    ["Safari on iOS", SAFARI_IOS],
    ["Chrome on iOS", CHROME_IOS],
    ["Chrome on Android", CHROME_ANDROID],
    ["a desktop browser", CHROME_DESKTOP],
    ["an empty user agent", ""],
  ])("lets %s through", (_name, userAgent) => {
    expect(detectInAppBrowser({ userAgent })).toBe(false);
  });

  it.each([
    ["Telegram on iOS (no Safari token)", TELEGRAM_IOS],
    ["Instagram", INSTAGRAM_IOS],
    ["Facebook on Android", FACEBOOK_ANDROID],
    ["a generic Android WebView", ANDROID_WEBVIEW],
  ])("flags %s", (_name, userAgent) => {
    expect(detectInAppBrowser({ userAgent })).toBe(true);
  });

  it("flags Telegram's bridge object whatever the user agent says", () => {
    expect(detectInAppBrowser({ userAgent: CHROME_ANDROID, telegramBridge: true })).toBe(true);
  });
});

describe("androidBrowserIntentUrl", () => {
  it("builds an intent link on Android", () => {
    expect(androidBrowserIntentUrl("https://app.example.dev/login?next=%2Fx", CHROME_ANDROID)).toBe(
      "intent://app.example.dev/login?next=%2Fx#Intent;scheme=https;action=android.intent.action.VIEW;category=android.intent.category.BROWSABLE;end",
    );
  });

  it("has none on iOS or desktop", () => {
    expect(androidBrowserIntentUrl("https://app.example.dev/", TELEGRAM_IOS)).toBeNull();
    expect(androidBrowserIntentUrl("https://app.example.dev/", CHROME_DESKTOP)).toBeNull();
  });

  it("refuses non-http(s) and malformed URLs", () => {
    expect(androidBrowserIntentUrl("javascript:alert(1)", CHROME_ANDROID)).toBeNull();
    expect(androidBrowserIntentUrl("not a url", CHROME_ANDROID)).toBeNull();
  });
});
