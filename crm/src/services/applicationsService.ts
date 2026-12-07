/**
 * Applications & Candidates API integration (`/api/applications`).
 *
 * Every record is an application. Once HR moves one into the candidate
 * pipeline, `candidate_at` is timestamped and `is_candidate` is true.
 */

import { apiRequest } from "./apiClient";
import { fetchAllPages } from "./pagination";
import type {
  Candidate,
  CandidateDetail,
  CandidateStatusUpdate,
} from "../types/candidate";

export type WorkerFilterParams = {
  job_id?: number;
  application_status?: string;
  hiring_status?: string;
  interview_status?: string;
  candidate_only?: boolean;
  search?: string;
  sort?: string;
  skip?: number;
  limit?: number;
};

function buildQuery(params?: WorkerFilterParams): string {
  if (!params) return "";
  const query = new URLSearchParams();
  if (params.job_id !== undefined) query.set("job_id", String(params.job_id));
  if (params.application_status) query.set("application_status", params.application_status);
  if (params.hiring_status) query.set("hiring_status", params.hiring_status);
  if (params.interview_status) query.set("interview_status", params.interview_status);
  if (params.candidate_only !== undefined) query.set("candidate_only", String(params.candidate_only));
  if (params.search) query.set("search", params.search);
  if (params.sort) query.set("sort", params.sort);
  if (params.skip !== undefined) query.set("skip", String(params.skip));
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  const queryString = query.toString();
  return queryString ? `?${queryString}` : "";
}

/** Largest page the backend serves for `/applications` (its `limit` maximum). */
const APPLICATIONS_PAGE_SIZE = 200;

/**
 * Fetch applications (and candidates) with optional filtering.
 *
 * Without an explicit `skip`/`limit` every matching row is returned (read page
 * by page): the list pages filter and count on the client, so a single capped
 * response would silently hide everything past it.
 */
export async function fetchWorkers(params?: WorkerFilterParams): Promise<Candidate[]> {
  if (params?.skip !== undefined || params?.limit !== undefined) {
    return apiRequest<Candidate[]>(`/applications${buildQuery(params)}`, { auth: true });
  }
  return fetchAllPages(
    (skip, limit) =>
      apiRequest<Candidate[]>(`/applications${buildQuery({ ...params, skip, limit })}`, { auth: true }),
    APPLICATIONS_PAGE_SIZE,
  );
}

/** Fetch candidates (applications with candidate_at set). */
export async function fetchCandidates(params?: WorkerFilterParams): Promise<Candidate[]> {
  return fetchWorkers({ ...params, candidate_only: true });
}

/** Fetch all applications for a specific job. */
export async function fetchCandidatesByJob(jobId: number): Promise<Candidate[]> {
  return fetchWorkers({ job_id: jobId });
}

/** Fetch applications across all jobs. */
export async function fetchApplications(params?: WorkerFilterParams): Promise<Candidate[]> {
  return fetchWorkers(params);
}

/**
 * Fetch full detail for a single application (includes form answers, AI
 * analysis, interviews). `background` is for the analysis status poll.
 */
export async function getWorker(
  id: number,
  { background = false }: { background?: boolean } = {},
): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>(`/applications/${id}`, { auth: true, background });
}

/** Update HR-owned statuses on an application. */
export async function updateWorker(
  id: number,
  patch: CandidateStatusUpdate,
): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>(`/applications/${id}`, {
    method: "PATCH",
    body: patch,
    auth: true,
  });
}

/** Trigger AI analysis on a submitted application. */
export async function analyzeWorker(
  id: number,
  force: boolean = false,
): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>(`/applications/${id}/analyze?force=${force}`, {
    method: "POST",
    auth: true,
  });
}

/** Move an application into the candidate pipeline. */
export async function convertToCandidate(id: number): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>(`/applications/${id}/convert-to-candidate`, {
    method: "POST",
    auth: true,
  });
}

/** Delete an application/candidate. */
export async function deleteWorker(id: number): Promise<void> {
  return apiRequest<void>(`/applications/${id}`, {
    method: "DELETE",
    auth: true,
  });
}

/**
 * GET /api/applications/{id}/resume — the stored CV (owner only).
 *
 * Fetched with the bearer token like every protected call, so the file is
 * never reachable through a public URL.
 */
export function fetchResume(id: number, download = false): Promise<Blob> {
  return apiRequest<Blob>(`/applications/${id}/resume${download ? "?download=true" : ""}`, {
    auth: true,
    responseType: "blob",
  });
}

// HR CV upload: AI draft, then confirm

/** What happened to the AI read of an uploaded CV. */
export type CvAiStatus = "completed" | "no_text" | "limit_reached" | "not_configured" | "failed";
/** Whether mail to the email found in the CV can be delivered. */
export type CvEmailStatus = "ok" | "missing" | "invalid" | "no_mail_server" | "unknown";
export type CvDraftField = "name" | "email" | "phone" | "years_of_experience";

export type CvDuplicate = {
  application_id: number;
  job_id: number;
  position: string;
  company_name: string;
  submitted_at: string;
  /** True when it is for the vacancy the CV is uploaded to. */
  same_job: boolean;
};

/** POST /applications/parse-cv: a draft to review; nothing is saved yet. */
export type CvDraft = {
  draft_token: string;
  expires_at: string;
  job_id: number;
  file_name: string;
  text_available: boolean;
  ai_status: CvAiStatus;
  /** True when half a free CV check was used. */
  quota_charged: boolean;
  name: string;
  email: string;
  phone: string;
  years_of_experience: number | null;
  unsure_fields: CvDraftField[];
  email_status: CvEmailStatus;
  email_options: string[];
  phone_options: string[];
  duplicates: CvDuplicate[];
};

export type CvConfirmInput = {
  job_id: number;
  draft_token: string;
  name: string;
  email: string;
  phone: string;
  years_of_experience: number | null;
  /** Email the candidate that HR started reviewing the CV (default on server: true). */
  notify_candidate?: boolean;
};

/** Upload a CV for a vacancy and get the AI draft back (no application yet). */
export async function parseCv(jobId: number, file: File): Promise<CvDraft> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest<CvDraft>(`/applications/parse-cv?job_id=${jobId}`, {
    method: "POST",
    body,
    formData: true,
    auth: true,
  });
}

/** Save a reviewed CV draft as an application (and, if asked, email the candidate). */
export async function createApplicationFromCv(input: CvConfirmInput): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>("/applications/from-cv", {
    method: "POST",
    body: input,
    auth: true,
  });
}

/** Send the "review started" email for an HR upload that was not notified yet. */
export async function notifyCandidate(id: number): Promise<CandidateDetail> {
  return apiRequest<CandidateDetail>(`/applications/${id}/notify-candidate`, {
    method: "POST",
    auth: true,
  });
}

// Auto-analyze batch APIs

/** A company/position pair that has applications waiting for analysis. */
export type AutoAnalyzeFilterOption = {
  company_name: string;
  position: string;
  count: number;
};

export type AutoAnalyzeAvailableResponse = {
  /** Eligible applications matching the requested filters. */
  count: number;
  options: AutoAnalyzeFilterOption[];
};

export type AutoAnalyzeFilters = {
  job_id?: number;
  /** Omitted or "" = all companies / positions. */
  company?: string;
  position?: string;
};

export type AutoAnalyzeStartRequest = AutoAnalyzeFilters & {
  count: number;
  order: "oldest" | "newest";
};

export type AutoAnalyzeStartResponse = {
  batch_id: number;
  requested_count: number;
  selected_count: number;
  available_count: number;
  remaining_count: number;
  status: string;
};

export type AutoAnalyzeProgressResponse = {
  batch_id: number;
  status: string;
  total: number;
  processed: number;
  successful: number;
  failed: number;
  skipped: number;
  remaining: number;
  current_application_id: number | null;
  created_at: string | null;
  finished_at: string | null;
};

/** Count applications Auto Analyze would pick, plus the filter choices. */
export async function getAutoAnalyzeAvailable(
  filters: AutoAnalyzeFilters = {},
): Promise<AutoAnalyzeAvailableResponse> {
  const params = new URLSearchParams();
  if (filters.job_id) params.set("job_id", String(filters.job_id));
  if (filters.company) params.set("company", filters.company);
  if (filters.position) params.set("position", filters.position);
  const query = params.toString();
  return apiRequest<AutoAnalyzeAvailableResponse>(
    `/applications/auto-analyze/available${query ? `?${query}` : ""}`,
    { auth: true },
  );
}

/** Start a new auto-analyze batch. */
export async function startAutoAnalyze(
  request: AutoAnalyzeStartRequest,
): Promise<AutoAnalyzeStartResponse> {
  return apiRequest<AutoAnalyzeStartResponse>("/applications/auto-analyze", {
    method: "POST",
    body: request,
    auth: true,
  });
}

/** Get the progress of an auto-analyze batch. */
export async function getAutoAnalyzeProgress(
  batchId: number,
): Promise<AutoAnalyzeProgressResponse> {
  return apiRequest<AutoAnalyzeProgressResponse>(
    `/applications/auto-analyze/${batchId}`,
    // Polled every few seconds; the modal shows its own progress bar.
    { auth: true, background: true },
  );
}

/** Cancel a running or queued auto-analyze batch. */
export async function cancelAutoAnalyze(
  batchId: number,
): Promise<AutoAnalyzeProgressResponse> {
  return apiRequest<AutoAnalyzeProgressResponse>(
    `/applications/auto-analyze/${batchId}/cancel`,
    { method: "POST", auth: true },
  );
}

// ---------------------------------------------------------------------------
// Candidate Comparison API
// ---------------------------------------------------------------------------

export type CandidateComparison = {
  application_id: number;
  job_id: number;
  requirements_fit_score: number;
  relative_percentile: number;
  comparison_pool_size: number;
  rank: number;
  comparison_scope: string;
};

export type ApplicationComparisonResponse = {
  has_comparison: boolean;
  reason?: string | null;
  application_id?: number;
  job_id?: number;
  requirements_fit_score?: number;
  relative_percentile?: number;
  comparison_pool_size?: number;
  rank?: number;
  comparison_scope?: string;
};

export type JobComparisonsResponse = {
  job_id: number;
  total_analyzed: number;
  comparisons: CandidateComparison[];
};

/** Get comparative analysis for one application. */
export async function getApplicationComparison(
  applicationId: number,
): Promise<ApplicationComparisonResponse> {
  return apiRequest<ApplicationComparisonResponse>(
    `/applications/${applicationId}/comparison`,
    { auth: true },
  );
}

/** Get comparative analysis for all candidates in a job. */
export async function getJobComparisons(jobId: number): Promise<JobComparisonsResponse> {
  return apiRequest<JobComparisonsResponse>(
    `/applications/jobs/${jobId}/comparisons`,
    { auth: true },
  );
}
