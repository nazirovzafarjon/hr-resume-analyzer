import type { NotificationItem } from "../types/notification";

type Translate = (key: string, params?: Record<string, string | number>) => string;

const MINUTE = 60_000;

/** "just now", "5 min ago", "3 h ago", "2 d ago" in the interface language. */
export function relativeTime(iso: string, now: number, t: Translate): string {
  const minutes = Math.floor(Math.max(0, now - Date.parse(iso)) / MINUTE);
  if (minutes < 1) return t("notificationCenter.time.justNow");
  if (minutes < 60) return t("notificationCenter.time.minutes", { count: minutes });
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return t("notificationCenter.time.hours", { count: hours });
  return t("notificationCenter.time.days", { count: Math.floor(hours / 24) });
}

/** "Today, 14:30" / "Tomorrow, 09:00" in the browser's time zone (24-hour clock). */
export function interviewWhen(iso: string, now: number, t: Translate): string {
  const start = new Date(iso);
  const time = `${String(start.getHours()).padStart(2, "0")}:${String(start.getMinutes()).padStart(2, "0")}`;
  const sameDay = start.toDateString() === new Date(now).toDateString();
  return t(sameDay ? "notificationCenter.when.today" : "notificationCenter.when.tomorrow", { time });
}

/** Title and one-line description of an event, as plain text. */
export function notificationText(
  item: NotificationItem,
  now: number,
  t: Translate,
): { title: string; body: string } {
  const prefix = `notificationCenter.types.${item.type}`;
  const name = item.candidate_name || "—";
  const position = item.position || "—";
  switch (item.type) {
    case "new_application":
      return { title: t(`${prefix}.title`), body: t(`${prefix}.body`, { name, position }) };
    case "ai_analysis_completed": {
      const body = t(`${prefix}.body`, { name, position });
      return {
        title: t(`${prefix}.title`),
        body:
          item.ai_score === null ? body : `${body} · ${t(`${prefix}.score`, { score: item.ai_score })}`,
      };
    }
    case "interview_upcoming":
      return {
        title: t(`${prefix}.title`),
        body: t(`${prefix}.body`, {
          name,
          when: item.scheduled_at ? interviewWhen(item.scheduled_at, now, t) : "—",
        }),
      };
  }
}
