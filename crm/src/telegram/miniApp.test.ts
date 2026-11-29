import { afterEach, describe, expect, it, vi } from "vitest";
import {
  TELEGRAM_SDK_URL,
  getMiniApp,
  isTelegramLaunch,
  loadTelegramSdk,
  matchTelegramChrome,
  startMiniApp,
  telegramLanguage,
  toHexColor,
} from "./miniApp";
import { installMiniApp, removeMiniApp } from "../test/miniApp";

afterEach(() => {
  removeMiniApp();
  window.history.replaceState(null, "", "/");
  window.sessionStorage.clear();
  document.head.querySelectorAll(`script[src="${TELEGRAM_SDK_URL}"]`).forEach((node) => node.remove());
  document.documentElement.style.removeProperty("--color-background");
});

describe("isTelegramLaunch", () => {
  it("recognises Telegram's launch fragment", () => {
    window.history.replaceState(null, "", "/tg?as=hr#tgWebAppData=query_id%3DAAH&tgWebAppVersion=8.0");
    expect(isTelegramLaunch()).toBe(true);
  });

  it("stays a Mini App after a reload (the SDK keeps its parameters)", () => {
    window.sessionStorage.setItem("__telegram__initParams", "{}");
    expect(isTelegramLaunch()).toBe(true);
  });

  it("is false for a regular visit, even with an unrelated fragment", () => {
    window.history.replaceState(null, "", "/dashboard#section-tgWebAppData=1");
    expect(isTelegramLaunch()).toBe(false);
  });
});

describe("getMiniApp", () => {
  it("needs signed launch data: the SDK alone is not a Mini App", () => {
    expect(getMiniApp()).toBeNull();
    installMiniApp({ initData: "" });
    expect(getMiniApp()).toBeNull();
    const app = installMiniApp();
    expect(getMiniApp()).toBe(app);
  });
});

describe("loadTelegramSdk", () => {
  it("loads the script once and resolves with the bridge", async () => {
    const pending = loadTelegramSdk();
    const script = document.head.querySelector<HTMLScriptElement>(`script[src="${TELEGRAM_SDK_URL}"]`);
    expect(script).not.toBeNull();
    const app = installMiniApp();
    script?.onload?.(new Event("load"));
    await expect(pending).resolves.toBe(app);
    // Already there: no second script.
    await expect(loadTelegramSdk()).resolves.toBe(app);
    expect(document.head.querySelectorAll(`script[src="${TELEGRAM_SDK_URL}"]`)).toHaveLength(1);
  });

  it("resolves null when the script cannot load, so the site still starts", async () => {
    const pending = loadTelegramSdk();
    document.head.querySelector<HTMLScriptElement>(`script[src="${TELEGRAM_SDK_URL}"]`)?.onerror?.(new Event("error"));
    await expect(pending).resolves.toBeNull();
  });

  it("gives up after a timeout", async () => {
    vi.useFakeTimers();
    try {
      const pending = loadTelegramSdk();
      vi.advanceTimersByTime(5000);
      await expect(pending).resolves.toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("telegramLanguage", () => {
  it.each([
    ["uz", "uz"],
    ["ru", "ru"],
    ["en-US", "en"],
    ["de", null],
    [undefined, null],
  ])("maps %s to %s", (code, expected) => {
    installMiniApp({ initDataUnsafe: { user: { id: 1, language_code: code } } });
    expect(telegramLanguage()).toBe(expected);
  });
});

describe("colors", () => {
  it("converts CSS colors to the hex Telegram accepts", () => {
    expect(toHexColor("rgb(11, 11, 13)")).toBe("#0b0b0d");
    expect(toHexColor("rgba(250, 250, 249, 1)")).toBe("#fafaf9");
    expect(toHexColor("#FAFAF9")).toBe("#fafaf9");
    expect(toHexColor("transparent")).toBeNull();
  });

  it("paints Telegram's header in the page background", () => {
    document.documentElement.style.setProperty("--color-background", "#0b0b0d");
    const app = installMiniApp();
    matchTelegramChrome(app);
    expect(app.setHeaderColor).toHaveBeenCalledWith("#0b0b0d");
    expect(app.setBackgroundColor).toHaveBeenCalledWith("#0b0b0d");
  });

  it("leaves old clients alone", () => {
    document.documentElement.style.setProperty("--color-background", "#0b0b0d");
    const app = installMiniApp({ isVersionAtLeast: () => false });
    matchTelegramChrome(app);
    expect(app.setHeaderColor).not.toHaveBeenCalled();
  });
});

describe("startMiniApp", () => {
  it("signals ready, expands and keeps swipes for scrolling", () => {
    const app = installMiniApp();
    startMiniApp(app);
    expect(app.ready).toHaveBeenCalled();
    expect(app.expand).toHaveBeenCalled();
    expect(app.disableVerticalSwipes).toHaveBeenCalled();
  });
});
