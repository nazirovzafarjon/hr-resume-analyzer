/** Kinds of events the header bell lists (mirrors the backend's NotificationType). */
export const NOTIFICATION_TYPES = [
  "new_application",
  "ai_analysis_completed",
  "interview_upcoming",
] as const;

export type NotificationType = (typeof NOTIFICATION_TYPES)[number];

/** One recent event (GET /notifications/summary). Times are UTC ISO strings. */
export type NotificationItem = {
  /** Stable across refreshes: used as the React key. */
  id: string;
  type: NotificationType;
  occurred_at: string;
  is_read: boolean;
  application_id: number;
  /** Set for `interview_upcoming` only. */
  interview_id: number | null;
  candidate_name: string;
  position: string;
  /** Interview start, for `interview_upcoming` only. */
  scheduled_at: string | null;
  /** 0-100, for `ai_analysis_completed` only (null when the run had no score). */
  ai_score: number | null;
};

/** Sidebar badge counts plus the bell's unread count and recent events. */
export type NotificationSummary = {
  new_applications_count: number;
  upcoming_interviews_count: number;
  unread_count: number;
  /** Echoed to POST /notifications/seen after the list was shown. */
  as_of: string;
  notifications: NotificationItem[];
};
