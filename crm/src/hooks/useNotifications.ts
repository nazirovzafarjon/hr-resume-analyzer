import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "../auth/tokenStorage";
import {
  fetchNotificationSummary,
  markNotificationsSeen,
} from "../services/notificationsService";
import type { NotificationSummary } from "../types/notification";

/**
 * One shared source for the notification summary: the sidebar badges and the
 * header bell read the same data, and however many components use it there is
 * a single 60-second refresh timer.
 *
 * - Polling runs only while at least one enabled consumer is mounted (the HR
 *   shell), skips ticks while the tab is hidden or signed out, and catches up
 *   when the tab becomes visible again.
 * - Only one request is in flight at a time: a tick never overlaps a running
 *   refresh or a "mark as read" request, so a slow response can never
 *   overwrite a newer one.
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

const INITIAL_STATE: NotificationsState = { summary: null, loading: true, error: false };

let state: NotificationsState = INITIAL_STATE;
const listeners = new Set<() => void>();
let pollers = 0;
let timer: ReturnType<typeof setInterval> | null = null;
let pending: Promise<unknown> | null = null;
/** Bumped by reset: answers that belong to an older session are dropped. */
let generation = 0;
let lastFetchedAt = 0;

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

/** Fetch the summary now, unless a request is already running (then wait for it). */
export function refreshNotifications(): Promise<void> {
  if (pending) return pending.then(ignore, ignore);
  if (!getToken()) return Promise.resolve();
  const session = generation;
  lastFetchedAt = Date.now();
  return track(
    fetchNotificationSummary().then(
      (summary) => {
        if (session === generation) update({ summary, loading: false, error: false });
      },
      () => {
        if (session === generation) update({ loading: false, error: true });
      },
    ),
  );
}

/**
 * Opening the bell: load the latest events, then mark exactly those as read.
 *
 * `onShown` receives the freshly loaded summary before anything is marked, so
 * the open list can keep highlighting what was new. Resolves `true` once the
 * server has recorded the read state. A failed load or update resolves
 * `false` and leaves the unread count as it was: it never drops on its own.
 */
export async function openNotifications(
  onShown?: (summary: NotificationSummary) => void,
): Promise<boolean> {
  if (pending) await pending.then(ignore, ignore);
  await refreshNotifications();
  const shown = state.error ? null : state.summary;
  if (!shown || !getToken()) return false;
  onShown?.(shown);
  const session = generation;
  try {
    const fresh = await track(markNotificationsSeen(shown.as_of));
    if (session !== generation) return false;
    update({ summary: fresh, loading: false, error: false });
    return true;
  } catch {
    return false;
  }
}

/** Forget the summary (another session or account is starting). */
export function resetNotifications(): void {
  generation += 1;
  pending = null;
  lastFetchedAt = 0;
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
 * The shared notification summary. `enabled` keeps the 60-second refresh
 * running while this component is mounted; pass false where the data is not
 * needed (the admin console) so nothing is requested for it.
 */
export function useNotifications({ enabled = true }: { enabled?: boolean } = {}): NotificationsState {
  useEffect(() => {
    if (!enabled) return;
    startPolling();
    return stopPolling;
  }, [enabled]);
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}
