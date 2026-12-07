/** Kinds of events the inbox lists (mirrors the backend's NotificationType). */
export const NOTIFICATION_TYPES = [
  "application_received",
  "application_created",
  "application_status_changed",
  "application_updated",
  "application_deleted",
  "candidate_converted",
  "ai_analysis_completed",
  "ai_analysis_failed",
  "ai_batch_started",
  "ai_batch_completed",
  "job_created",
  "job_updated",
  "job_deleted",
  "interview_scheduled",
  "interview_rescheduled",
  "interview_updated",
  "interview_completed",
  "interview_cancelled",
  "interview_deleted",
  "interview_upcoming",
  "password_changed",
  "telegram_linked",
  "telegram_unlinked",
] as const;

export type NotificationType = (typeof NOTIFICATION_TYPES)[number];

/** Display snapshot taken when the event happened (every field optional). */
export type NotificationData = {
  candidate_name?: string;
  position?: string;
  company?: string;
  /** Which status changed: application_status, hiring_status or interview_status. */
  field?: string;
  /** The new status value. */
  status?: string;
  /** Overall AI score, 0-100. */
  score?: number;
  /** Interview start (UTC ISO string). */
  scheduled_at?: string;
  total?: number;
  succeeded?: number;
  failed?: number;
};

/** One event in the signed-in user's inbox. Times are UTC ISO strings. */
export type NotificationItem = {
  id: number;
  type: NotificationType;
  created_at: string;
  is_read: boolean;
  /** The user did it themselves (no pop-up then: the page already confirmed it). */
  is_own: boolean;
  /** Another user who did it (an administrator), else null. */
  actor_name: string | null;
  job_id: number | null;
  application_id: number | null;
  interview_id: number | null;
  data: NotificationData;
};

/** Sidebar badge counts plus the inbox's unread count and newest events. */
export type NotificationSummary = {
  new_applications_count: number;
  upcoming_interviews_count: number;
  unread_count: number;
  notifications: NotificationItem[];
  /** Older events exist (GET /notifications?before_id=). */
  has_more: boolean;
};

/** One page of older events. */
export type NotificationPage = {
  notifications: NotificationItem[];
  has_more: boolean;
};
