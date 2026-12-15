/**
 * Job (vacancy) types. Field names mirror the backend `app/schemas/job.py` so
 * the future API integration needs no renaming.
 */

import type {
  ApplicationFieldDef,
  ApplicationFormConfig,
  ApplicationFormPayload,
  FormLanguage,
} from "./applicationForm";

/** Structured AI analysis of a vacancy (from backend AI endpoint). */
export type JobAIAnalysisResult = {
  company_name: string;
  position: string;
  description: string;
  required_skills: string;
  required_experience: string;
  /**
   * AI *suggestions* for the application form, already normalised by the
   * backend against its fixed field-type registry. They are data only —
   * the public form layout never depends on them.
   */
  application_fields?: ApplicationFieldDef[] | null;
};

export type JobInput = {
  id: number;
  public_id: string;
  company_name: string;
  position: string;
  description: string;
  required_skills: string;
  required_experience: string;
  leads_count: number;
  created_at: string;
  /** Candidate emails say "a company" instead of the company name. */
  hide_company_in_emails?: boolean;
  /** Applicants get an email when their application moves on. */
  notify_candidates?: boolean;
  /** Published application form (owner view) — null when none exists yet. */
  application_form?: ApplicationFormConfig | null;
};

/**
 * Payload used when creating a job. `application_form` carries the reviewed
 * candidate questions; the backend then validates and stores them atomically
 * with the job and returns the public token. Mirrors the backend's
 * `JobCreate`/`JobUpdate` schemas exactly — the AI analysis step
 * (`POST /jobs/analyze`) is a separate, unstored request, so its result is
 * only ever a starting draft for these fields, never persisted itself.
 */
export type JobCreateInput = {
  company_name: string;
  position: string;
  description: string;
  required_skills: string;
  required_experience: string;
  /** Candidate emails say "a company" instead of the company name. */
  hide_company_in_emails?: boolean;
  /** Applicants get an email when their application moves on. */
  notify_candidates?: boolean;
  application_form?: ApplicationFormPayload | null;
  /** The caller's draft this job is finished from; the backend deletes it once the job exists. */
  draft_id?: number | null;
};

/** Step of the create-job flow a draft was saved on. */
export type JobDraftStep = "input" | "review";

/**
 * Everything the create-job flow needs to resume where HR left off. Mirrors
 * the backend's `JobDraftData` (unknown keys are rejected there).
 */
export type JobDraftData = {
  step: JobDraftStep;
  form_language: FormLanguage | null;
  company_name: string;
  position: string;
  description: string;
  required_experience: string;
  required_skills: string[];
  ai_instructions: string;
  requirement_file_name: string | null;
  requirement_file_size: number | null;
  requirement_file_text: string;
  /** The reviewed job information; only on the review step. */
  review: (Omit<JobAIAnalysisResult, "application_fields"> & { manual_entry: boolean }) | null;
  form_fields: ApplicationFieldDef[];
};

/** One row of the drafts list on the Jobs page. */
export type JobDraftSummary = {
  id: number;
  company_name: string;
  position: string;
  step: JobDraftStep;
  created_at: string;
  updated_at: string;
};

/** A saved draft with everything needed to resume it. */
export type JobDraft = JobDraftSummary & { data: JobDraftData };

/** Counts of candidates per hiring decision for a job's candidate summary. */
export type JobAnalytics = {
  total: number;
  strong_hires: number;
  hires: number;
  weak_hires: number;
  do_not_hires: number;
};

