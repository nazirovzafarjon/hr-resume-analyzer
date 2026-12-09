/** Format an ISO date as a short, readable label (e.g. "Sep 4, 2026"). */
export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

/** Format an ISO datetime as a readable local label (e.g. "Sep 10, 2026, 10:00 AM"). */
export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

// Chrome ships ICU data without Uzbek month names, so Intl prints "M11 3"
// for uz-Latn/uz-Cyrl. Short month names for the two Uzbek scripts (CLDR).
const UZ_LATN_MONTHS = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"];
const UZ_CYRL_MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

/**
 * Day + short month for chart axes ("3-noy", "3 нояб.", "Nov 3"), read in UTC
 * like the analytics buckets. `language` is the interface language code.
 */
export function formatChartDay(iso: string, language: string): string {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  const day = date.getUTCDate();
  const month = date.getUTCMonth();
  if (language === "uz") return `${day}-${UZ_LATN_MONTHS[month]}`;
  if (language === "kiril") return `${day}-${UZ_CYRL_MONTHS[month]}`;
  const locale = language === "ru" ? "ru-RU" : "en-US";
  return new Intl.DateTimeFormat(locale, { month: "short", day: "numeric", timeZone: "UTC" }).format(date);
}

/**
 * Day + short month in the viewer's own time zone ("1-yan", "1 янв.", "Jan 1"),
 * e.g. the day a monthly limit starts again.
 */
export function formatLocalDay(iso: string, language: string): string {
  const date = new Date(iso);
  const day = date.getDate();
  const month = date.getMonth();
  if (language === "uz") return `${day}-${UZ_LATN_MONTHS[month]}`;
  if (language === "kiril") return `${day}-${UZ_CYRL_MONTHS[month]}`;
  const locale = language === "ru" ? "ru-RU" : "en-US";
  return new Intl.DateTimeFormat(locale, { month: "short", day: "numeric" }).format(date);
}
