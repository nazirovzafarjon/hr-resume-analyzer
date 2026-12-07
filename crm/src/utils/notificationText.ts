import type { NotificationItem } from "../types/notification";

type Translate = (key: string, params?: Record<string, string | number>) => string;

const MINUTE = 60_000;
const DAY = 86_400_000;
const PREFIX = "notificationCenter";

/** "just now", "5 min ago", "3 h ago", "2 d ago" in the interface language. */
export function relativeTime(iso: string, now: number, t: Translate): string {
  const minutes = Math.floor(Math.max(0, now - Date.parse(iso)) / MINUTE);
  if (minutes < 1) return t(`${PREFIX}.time.justNow`);
  if (minutes < 60) return t(`${PREFIX}.time.minutes`, { count: minutes });
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return t(`${PREFIX}.time.hours`, { count: hours });
  return t(`${PREFIX}.time.days`, { count: Math.floor(hours / 24) });
}

function startOfDay(value: number): number {
  const date = new Date(value);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

/** "Today, 14:30", "Tomorrow, 09:00", "Yesterday, 18:00" or "12.03.2027, 10:00" (local time). */
export function formatWhen(iso: string, now: number, t: Translate): string {
  const start = new Date(iso);
  const time = `${pad(start.getHours())}:${pad(start.getMinutes())}`;
  const dayOffset = Math.round((startOfDay(start.getTime()) - startOfDay(now)) / DAY);
  if (dayOffset === 0) return t(`${PREFIX}.when.today`, { time });
  if (dayOffset === 1) return t(`${PREFIX}.when.tomorrow`, { time });
  if (dayOffset === -1) return t(`${PREFIX}.when.yesterday`, { time });
  const date = `${pad(start.getDate())}.${pad(start.getMonth() + 1)}.${start.getFullYear()}`;
  return t(`${PREFIX}.when.date`, { date, time });
}

/** Which day group an event belongs to in the panel. */
export type DayGroup = "today" | "yesterday" | "earlier";

export function dayGroup(iso: string, now: number): DayGroup {
  const offset = Math.round((startOfDay(now) - startOfDay(Date.parse(iso))) / DAY);
  if (offset <= 0) return "today";
  if (offset === 1) return "yesterday";
  return "earlier";
}

/** Status field -> the catalog section holding its labels. */
const STATUS_SECTIONS: Record<string, string> = {
  application_status: "application",
  hiring_status: "hiring",
  interview_status: "interview",
};

function statusLabel(field: string | undefined, status: string | undefined, t: Translate): string {
  if (!status) return "—";
  const section = field ? STATUS_SECTIONS[field] : undefined;
  if (!section) return status;
  const key = `statusMeta.${section}.${status}`;
  const label = t(key);
  // An unknown value (a newer backend) shows as itself, never as a raw key.
  return label === key ? status : label;
}

/** Title and one-line description of an event, as plain text. */
export function notificationText(
  item: NotificationItem,
  now: number,
  t: Translate,
): { title: string; body: string } {
  const key = `${PREFIX}.types.${item.type}`;
  const data = item.data;
  const name = data.candidate_name || "—";
  const position = data.position || "—";
  const company = data.company || "—";
  const when = data.scheduled_at ? formatWhen(data.scheduled_at, now, t) : "—";
  const title = t(`${key}.title`);

  switch (item.type) {
    case "application_status_changed": {
      const field = data.field && STATUS_SECTIONS[data.field] ? data.field : "application_status";
      return {
        title,
        body: t(`${key}.body`, {
          name,
          field: t(`${PREFIX}.fields.${field}`),
          status: statusLabel(data.field, data.status, t),
        }),
      };
    }
    case "ai_analysis_completed":
      return {
        title,
        body:
          data.score !== undefined
            ? t(`${key}.bodyScore`, { name, score: data.score })
            : t(`${key}.body`, { name, position }),
      };
    case "ai_batch_started":
      return { title, body: t(`${key}.body`, { total: data.total ?? 0 }) };
    case "ai_batch_completed": {
      const body = t(`${key}.body`, { succeeded: data.succeeded ?? 0, total: data.total ?? 0 });
      return {
        title,
        body: data.failed ? `${body} · ${t(`${key}.failed`, { failed: data.failed })}` : body,
      };
    }
    case "job_created":
    case "job_updated":
    case "job_deleted":
      return { title, body: t(`${key}.body`, { position, company }) };
    case "interview_scheduled":
    case "interview_rescheduled":
    case "interview_updated":
    case "interview_cancelled":
    case "interview_deleted":
    case "interview_upcoming":
      return { title, body: t(`${key}.body`, { name, when }) };
    case "password_changed":
    case "telegram_linked":
    case "telegram_unlinked":
      return { title, body: t(`${key}.body`) };
    case "application_received":
    case "application_created":
    case "application_updated":
    case "application_deleted":
    case "candidate_converted":
    case "ai_analysis_failed":
    case "interview_completed":
      return { title, body: t(`${key}.body`, { name, position }) };
  }
}
