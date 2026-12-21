import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "../auth/tokenStorage";
import {
  deleteReadNotifications,
  fetchNotificationSummary,
  markAllNotificationsRead,
  markNotificationRead,
} from "../services/notificationsService";
import type { NotificationItem, NotificationSummary } from "../types/notification";

/**
 * One shared source for the notification inbox: the sidebar badges, the
 * header bell and its pop-ups read the same data, and however many
 * components use it there is a single refresh timer.
 *
 * - Live: the HR support stream forwards "your inbox changed" pings, which
 *   call `refreshNotifications()` at once. The 60-second poll is only the
 *   fallback for when the stream is down; it skips ticks while the tab is
 *   hidden or signed out and catches up when the tab becomes visible again.
 * - One request at a time: a refresh asked for while another runs is queued
 *   and runs right after it, so a ping is never lost and a slow, older
 *   answer can never overwrite a newer one.
 * - Arrivals: events newer than anything this session has seen, unread and
 *   not done by the user themselves, are announced to
 *   `subscribeNotificationArrivals` listeners (the bell turns them into
 *   pop-ups). The first answer of a session only sets the baseline.
 * - Read state is optimistic and then replaced by the server's answer; a
 *   failed update reloads the truth instead of guessing.
 * - `resetNotifications()` (sign-in, sign-out, workspace switch) drops the
 *   data, and any answer still on its way for the previous session is ignored.
 */

export const NOTIFICATIONS_POLL_MS = 60_000;
/** Returning to the tab refreshes when the data is at least this old. */
const VISIBLE_REFRESH_AFTER_MS = 30_000;

export type NotificationsState = {
  summary: NotificationSummary | null;
  /** True until the first answer (or failure) for this session. */
  loading: boolean;
  /** The last refresh failed; the previous summary, if any, is kept. */
  error: boolean;
};

type ArrivalListener = (items: NotificationItem[]) => void;

const INITIAL_STATE: NotificationsState = { summary: null, loading: true, error: false };

let state: NotificationsState = INITIAL_STATE;
const listeners = new Set<() => void>();
const arrivalListeners = new Set<ArrivalListener>();
let pollers = 0;
let timer: ReturnType<typeof setInterval> | null = null;
let pending: Promise<unknown> | null = null;
let queued = false;
/** Bumped by reset: answers that belong to an older session are dropped. */
let generation = 0;
let lastFetchedAt = 0;
/** Newest event id this session has seen; null before its first answer. */
let highestSeenId: number | null = null;

function update(next: Partial<NotificationsState>): void {
  state = { ...state, ...next };
  listeners.forEach((listener) => listener());
}

function track<T>(request: Promise<T>): Promise<T> {
  pending = request;
  const settle = () => {
    if (pending === request) pending = null;
  };
  request.then(settle, settle);
  return request;
}

const ignore = () => undefined;

/** Store a server answer and announce what is new since the last one. */
function accept(summary: NotificationSummary): void {
  const newest = summary.notifications[0]?.id ?? 0;
  let arrived: NotificationItem[] = [];
  if (highestSeenId === null) {
    highestSeenId = newest;
  } else {
    const baseline = highestSeenId;
    arrived = summary.notifications.filter((item) => item.id > baseline && !item.is_read && !item.is_own);
    highestSeenId = Math.max(baseline, newest);
  }
  update({ summary, loading: false, error: false });
  if (arrived.length > 0) arrivalListeners.forEach((listener) => listener(arrived));
}

/** Fetch the summary now; if one is already running, run once more after it. */
export function refreshNotifications(): Promise<void> {
  if (pending) {
    queued = true;
    return pending.then(ignore, ignore);
  }
  if (!getToken()) return Promise.resolve();
  const session = generation;
  lastFetchedAt = Date.now();
  const request = track(
    fetchNotificationSummary().then(
      (summary) => {
        if (session === generation) accept(summary);
      },
      () => {
        if (session === generation) update({ loading: false, error: true });
      },
    ),
  );
  return request.then(() => {
    if (queued && session === generation) {
      queued = false;
      return refreshNotifications();
    }
    return undefined;
  });
}

function withItems(
  summary: NotificationSummary,
  change: (item: NotificationItem) => NotificationItem,
  unreadCount: number,
): NotificationSummary {
  return {
    ...summary,
    unread_count: Math.max(0, unreadCount),
    notifications: summary.notifications.map(change),
  };
}

async function settleThenSend(send: () => Promise<NotificationSummary>): Promise<boolean> {
  const session = generation;
  try {
    const fresh = await track(send());
    if (session === generation) accept(fresh);
    return true;
  } catch {
    if (session === generation) void refreshNotifications();
    return false;
  }
}

/**
 * Mark one event read (optimistically, then as the server says). Resolves
 * `true` once the server recorded it; on failure the real state is reloaded.
 */
export async function markNotificationAsRead(id: number): Promise<boolean> {
  if (pending) await pending.then(ignore, ignore);
  if (!getToken()) return false;
  const current = state.summary;
  const target = current?.notifications.find((item) => item.id === id);
  if (current && target && !target.is_read) {
    update({
      summary: withItems(
        current,
        (item) => (item.id === id ? { ...item, is_read: true } : item),
        current.unread_count - 1,
      ),
    });
  }
  return settleThenSend(() => markNotificationRead(id));
}

/**
 * Mark everything up to `upToId` (the newest event shown) read. Events that
 * arrived after the list was drawn stay unread.
 */
export async function markAllNotificationsAsRead(upToId: number): Promise<boolean> {
  if (pending) await pending.then(ignore, ignore);
  if (!getToken()) return false;
  const current = state.summary;
  if (current) {
    const stillUnread = current.notifications.filter((item) => item.id > upToId && !item.is_read).length;
    update({
      summary: withItems(
        current,
        (item) => (item.id <= upToId ? { ...item, is_read: true } : item),
        stillUnread,
      ),
    });
  }
  return settleThenSend(() => markAllNotificationsRead(upToId));
}

/** Delete every read event (optimistically, then as the server says). */
export async function clearReadNotifications(): Promise<boolean> {
  if (pending) await pending.then(ignore, ignore);
  if (!getToken()) return false;
  const current = state.summary;
  if (current) {
    update({ summary: { ...current, notifications: current.notifications.filter((item) => !item.is_read) } });
  }
  return settleThenSend(deleteReadNotifications);
}

/** Be told about events that just arrived (unread, not the user's own). */
export function subscribeNotificationArrivals(listener: ArrivalListener): () => void {
  arrivalListeners.add(listener);
  return () => {
    arrivalListeners.delete(listener);
  };
}

/** Forget the inbox (another session or account is starting). */
export function resetNotifications(): void {
  generation += 1;
  pending = null;
  queued = false;
  lastFetchedAt = 0;
  highestSeenId = null;
  update(INITIAL_STATE);
}

function tick(): void {
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  void refreshNotifications();
}

function handleVisibility(): void {
  if (document.visibilityState !== "visible") return;
  if (Date.now() - lastFetchedAt >= VISIBLE_REFRESH_AFTER_MS) void refreshNotifications();
}

function startPolling(): void {
  pollers += 1;
  if (pollers > 1) return;
  if (state.summary === null || Date.now() - lastFetchedAt >= NOTIFICATIONS_POLL_MS) {
    void refreshNotifications();
  }
  timer = setInterval(tick, NOTIFICATIONS_POLL_MS);
  document.addEventListener("visibilitychange", handleVisibility);
}

function stopPolling(): void {
  pollers = Math.max(0, pollers - 1);
  if (pollers > 0) return;
  if (timer !== null) clearInterval(timer);
  timer = null;
  document.removeEventListener("visibilitychange", handleVisibility);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function snapshot(): NotificationsState {
  return state;
}

/**
 * The shared notification inbox. `enabled` keeps the refresh running while
 * this component is mounted; pass false where the data is not needed (the
 * admin console) so nothing is requested for it.
 */
export function useNotifications({ enabled = true }: { enabled?: boolean } = {}): NotificationsState {
  useEffect(() => {
    if (!enabled) return;
    startPolling();
    return stopPolling;
  }, [enabled]);
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}
