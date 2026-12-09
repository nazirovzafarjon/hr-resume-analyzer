/**
 * Jobs (vacancy) API integration.
 *
 * Provides CRUD operations for jobs, AI-powered vacancy analysis,
 * and the public application-form endpoints.
 */
import { apiRequest } from "./apiClient";
import type {
  JobAIAnalysisResult,
  JobCreateInput,
  JobDraft,
  JobDraftData,
  JobDraftSummary,
  JobInput,
} from "../types/job";
import type { ApplicationFieldDef, ApplicationFormConfig, FormLanguage } from "../types/applicationForm";

/** Fetch the current user's jobs. */
export async function fetchJobs(): Promise<JobInput[]> {
  return apiRequest<JobInput[]>("/jobs", { auth: true });
}

/** Fetch a single job by ID. */
export async function fetchJob(id: number): Promise<JobInput> {
  return apiRequest<JobInput>(`/jobs/${id}`, { auth: true });
}

/** Create a new job. */
export async function createJob(input: JobCreateInput): Promise<JobInput> {
  return apiRequest<JobInput>("/jobs", {
    method: "POST",
    body: input,
    auth: true,
  });
}

/** Update an existing job. */
export async function updateJob(id: number, input: Partial<JobCreateInput>): Promise<JobInput> {
  return apiRequest<JobInput>(`/jobs/${id}`, {
    method: "PUT",
    body: input,
    auth: true,
  });
}

/** Delete a job. */
export async function deleteJob(id: number): Promise<void> {
  await apiRequest<void>(`/jobs/${id}`, {
    method: "DELETE",
    auth: true,
  });
}

/**
 * Analyze a vacancy using AI and return structured job information. The
 * suggested application questions are written in `formLanguage`.
 */
export async function analyzeVacancy(
  content: string,
  formLanguage: FormLanguage,
): Promise<JobAIAnalysisResult> {
  return apiRequest<JobAIAnalysisResult>("/jobs/analyze", {
    method: "POST",
    body: { content, form_language: formLanguage },
    auth: true,
  });
}

/** POST /jobs/requirement-file: the text of a requirement file (nothing is stored). */
export type RequirementFileText = {
  text: string;
  file_name: string;
  kind: "txt" | "docx" | "pdf" | "png" | "jpeg" | "webp";
  /** Recognised in an image or a scan: may contain mistakes, so HR checks it. */
  ocr: boolean;
  pages: number;
  pages_read: number;
  /** Cut to fit the AI analysis request. */
  truncated: boolean;
};

/**
 * Read a vacancy's requirement file (PDF, DOCX, TXT or an image) into text.
 * Errors carry a `code` (`no_text`, `legacy_doc`, `busy`, …) the page translates.
 */
export async function readRequirementFile(file: File): Promise<RequirementFileText> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest<RequirementFileText>("/jobs/requirement-file", {
    method: "POST",
    body,
    formData: true,
    auth: true,
  });
}

// ---- Job drafts (an unfinished create-job flow saved for later) ----

/** The current user's drafts, most recently saved first. */
export async function fetchJobDrafts(): Promise<JobDraftSummary[]> {
  return apiRequest<JobDraftSummary[]>("/job-drafts", { auth: true });
}

/** One draft with everything needed to resume it. */
export async function fetchJobDraft(id: number): Promise<JobDraft> {
  return apiRequest<JobDraft>(`/job-drafts/${id}`, { auth: true });
}

/** Save a new draft. */
export async function createJobDraft(data: JobDraftData): Promise<JobDraft> {
  return apiRequest<JobDraft>("/job-drafts", { method: "POST", body: data, auth: true });
}

/** Replace the saved state of a draft. */
export async function updateJobDraft(id: number, data: JobDraftData): Promise<JobDraft> {
  return apiRequest<JobDraft>(`/job-drafts/${id}`, { method: "PUT", body: data, auth: true });
}

/** Delete a draft. */
export async function deleteJobDraft(id: number): Promise<void> {
  await apiRequest<void>(`/job-drafts/${id}`, { method: "DELETE", auth: true });
}

// ---- Application form endpoints ----

/** Get the application-form config for a job (HR view). */
export async function fetchApplicationForm(jobId: number): Promise<ApplicationFormConfig> {
  return apiRequest<ApplicationFormConfig>(`/jobs/${jobId}/application-form`, { auth: true });
}

/**
 * Update the application-form fields for a job. `language` is stored when
 * given; without it the form keeps its current language.
 */
export async function updateApplicationForm(
  jobId: number,
  fields: ApplicationFieldDef[],
  language?: FormLanguage,
): Promise<ApplicationFormConfig> {
  return apiRequest<ApplicationFormConfig>(`/jobs/${jobId}/application-form`, {
    method: "PUT",
    body: language ? { fields, language } : { fields },
    auth: true,
  });
}

/** Publish (re)generate the application form's public link for a job. */
export async function publishApplicationForm(
  jobId: number,
  regenerateToken = false
): Promise<ApplicationFormConfig> {
  return apiRequest<ApplicationFormConfig>(`/jobs/${jobId}/application-form/publish`, {
    method: "POST",
    body: { regenerate_token: regenerateToken },
    auth: true,
  });
}

/** Delete the application form for a job. */
export async function deleteApplicationForm(jobId: number): Promise<void> {
  await apiRequest<void>(`/jobs/${jobId}/application-form`, {
    method: "DELETE",
    auth: true,
  });
}
