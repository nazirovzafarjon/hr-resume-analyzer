/**
 * Application and candidate types.
 *
 * Each record is one application attached to a job. Once HR moves it into the
 * candidate pipeline, `is_candidate` becomes true (`candidate_at` is set).
 *
 * Values match backend `app/schemas/application.py` and `app/models/application.py`.
 */

export type ApplicationStatus =
  | "new"
  | "reviewing"
  | "shortlisted"
  | "interview"
  | "hired"
  | "rejected"
  | "withdrawn";

export type AnalysisStatus = "new" | "pending" | "analyzing" | "completed" | "failed";

export type HiringStatus = "strong_hire" | "hire" | "weak_hire" | "do_not_hire";

export type InterviewStatus = "in_process" | "completed" | "not_completed";

export type AnalyticsGroupBy = "company" | "position" | "experience";

export type AIRecommendationType =
  | "strong_hire"
  | "hire"
  | "weak_hire"
  | "do_not_hire";

export type ApplicationAnalysis = {
  match_percentage: number;
  summary: string;
  matched_requirements: string[];
  missing_requirements: string[];
  matched_skills: string[];
  missing_skills: string[];
  strengths: string[];
  weaknesses: string[];
  risks: string[];
  experience_analysis: string;
  education_analysis: string;
  relevant_experience: string[];
  relevant_projects: string[];
  ai_recommendation?: AIRecommendationType | null;
  resume_text_available?: boolean;
  analyzed_at?: string | null;
  model?: string;
  /** "application@vN"; scores are comparable only within one version. */
  prompt_version?: string;
};

export type ApplicantAnswer = {
  field_id: string;
  key: string;
  label: string;
  type: string;
  value: unknown;
};

export type CandidateInterviewSummary = {
  id: number;
  interviewer: string;
  scheduled_at: string;
  status: string;
  notes?: string | null;
};

export type Candidate = {
  id: number;
  job_id: number;
  name: string;
  email: string;
  resume_path: string;
  ai_score: number;
  application_status: ApplicationStatus;
  analysis_status: AnalysisStatus;
  analysis_error?: string | null;
  analysis_started_at?: string | null;
  hiring_status: HiringStatus;
  interview_status: InterviewStatus;
  is_candidate: boolean;
  candidate_at?: string | null;
  /** How the application arrived (backend `APPLICATION_SOURCES`). */
  source?: ApplicationSource;
  /** When the candidate was told about an HR-created application; null = not told. */
  candidate_notified_at?: string | null;
  /** The "review started" email of an HR upload; null = none attempted. */
  candidate_notification?: CandidateNotificationInfo | null;
  /** The newest email about news on the application; null = none yet. */
  candidate_update?: CandidateUpdateInfo | null;
  created_at: string;
  submitted_at: string;
  company_name: string;
  position: string;
};

/** form = public form / Telegram, manual = HR typed it, hr_upload = HR uploaded a CV. */
/** Where the candidate email of an HR upload stands (backend `NotificationStatus`). */
export type CandidateNotificationStatus =
  | "queued"
  | "sending"
  | "sent"
  | "delivered"
  | "bounced"
  | "complained"
  | "failed"
  | "skipped"
  | "not_me"
  | "opted_out";

export type CandidateNotificationInfo = {
  status: CandidateNotificationStatus;
  /** Why it was skipped or failed: suppressed, bad_email, daily_limit, duplicate, email_not_configured, provider_*. */
  reason?: string | null;
  email: string;
  language: string;
  queued_at?: string | null;
  sent_at?: string | null;
  updated_at?: string | null;
};

/** An email about news on an application (backend `CandidateUpdateInfo`). */
export type CandidateUpdateInfo = {
  kind: "status_update" | "interview_update";
  /** `scheduled`: it leaves at `send_after` unless HR undoes the change. */
  status: "scheduled" | CandidateNotificationStatus;
  reason?: string | null;
  send_after?: string | null;
  sent_at?: string | null;
};

export type ApplicationSource = "form" | "manual" | "hr_upload";

export type CandidateDetail = Candidate & {
  resume_url?: string | null;
  responses: ApplicantAnswer[];
  analysis?: ApplicationAnalysis | null;
  interviews: CandidateInterviewSummary[];
};

export type CandidateStatusUpdate = {
  name?: string;
  email?: string;
  application_status?: ApplicationStatus;
  hiring_status?: HiringStatus;
  interview_status?: InterviewStatus;
};
