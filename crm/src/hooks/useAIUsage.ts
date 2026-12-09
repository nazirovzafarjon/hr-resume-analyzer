import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "../auth/tokenStorage";
import { getAIUsage } from "../services/settingsService";
import type { AIUsage, AIUsageQuota } from "../types/user";

/**
 * One shared copy of this month's AI limits: the header indicator, the
 * dashboard card and the AI buttons (job analysis, CV upload, CV check) read
 * the same data.
 *
 * - Fresh enough: loaded when the first user mounts, every two minutes while
 *   the tab is visible (candidates' applications are analysed in the
 *   background and use the limit too), when the tab becomes visible again,
 *   and right after an AI action (`refreshAIUsage()`).
 * - One request at a time; a refresh asked for meanwhile runs right after,
 *   so an older answer never replaces a newer one.
 * - `resetAIUsage()` (sign-in, sign-out, workspace switch) drops the data and
 *   ignores any answer still on its way for the previous session.
 * - The server checks the limit again on every AI call: this copy only lets
 *   the CRM explain the cost and switch a button off before HR clicks it.
 */

export const AI_USAGE_POLL_MS = 120_000;
const VISIBLE_REFRESH_AFTER_MS = 30_000;

export type AIUsageState = {
  usage: AIUsage | null;
  /** True until the first answer (or failure) for this session. */
  loading: boolean;
};

const INITIAL_STATE: AIUsageState = { usage: null, loading: true };

let state: AIUsageState = INITIAL_STATE;
const listeners = new Set<() => void>();
let users = 0;
let timer: ReturnType<typeof setInterval> | null = null;
let pending: Promise<void> | null = null;
let queued = false;
let generation = 0;
let lastFetchedAt = 0;

function update(next: Partial<AIUsageState>): void {
  state = { ...state, ...next };
  listeners.forEach((listener) => listener());
}

/** Load the limits now; if a load is running, load once more after it. */
export function refreshAIUsage(): Promise<void> {
  if (pending) {
    queued = true;
    return pending;
  }
  if (!getToken()) return Promise.resolve();
  const session = generation;
  lastFetchedAt = Date.now();
  // Started inside a promise: even a synchronous failure ends up below.
  const request = Promise.resolve().then(getAIUsage).then(
    (usage) => {
      if (session === generation) update({ usage, loading: false });
    },
    () => {
      // Keep the last known numbers; the indicator hides while there are none.
      if (session === generation) update({ loading: false });
    },
  );
  const run: Promise<void> = request.then(() => {
    // A reset may have started a newer session's request meanwhile: keep it.
    if (pending === run) pending = null;
    if (queued && session === generation) {
      queued = false;
      return refreshAIUsage();
    }
    return undefined;
  });
  pending = run;
  return run;
}

/** Forget the limits (another session or account is starting). */
export function resetAIUsage(): void {
  generation += 1;
  pending = null;
  queued = false;
  lastFetchedAt = 0;
  update(INITIAL_STATE);
}

function tick(): void {
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  void refreshAIUsage();
}

function handleVisibility(): void {
  if (document.visibilityState !== "visible") return;
  if (Date.now() - lastFetchedAt >= VISIBLE_REFRESH_AFTER_MS) void refreshAIUsage();
}

function start(): void {
  users += 1;
  if (users > 1) return;
  if (state.usage === null || Date.now() - lastFetchedAt >= VISIBLE_REFRESH_AFTER_MS) {
    void refreshAIUsage();
  }
  timer = setInterval(tick, AI_USAGE_POLL_MS);
  document.addEventListener("visibilitychange", handleVisibility);
}

function stop(): void {
  users = Math.max(0, users - 1);
  if (users > 0) return;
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

function snapshot(): AIUsageState {
  return state;
}

/** This month's AI limits, kept fresh while a component using them is mounted. */
export function useAIUsage({ enabled = true }: { enabled?: boolean } = {}): AIUsageState {
  useEffect(() => {
    if (!enabled) return;
    start();
    return stop;
  }, [enabled]);
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

// ---------------------------------------------------------------------------
// What the numbers mean for one action
// ---------------------------------------------------------------------------

/** Remaining as shown to people: "16.5", "3", never "16.500000001". */
export function formatQuota(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/**
 * How many of an action fit in what is left: `null` when unlimited (own key,
 * or no limit configured), `0` when the limit is used up.
 */
export function actionsLeft(quota: AIUsage["cv_checks"], cost: number): number | null {
  if (!quota || quota.remaining === null || quota.limit === null) return null;
  return cost > 0 ? Math.floor(quota.remaining / cost + 1e-9) : null;
}

/** "low" from 20% left (or the last one), "empty" at nothing left. */
export function quotaLevel(quota: AIUsageQuota | null | undefined): "ok" | "low" | "empty" {
  if (!quota || quota.limit === null || quota.remaining === null) return "ok";
  if (quota.remaining <= 0) return "empty";
  return quota.remaining <= Math.max(1, quota.limit * 0.2) ? "low" : "ok";
}
