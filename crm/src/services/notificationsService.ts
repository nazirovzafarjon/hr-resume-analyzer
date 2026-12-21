import { apiRequest } from "./apiClient";
import {
  NOTIFICATION_TYPES,
  type NotificationData,
  type NotificationItem,
  type NotificationPage,
  type NotificationSummary,
  type NotificationType,
} from "../types/notification";

/*
 * The response is treated as untrusted input: every field is checked before
 * it reaches the UI, unknown event types (from a newer backend) are skipped,
 * and nothing in it is ever used as a URL; routes are built from the type and
 * a positive integer id (see notificationTarget).
 */

const MAX_TEXT = 200;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isTimestamp(value: unknown): value is string {
  return typeof value === "string" && !Number.isNaN(Date.parse(value));
}

function count(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

function optionalId(value: unknown): number | null {
  return isId(value) ? value : null;
}

function isNotificationType(value: unknown): value is NotificationType {
  return (NOTIFICATION_TYPES as readonly unknown[]).includes(value);
}

function parseData(raw: unknown): NotificationData {
  if (!isRecord(raw)) return {};
  const data: NotificationData = {};
  for (const key of ["candidate_name", "position", "company", "field", "status"] as const) {
    const value = raw[key];
    if (typeof value === "string" && value.trim()) data[key] = value.trim().slice(0, MAX_TEXT);
  }
  for (const key of ["score", "total", "succeeded", "failed"] as const) {
    const value = raw[key];
    if (typeof value === "number" && Number.isFinite(value) && value >= 0) {
      data[key] = Math.round(value);
    }
  }
  if (data.score !== undefined) data.score = Math.min(100, data.score);
  if (isTimestamp(raw.scheduled_at)) data.scheduled_at = raw.scheduled_at;
  return data;
}

/** One validated event, or null when it is not one this client can show. */
export function parseNotificationItem(raw: unknown): NotificationItem | null {
  if (!isRecord(raw)) return null;
  const { id, type, created_at } = raw;
  if (!isId(id) || !isNotificationType(type) || !isTimestamp(created_at)) return null;
  return {
    id,
    type,
    created_at,
    is_read: raw.is_read === true,
    is_own: raw.is_own === true,
    actor_name:
      typeof raw.actor_name === "string" && raw.actor_name.trim()
        ? raw.actor_name.trim().slice(0, MAX_TEXT)
        : null,
    job_id: optionalId(raw.job_id),
    application_id: optionalId(raw.application_id),
    interview_id: optionalId(raw.interview_id),
    data: parseData(raw.data),
  };
}

function parseItems(raw: unknown): NotificationItem[] {
  const seen = new Set<number>();
  const items: NotificationItem[] = [];
  for (const entry of Array.isArray(raw) ? raw : []) {
    const item = parseNotificationItem(entry);
    if (item && !seen.has(item.id)) {
      seen.add(item.id);
      items.push(item);
    }
  }
  // Newest first, whatever order the server used.
  return items.sort((a, b) => b.id - a.id);
}

/** Validate a summary from the API; throws when it is not one. */
export function parseNotificationSummary(raw: unknown): NotificationSummary {
  if (!isRecord(raw) || !Array.isArray(raw.notifications)) {
    throw new Error("Unexpected notifications response");
  }
  return {
    new_applications_count: count(raw.new_applications_count),
    upcoming_interviews_count: count(raw.upcoming_interviews_count),
    unread_count: count(raw.unread_count),
    notifications: parseItems(raw.notifications),
    has_more: raw.has_more === true,
  };
}

/** Validate a page of older events; throws when it is not one. */
export function parseNotificationPage(raw: unknown): NotificationPage {
  if (!isRecord(raw) || !Array.isArray(raw.notifications)) {
    throw new Error("Unexpected notifications response");
  }
  return { notifications: parseItems(raw.notifications), has_more: raw.has_more === true };
}

/*
 * Every request here is `background`: the bell shows its own progress (badge,
 * skeleton, "Loading…", optimistic read state), so none of them should also
 * flash the global progress bar, and the 60 s poll must never do so.
 */

/** Badge counts, unread count and the newest events for the signed-in HR user. */
export async function fetchNotificationSummary(): Promise<NotificationSummary> {
  return parseNotificationSummary(
    await apiRequest<unknown>("/notifications/summary", { auth: true, background: true }),
  );
}

/** Events older than `beforeId` (the oldest one shown), newest first. */
export async function fetchNotificationPage(beforeId: number, limit = 20): Promise<NotificationPage> {
  const params = new URLSearchParams({ before_id: String(beforeId), limit: String(limit) });
  return parseNotificationPage(
    await apiRequest<unknown>(`/notifications?${params.toString()}`, { auth: true, background: true }),
  );
}

/** Mark one event read; resolves with the fresh summary. */
export async function markNotificationRead(id: number): Promise<NotificationSummary> {
  if (!isId(id)) throw new Error("Invalid notification id");
  return parseNotificationSummary(
    await apiRequest<unknown>(`/notifications/${id}/read`, {
      method: "POST",
      auth: true,
      background: true,
    }),
  );
}

/**
 * Mark every event up to `upToId` (the newest one shown) read; resolves with
 * the fresh summary. Events that arrived after the list was drawn stay unread.
 */
export async function markAllNotificationsRead(upToId: number): Promise<NotificationSummary> {
  if (!isId(upToId)) throw new Error("Invalid notification id");
  return parseNotificationSummary(
    await apiRequest<unknown>("/notifications/read-all", {
      method: "POST",
      auth: true,
      background: true,
      body: { up_to_id: upToId },
    }),
  );
}

/** Delete every read event ("Clear all"); resolves with the fresh summary. */
export async function deleteReadNotifications(): Promise<NotificationSummary> {
  return parseNotificationSummary(
    await apiRequest<unknown>("/notifications/read", { method: "DELETE", auth: true, background: true }),
  );
}

/** Visual family of an event: drives its icon colour. */
export type NotificationTone = "info" | "success" | "warning" | "danger" | "ai" | "brand" | "neutral";

const TONES: Record<NotificationType, NotificationTone> = {
  application_received: "info",
  application_created: "info",
  application_status_changed: "brand",
  application_updated: "neutral",
  application_deleted: "danger",
  candidate_converted: "success",
  ai_analysis_completed: "ai",
  ai_analysis_failed: "danger",
  ai_batch_started: "ai",
  ai_batch_completed: "ai",
  job_created: "brand",
  job_updated: "neutral",
  job_deleted: "danger",
  interview_scheduled: "warning",
  interview_rescheduled: "warning",
  interview_updated: "neutral",
  interview_completed: "success",
  interview_cancelled: "danger",
  interview_deleted: "danger",
  interview_upcoming: "warning",
  password_changed: "danger",
  telegram_linked: "info",
  telegram_unlinked: "neutral",
};

export function notificationTone(type: NotificationType): NotificationTone {
  return TONES[type];
}

/**
 * The CRM page an event opens, or null when there is nothing left to open
 * (e.g. a deleted vacancy). Built only from the type and validated ids.
 */
export function notificationTarget(item: NotificationItem): string | null {
  const applicationPage = item.application_id !== null ? `/applications/${item.application_id}` : null;
  switch (item.type) {
    case "interview_scheduled":
    case "interview_rescheduled":
    case "interview_updated":
    case "interview_completed":
    case "interview_cancelled":
    case "interview_upcoming":
      return item.interview_id !== null ? `/interviews/${item.interview_id}` : applicationPage;
    case "interview_deleted":
      return applicationPage ?? "/interviews";
    case "candidate_converted":
      return item.application_id !== null ? `/candidates/${item.application_id}` : null;
    case "application_received":
    case "application_created":
    case "application_status_changed":
    case "application_updated":
    case "ai_analysis_completed":
    case "ai_analysis_failed":
      return applicationPage;
    case "application_deleted":
      return item.job_id !== null ? `/jobs/${item.job_id}` : "/applications";
    case "ai_batch_started":
    case "ai_batch_completed":
      return "/applications";
    case "job_created":
    case "job_updated":
      return item.job_id !== null ? `/jobs/${item.job_id}` : "/jobs";
    case "job_deleted":
      return "/jobs";
    case "password_changed":
    case "telegram_linked":
    case "telegram_unlinked":
      return "/settings";
  }
}

/** Badge text: nothing for zero, "99+" past 99. */
export function formatBadgeCount(value: number | null | undefined): string | null {
  if (!value || value <= 0) return null;
  return value > 99 ? "99+" : String(value);
}
