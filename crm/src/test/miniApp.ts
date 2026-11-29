import { vi } from "vitest";
import type { TelegramWebApp } from "../telegram/miniApp";

/** A stand-in for `Telegram.WebApp`, installed on `window` for one test. */
export function installMiniApp(overrides: Partial<TelegramWebApp> = {}): TelegramWebApp {
  const app: TelegramWebApp = {
    initData: "query_id=AAH&user=%7B%22id%22%3A1%7D&auth_date=1&hash=abc",
    initDataUnsafe: { user: { id: 1 } },
    version: "8.0",
    platform: "android",
    colorScheme: "light",
    isVersionAtLeast: () => true,
    ready: vi.fn(),
    expand: vi.fn(),
    close: vi.fn(),
    disableVerticalSwipes: vi.fn(),
    setHeaderColor: vi.fn(),
    setBackgroundColor: vi.fn(),
    onEvent: vi.fn(),
    offEvent: vi.fn(),
    BackButton: { show: vi.fn(), hide: vi.fn(), onClick: vi.fn(), offClick: vi.fn() },
    ...overrides,
  };
  window.Telegram = { WebApp: app };
  return app;
}

export function removeMiniApp(): void {
  delete window.Telegram;
}
