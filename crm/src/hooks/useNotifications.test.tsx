import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import { clearToken, saveTokens } from "../auth/tokenStorage";
import { fakeJwt } from "../test/utils";
import type { NotificationSummary } from "../types/notification";

vi.mock("../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
  markNotificationsSeen: vi.fn(),
}));

import { fetchNotificationSummary, markNotificationsSeen } from "../services/notificationsService";
import {
  NOTIFICATIONS_POLL_MS,
  openNotifications,
  resetNotifications,
  useNotifications,
} from "./useNotifications";

const fetchSummary = vi.mocked(fetchNotificationSummary);
const markSeen = vi.mocked(markNotificationsSeen);
let setIntervalSpy: ReturnType<typeof vi.spyOn>;
let clearIntervalSpy: ReturnType<typeof vi.spyOn>;

/** Polling timers started and not yet cleared. */
function liveTimers(): number {
  return setIntervalSpy.mock.calls.length - clearIntervalSpy.mock.calls.length;
}

function summary(overrides: Partial<NotificationSummary> = {}): NotificationSummary {
  return {
    new_applications_count: 3,
    upcoming_interviews_count: 1,
    unread_count: 2,
    as_of: "2026-12-01T10:00:00Z",
    notifications: [],
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setVisibility(value: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { value, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

/** Let resolved mocks settle without moving the clock. */
async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  setIntervalSpy = vi.spyOn(globalThis, "setInterval");
  clearIntervalSpy = vi.spyOn(globalThis, "clearInterval");
  resetNotifications();
  fetchSummary.mockReset();
  markSeen.mockReset();
  fetchSummary.mockResolvedValue(summary());
  saveTokens(fakeJwt({ role: "user" }), "refresh");
  setVisibility("visible");
});

afterEach(() => {
  cleanup(); // unmount first: the store's timer must stop on the fake clock
  vi.restoreAllMocks();
  vi.useRealTimers();
  clearToken();
});

describe("notification polling", () => {
  it("loads at once, then refreshes every 60 seconds", async () => {
    const { result } = renderHook(() => useNotifications());
    await flush();
    expect(fetchSummary).toHaveBeenCalledTimes(1);
    expect(result.current.summary?.new_applications_count).toBe(3);
    expect(result.current.loading).toBe(false);

    fetchSummary.mockResolvedValue(summary({ new_applications_count: 4 }));
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS - 1));
    expect(fetchSummary).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(fetchSummary).toHaveBeenCalledTimes(2);
    expect(result.current.summary?.new_applications_count).toBe(4);
  });

  it("stops when the last consumer unmounts", async () => {
    const { unmount } = renderHook(() => useNotifications());
    await flush();
    unmount();
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS * 3));
    expect(fetchSummary).toHaveBeenCalledTimes(1);
    expect(liveTimers()).toBe(0);
  });

  it("shares one timer between the sidebar and the bell", async () => {
    const sidebar = renderHook(() => useNotifications());
    const bell = renderHook(() => useNotifications());
    await flush();
    expect(fetchSummary).toHaveBeenCalledTimes(1);
    expect(liveTimers()).toBe(1);

    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS));
    expect(fetchSummary).toHaveBeenCalledTimes(2);
    expect(sidebar.result.current.summary).toBe(bell.result.current.summary);

    sidebar.unmount();
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS));
    expect(fetchSummary).toHaveBeenCalledTimes(3);
    bell.unmount();
    expect(liveTimers()).toBe(0);
  });

  it("never overlaps a slow request", async () => {
    const slow = deferred<NotificationSummary>();
    fetchSummary.mockReturnValueOnce(slow.promise);
    renderHook(() => useNotifications());
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS * 2));
    expect(fetchSummary).toHaveBeenCalledTimes(1);

    slow.resolve(summary());
    await flush();
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS));
    expect(fetchSummary).toHaveBeenCalledTimes(2);
  });

  it("skips ticks in a hidden tab and catches up when it is shown", async () => {
    renderHook(() => useNotifications());
    await flush();
    setVisibility("hidden");
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS * 2));
    expect(fetchSummary).toHaveBeenCalledTimes(1);

    act(() => setVisibility("visible"));
    await flush();
    expect(fetchSummary).toHaveBeenCalledTimes(2);
  });

  it("requests nothing when disabled or signed out", async () => {
    renderHook(() => useNotifications({ enabled: false }));
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS));
    expect(fetchSummary).not.toHaveBeenCalled();
    expect(liveTimers()).toBe(0);

    clearToken();
    renderHook(() => useNotifications());
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS * 2));
    expect(fetchSummary).not.toHaveBeenCalled();
  });

  it("keeps the last summary when a refresh fails", async () => {
    const { result } = renderHook(() => useNotifications());
    await flush();
    fetchSummary.mockRejectedValue(new Error("offline"));
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS));
    expect(result.current.error).toBe(true);
    expect(result.current.summary?.unread_count).toBe(2);
  });

  it("drops an answer that arrives after sign-out", async () => {
    const late = deferred<NotificationSummary>();
    fetchSummary.mockReturnValueOnce(late.promise);
    const { result } = renderHook(() => useNotifications());
    await flush();

    act(() => resetNotifications());
    late.resolve(summary({ unread_count: 9 }));
    await flush();
    expect(result.current.summary).toBeNull();
  });
});

describe("opening the bell", () => {
  it("loads the latest events, then marks exactly those as read", async () => {
    const shown = summary({ unread_count: 2, as_of: "2026-12-01T10:05:00Z" });
    fetchSummary.mockResolvedValue(shown);
    markSeen.mockResolvedValue(summary({ unread_count: 0, as_of: "2026-12-01T10:05:01Z" }));
    const { result } = renderHook(() => useNotifications());
    await flush();

    const onShown = vi.fn();
    let marked: boolean | undefined;
    await act(async () => {
      marked = await openNotifications(onShown);
    });
    expect(marked).toBe(true);
    expect(fetchSummary).toHaveBeenCalledTimes(2); // fresh list on open
    expect(onShown).toHaveBeenCalledWith(shown);
    expect(markSeen).toHaveBeenCalledWith("2026-12-01T10:05:00Z");
    expect(result.current.summary?.unread_count).toBe(0);
  });

  it("keeps the unread count when marking fails", async () => {
    markSeen.mockRejectedValue(new Error("500"));
    const { result } = renderHook(() => useNotifications());
    await flush();

    let marked: boolean | undefined;
    await act(async () => {
      marked = await openNotifications();
    });
    expect(marked).toBe(false);
    expect(result.current.summary?.unread_count).toBe(2);
  });

  it("marks nothing when the list could not be loaded", async () => {
    const { result } = renderHook(() => useNotifications());
    await flush();
    fetchSummary.mockRejectedValue(new Error("offline"));

    let marked: boolean | undefined;
    await act(async () => {
      marked = await openNotifications();
    });
    expect(marked).toBe(false);
    expect(markSeen).not.toHaveBeenCalled();
    expect(result.current.summary?.unread_count).toBe(2);
  });

  it("is not overwritten by a poll that started before it", async () => {
    const slowPoll = deferred<NotificationSummary>();
    const { result } = renderHook(() => useNotifications());
    await flush();

    fetchSummary.mockReturnValueOnce(slowPoll.promise);
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS)); // poll in flight
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    fetchSummary.mockResolvedValue(summary({ unread_count: 2 }));

    let opening: Promise<boolean> | undefined;
    act(() => {
      opening = openNotifications();
    });
    slowPoll.resolve(summary({ unread_count: 5 }));
    await act(async () => {
      await opening;
    });
    expect(result.current.summary?.unread_count).toBe(0);
  });
});
