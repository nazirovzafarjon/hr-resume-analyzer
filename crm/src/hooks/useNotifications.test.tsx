import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import { clearToken, saveTokens } from "../auth/tokenStorage";
import { fakeJwt } from "../test/utils";
import type { NotificationItem, NotificationSummary } from "../types/notification";

vi.mock("../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
  markNotificationRead: vi.fn(),
  markAllNotificationsRead: vi.fn(),
}));

import {
  fetchNotificationSummary,
  markAllNotificationsRead,
  markNotificationRead,
} from "../services/notificationsService";
import {
  NOTIFICATIONS_POLL_MS,
  markAllNotificationsAsRead,
  markNotificationAsRead,
  refreshNotifications,
  resetNotifications,
  subscribeNotificationArrivals,
  useNotifications,
} from "./useNotifications";

const fetchSummary = vi.mocked(fetchNotificationSummary);
const markRead = vi.mocked(markNotificationRead);
const markAll = vi.mocked(markAllNotificationsRead);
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
    notifications: [],
    has_more: false,
    ...overrides,
  };
}

function event(id: number, overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id,
    type: "application_received",
    created_at: "2026-12-07T10:00:00Z",
    is_read: false,
    is_own: false,
    actor_name: null,
    job_id: 1,
    application_id: id,
    interview_id: null,
    data: { candidate_name: `Candidate ${id}`, position: "QA" },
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
  markRead.mockReset();
  markAll.mockReset();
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

  it("never overlaps a slow request, and catches up once after it", async () => {
    const slow = deferred<NotificationSummary>();
    fetchSummary.mockReturnValueOnce(slow.promise);
    renderHook(() => useNotifications());
    await act(() => vi.advanceTimersByTimeAsync(NOTIFICATIONS_POLL_MS * 2));
    expect(fetchSummary).toHaveBeenCalledTimes(1);

    slow.resolve(summary());
    await flush();
    // Two skipped ticks become a single follow-up request.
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

describe("live refresh", () => {
  it("a ping during a running request is not lost", async () => {
    const slow = deferred<NotificationSummary>();
    fetchSummary.mockReturnValueOnce(slow.promise);
    const { result } = renderHook(() => useNotifications());
    await flush();

    fetchSummary.mockResolvedValue(summary({ unread_count: 5 }));
    void refreshNotifications();
    void refreshNotifications();
    slow.resolve(summary({ unread_count: 2 }));
    await flush();
    expect(fetchSummary).toHaveBeenCalledTimes(2);
    expect(result.current.summary?.unread_count).toBe(5);
  });
});

describe("arrivals", () => {
  it("announces new unread events from others, never the first load", async () => {
    const arrived: number[][] = [];
    const unsubscribe = subscribeNotificationArrivals((items) => arrived.push(items.map((i) => i.id)));
    fetchSummary.mockResolvedValue(summary({ notifications: [event(3)] }));
    renderHook(() => useNotifications());
    await flush();
    expect(arrived).toEqual([]);

    fetchSummary.mockResolvedValue(
      summary({
        notifications: [
          event(7),
          event(6, { is_own: true }),
          event(5, { is_read: true }),
          event(4),
          event(3),
        ],
      }),
    );
    await act(() => refreshNotifications());
    expect(arrived).toEqual([[7, 4]]);

    // The same list again announces nothing.
    await act(() => refreshNotifications());
    expect(arrived).toEqual([[7, 4]]);
    unsubscribe();
  });

  it("starts over after a reset", async () => {
    const arrived: number[][] = [];
    subscribeNotificationArrivals((items) => arrived.push(items.map((i) => i.id)));
    fetchSummary.mockResolvedValue(summary({ notifications: [event(3)] }));
    renderHook(() => useNotifications());
    await flush();

    act(() => resetNotifications());
    fetchSummary.mockResolvedValue(summary({ notifications: [event(9), event(3)] }));
    await act(() => refreshNotifications());
    // A new session's first answer is a baseline, not a burst of pop-ups.
    expect(arrived).toEqual([]);
  });
});

describe("read state", () => {
  it("marks one read at once, then takes the server's answer", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 2, notifications: [event(2), event(1)] }));
    const { result } = renderHook(() => useNotifications());
    await flush();

    const answer = deferred<NotificationSummary>();
    markRead.mockReturnValueOnce(answer.promise);
    let done: Promise<boolean> | undefined;
    act(() => {
      done = markNotificationAsRead(2);
    });
    await flush();
    expect(result.current.summary?.unread_count).toBe(1);
    expect(result.current.summary?.notifications[0]?.is_read).toBe(true);

    answer.resolve(summary({ unread_count: 1, notifications: [event(2, { is_read: true }), event(1)] }));
    await flush();
    expect(await done).toBe(true);
    expect(markRead).toHaveBeenCalledWith(2);
  });

  it("reloads the truth when marking fails", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 2, notifications: [event(2), event(1)] }));
    const { result } = renderHook(() => useNotifications());
    await flush();
    markRead.mockRejectedValue(new Error("500"));

    let ok: boolean | undefined;
    await act(async () => {
      ok = await markNotificationAsRead(2);
    });
    await flush();
    expect(ok).toBe(false);
    expect(result.current.summary?.unread_count).toBe(2);
    expect(result.current.summary?.notifications[0]?.is_read).toBe(false);
  });

  it("marks all up to the newest shown, leaving newer ones unread", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 3, notifications: [event(3), event(2), event(1)] }));
    const { result } = renderHook(() => useNotifications());
    await flush();
    markAll.mockReturnValueOnce(new Promise(() => undefined));

    act(() => {
      void markAllNotificationsAsRead(2);
    });
    await flush();
    expect(markAll).toHaveBeenCalledWith(2);
    expect(result.current.summary?.unread_count).toBe(1);
    expect(result.current.summary?.notifications.map((item) => item.is_read)).toEqual([false, true, true]);
  });

  it("does nothing when signed out", async () => {
    clearToken();
    expect(await markNotificationAsRead(1)).toBe(false);
    expect(await markAllNotificationsAsRead(1)).toBe(false);
    expect(markRead).not.toHaveBeenCalled();
    expect(markAll).not.toHaveBeenCalled();
  });
});
