import { apiRequest } from "./apiClient";
import {
  NOTIFICATION_TYPES,
  type NotificationItem,
  type NotificationSummary,
  type NotificationType,
} from "../types/notification";

/*
 * The response is treated as untrusted input: every field is checked before
 * it reaches the UI, unknown event types (from a newer backend) are skipped,
 * and nothing in it is ever used as a URL; routes are built from the type and
 * a positive integer id (see notificationTarget).
 */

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

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function isNotificationType(value: unknown): value is NotificationType {
  return (NOTIFICATION_TYPES as readonly unknown[]).includes(value);
}

function parseItem(raw: unknown): NotificationItem | null {
  if (!isRecord(raw)) return null;
  const { id, type, occurred_at, application_id } = raw;
  if (typeof id !== "string" || !id || !isNotificationType(type)) return null;
  if (!isTimestamp(occurred_at) || !isId(application_id)) return null;
  const interviewId = isId(raw.interview_id) ? raw.interview_id : null;
  const scheduledAt = isTimestamp(raw.scheduled_at) ? raw.scheduled_at : null;
  if (type === "interview_upcoming" && (interviewId === null || scheduledAt === null)) return null;
  const score = raw.ai_score;
  return {
    id,
    type,
    occurred_at,
    is_read: raw.is_read === true,
    application_id,
    interview_id: interviewId,
    candidate_name: text(raw.candidate_name),
    position: text(raw.position),
    scheduled_at: scheduledAt,
    ai_score:
      typeof score === "number" && Number.isFinite(score)
        ? Math.min(100, Math.max(0, Math.round(score)))
        : null,
  };
}

/** Validate a summary from the API; throws when it is not one. */
export function parseNotificationSummary(raw: unknown): NotificationSummary {
  if (!isRecord(raw) || !isTimestamp(raw.as_of)) {
    throw new Error("Unexpected notifications response");
  }
  const seen = new Set<string>();
  const notifications: NotificationItem[] = [];
  for (const entry of Array.isArray(raw.notifications) ? raw.notifications : []) {
    const item = parseItem(entry);
    if (item && !seen.has(item.id)) {
      seen.add(item.id);
      notifications.push(item);
    }
  }
  return {
    new_applications_count: count(raw.new_applications_count),
    upcoming_interviews_count: count(raw.upcoming_interviews_count),
    unread_count: count(raw.unread_count),
    as_of: raw.as_of,
    notifications,
  };
}

/** Badge counts and recent events for the signed-in HR user. */
export async function fetchNotificationSummary(): Promise<NotificationSummary> {
  return parseNotificationSummary(await apiRequest<unknown>("/notifications/summary", { auth: true, background: true }));
}

/**
 * Mark the events up to `asOf` (the `as_of` of the summary that was shown) as
 * read; resolves with the fresh summary.
 */
export async function markNotificationsSeen(asOf: string): Promise<NotificationSummary> {
  return parseNotificationSummary(
    await apiRequest<unknown>("/notifications/seen", {
      method: "POST",
      auth: true,
      background: true,
      body: { seen_until: asOf },
    }),
  );
}

/** The CRM page an event opens. Built only from the type and a validated id. */
export function notificationTarget(item: NotificationItem): string {
  switch (item.type) {
    case "interview_upcoming":
      return item.interview_id !== null
        ? `/interviews/${item.interview_id}`
        : `/applications/${item.application_id}`;
    case "new_application":
    case "ai_analysis_completed":
      return `/applications/${item.application_id}`;
  }
}

/** Badge text: nothing for zero, "99+" past 99. */
export function formatBadgeCount(value: number | null | undefined): string | null {
  if (!value || value <= 0) return null;
  return value > 99 ? "99+" : String(value);
}
