/**
 * State helpers for uploading several CVs at once (`CvUploadModal`).
 *
 * The browser sends the files to `POST /applications/parse-cv` one by one, so
 * every file keeps the server's own checks, size limit, rate limit and quota,
 * and one bad file never sinks the rest. These helpers are pure so the list
 * rules (cap, de-duplication, review order) are easy to test.
 */
import type { CvDraft } from "../../services/applicationsService";
import { cvFileProblem } from "../../utils/cvUpload";

/** Files one batch may hold. Matches the server's 20 CV uploads a minute. */
export const MAX_CV_BATCH = 20;
/** How many times one file waits out a 429 before it is marked failed. */
export const MAX_RATE_LIMIT_WAITS = 3;
/** Wait when a 429 gives no usable `Retry-After` (seconds). */
export const DEFAULT_RATE_LIMIT_WAIT = 10;
/** Longest single wait we accept from `Retry-After` (seconds). */
export const MAX_RATE_LIMIT_WAIT = 60;

export type CvValues = { name: string; email: string; phone: string; years: string };

export type CvItemStatus =
  | "invalid" // refused in the browser (type/size); never uploaded
  | "queued" // waiting to be read
  | "reading"
  | "waiting" // paused by the server's rate limit; resumes by itself
  | "ready" // draft waiting for HR's review
  | "saved"
  | "failed" // the server could not read it
  | "expired"; // the draft ran out (or was saved elsewhere): read it again

export type CvItem = {
  id: number;
  file: File;
  status: CvItemStatus;
  problem?: "fileType" | "fileSize";
  /** Safe, user-facing message for failed / expired items. */
  error?: string;
  /** Seconds the rate limit asked us to wait (status "waiting"). */
  waitSeconds?: number;
  draft?: CvDraft;
  values: CvValues;
  notify: boolean;
  fieldErrors: Partial<Record<keyof CvValues, string>>;
  savedId?: number;
};

export const EMPTY_VALUES: CvValues = { name: "", email: "", phone: "", years: "" };

export function valuesFrom(draft: CvDraft): CvValues {
  return {
    name: draft.name,
    email: draft.email,
    phone: draft.phone,
    years: draft.years_of_experience == null ? "" : String(draft.years_of_experience),
  };
}

/** Years field: empty, or a number 0-60 (comma allowed). `undefined` = invalid. */
export function parseYears(raw: string): number | null | undefined {
  const text = raw.trim().replace(",", ".");
  if (!text) return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 60 ? value : undefined;
}

const sameFile = (a: File, b: File) =>
  a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

/**
 * Append picked files to the list. Picking the same file again is ignored;
 * files past `MAX_CV_BATCH` are not added and counted in `overflow`.
 */
export function addFiles(
  items: CvItem[],
  files: Iterable<File>,
  nextId: () => number,
): { items: CvItem[]; overflow: number } {
  const next = [...items];
  let overflow = 0;
  for (const file of files) {
    if (next.some((item) => sameFile(item.file, file))) continue;
    if (next.length >= MAX_CV_BATCH) {
      overflow += 1;
      continue;
    }
    const problem = cvFileProblem(file) ?? undefined;
    next.push({
      id: nextId(),
      file,
      status: problem ? "invalid" : "queued",
      problem,
      values: EMPTY_VALUES,
      notify: true,
      fieldErrors: {},
    });
  }
  return { items: next, overflow };
}

/** Items that take part in the batch (everything but browser-refused files). */
export const readable = (items: CvItem[]) => items.filter((item) => item.status !== "invalid");

export const countBy = (items: CvItem[], ...statuses: CvItemStatus[]) =>
  items.filter((item) => statuses.includes(item.status)).length;

/** The next draft to review after `currentId`, wrapping around; null when none is left. */
export function nextReady(items: CvItem[], currentId: number | null): CvItem | null {
  const start = currentId === null ? -1 : items.findIndex((item) => item.id === currentId);
  const ordered = [...items.slice(start + 1), ...items.slice(0, Math.max(start, 0))];
  return ordered.find((item) => item.status === "ready" && item.id !== currentId) ?? null;
}

const normEmail = (email: string) => email.trim().toLowerCase();

/**
 * File names of the other CVs in this batch that carry the same email as
 * `item` (a candidate uploaded twice, or two CVs with a shared address).
 */
export function sameEmailFiles(items: CvItem[], item: CvItem): string[] {
  const email = normEmail(item.values.email);
  if (!email) return [];
  return items
    .filter(
      (other) =>
        other.id !== item.id &&
        (other.status === "ready" || other.status === "saved") &&
        normEmail(other.values.email) === email,
    )
    .map((other) => other.file.name);
}

/** Clamp a server-suggested wait to something sane, in seconds. */
export function rateLimitWait(retryAfterSeconds: number | undefined): number {
  const seconds = retryAfterSeconds ?? DEFAULT_RATE_LIMIT_WAIT;
  return Math.min(Math.max(Math.ceil(seconds), 1), MAX_RATE_LIMIT_WAIT);
}
