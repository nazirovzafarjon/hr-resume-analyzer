import { useEffect, useRef, useState, type CSSProperties } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Sparkles, UserPlus, Trash2, CheckCircle2, AlertCircle, RefreshCw, Languages, Mail } from "lucide-react";
import { useTranslatedAnalysis } from "../../hooks/useTranslatedAnalysis";
import {
  getWorker,
  updateWorker,
  analyzeWorker,
  convertToCandidate,
  deleteWorker,
  notifyCandidate,
} from "../../services/applicationsService";
import { formatDate } from "../../utils/date";
import { ApiError, getErrorMessage } from "../../utils/apiError";
import { canNotifyCandidate } from "../../utils/cvUpload";
import PageHeader from "../../components/ui/PageHeader";
import BackButton from "../../components/ui/BackButton";
import PageMeta from "../../components/seo/PageMeta";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import EmptyState from "../../components/ui/EmptyState";
import ApplicationStatusBadge, {
  AnalysisStatusBadge,
} from "../../components/ui/ApplicationStatusBadge";
import StatusBadge from "../../components/ui/StatusBadge";
import Select from "../../components/forms/Select";
import ApplicationAnswers from "../../components/applications/ApplicationAnswers";
import ApplicationSourceBadges from "../../components/applications/ApplicationSourceBadges";
import CandidateUpdateNote from "../../components/applications/CandidateUpdateNote";
import ProfileLinks from "../../components/applications/ProfileLinks";
import ResumeActions from "../../components/applications/ResumeActions";
import ComparativeAnalysis from "../../components/applications/ComparativeAnalysis";
import ConfirmDialog from "../../components/ui/ConfirmDialog";
import { Skeleton, SkeletonText } from "../../components/ui/Skeleton";
import BrandLoader from "../../components/ui/BrandLoader";
import { useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
import { refreshAIUsage } from "../../hooks/useAIUsage";
import { useAIActionCost } from "../../hooks/useAIActionCost";
import AICostHint from "../../components/ai/AICostHint";
import AIScoreNote from "../../components/candidate/AIScoreNote";
import type {
  AIRecommendationType,
  CandidateDetail,
  ApplicationStatus,
} from "../../types/candidate";

/** /applications/:id — single submitted application with AI analysis and candidate pipeline actions. */
/** How often a queued/running AI analysis is re-checked. */
const ANALYSIS_POLL_INTERVAL_MS = 3000;
/** Stop polling after this long (matches the backend's stale-run window). */
const ANALYSIS_POLL_TIMEOUT_MS = 10 * 60 * 1000;

export default function ApplicationDetailsPage() {
  const { t } = useLanguage();
  const notify = useNotify();
  const params = useParams();
  const navigate = useNavigate();
  const id = Number(params.id);

  const [application, setApplication] = useState<CandidateDetail | null>(null);
  const [notifying, setNotifying] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [converting, setConverting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pollTimedOut, setPollTimedOut] = useState(false);
  // Set when this user started the run, so the outcome is announced once.
  const awaitingResult = useRef(false);

  const appStatusOptions: { value: ApplicationStatus; label: string }[] = [
    { value: "new", label: t("statusMeta.application.new") || "New" },
    { value: "reviewing", label: t("statusMeta.application.reviewing") || "Reviewing" },
    { value: "shortlisted", label: t("statusMeta.application.shortlisted") || "Shortlisted" },
    { value: "interview", label: t("statusMeta.application.interview") || "Interview" },
    // Final positive decision; the candidate sees "Application accepted".
    { value: "hired", label: t("statusMeta.application.hired") || "Hired" },
    { value: "rejected", label: t("statusMeta.application.rejected") || "Rejected" },
    { value: "withdrawn", label: t("statusMeta.application.withdrawn") || "Withdrawn" },
  ];

  const aiRecommendationLabels: Record<string, { label: string; desc: string }> = {
    strong_hire: {
      label: t("statusMeta.hiring.strong_hire") || "Strong Hire",
      desc: t("applications.recommendationDesc.strong_hire"),
    },
    hire: {
      label: t("statusMeta.hiring.hire") || "Hire",
      desc: t("applications.recommendationDesc.hire"),
    },
    weak_hire: {
      label: t("statusMeta.hiring.weak_hire") || "Weak Hire",
      desc: t("applications.recommendationDesc.weak_hire"),
    },
    do_not_hire: {
      label: t("statusMeta.hiring.do_not_hire") || "Do Not Hire",
      desc: t("applications.recommendationDesc.do_not_hire"),
    },
  };

  const rawAnalysis = application?.analysis;
  const {
    translatedAnalysis,
    isTranslating,
    isOriginal,
    isFallback,
  } = useTranslatedAnalysis(rawAnalysis, application?.id);
  const analysis = translatedAnalysis ?? rawAnalysis;
  const matchPercentage = Math.round(application?.ai_score || (analysis?.match_percentage ?? 0));
  const aiRec = analysis?.ai_recommendation
    ? aiRecommendationLabels[analysis.ai_recommendation]
    : null;

  useEffect(() => {
    let cancelled = false;
    async function loadWorker() {
      setLoading(true);
      setError(null);
      try {
        const data = await getWorker(id);
        if (!cancelled) setApplication(data);
      } catch (err: unknown) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : t("errors.notFoundMessage") || "Application not found");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadWorker();
    return () => {
      cancelled = true;
    };
  }, [id, t]);

  // The API only queues the analysis (a worker runs it), so while the row says
  // "analyzing" — after a click here or an automatic run on submission —
  // re-fetch it until the real outcome is stored.
  const analysisStatus = application?.analysis_status;
  const applicationId = application?.id;
  useEffect(() => {
    if (applicationId === undefined || analysisStatus !== "analyzing") return;
    let cancelled = false;
    let timer: number | undefined;
    const startedAt = Date.now();
    setPollTimedOut(false);

    const schedule = () => {
      if (Date.now() - startedAt > ANALYSIS_POLL_TIMEOUT_MS) {
        setPollTimedOut(true);
        return;
      }
      timer = window.setTimeout(tick, ANALYSIS_POLL_INTERVAL_MS);
    };
    const tick = async () => {
      try {
        const fresh = await getWorker(applicationId, { background: true });
        if (cancelled) return;
        if (fresh.analysis_status === "analyzing") {
          schedule();
          return;
        }
        setApplication(fresh);
        // The run finished: a completed one used a CV check.
        void refreshAIUsage();
        if (awaitingResult.current) {
          awaitingResult.current = false;
          if (fresh.analysis_status === "failed") {
            notify.error(t("toast.analysisFailed") || "AI analysis failed", fresh.analysis_error || undefined);
          } else if (fresh.analysis_status === "completed") {
            notify.success(t("toast.analysisComplete") || "AI analysis complete");
          }
        }
      } catch {
        // A transient error: keep checking until the timeout.
        if (!cancelled) schedule();
      }
    };
    schedule();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `notify`/`t` are read when the result lands; they must not restart polling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [applicationId, analysisStatus]);

  /** True while a run is being requested or is queued/running on a worker. */
  const analysisBusy = analyzing || analysisStatus === "analyzing";
  // A full AI check uses one of this month's CV checks: off when none are left.
  const cvCheckCost = useAIActionCost("cvCheck");
  const analysisDisabled = analysisBusy || cvCheckCost.blocked;

  const handleNotifyCandidate = async () => {
    if (!application) return;
    setNotifying(true);
    try {
      const updated = await notifyCandidate(application.id);
      setApplication(updated);
      const status = updated.candidate_notification?.status;
      if (status === "sent" || status === "queued" || status === "sending" || status === "delivered") {
        notify.success(t("applications.notification.notifySent"));
      } else {
        notify.error(t("applications.notification.notifyNotSent"), t(`applications.notification.status.${status ?? "failed"}`));
      }
    } catch (err: unknown) {
      notify.error(t("applications.notification.notifyNotSent"), getErrorMessage(err));
    } finally {
      setNotifying(false);
    }
  };

  const handleStatusChange = async (newStatus: string) => {
    if (!application) return;
    try {
      const updated = await updateWorker(application.id, {
        application_status: newStatus as ApplicationStatus,
      });
      setApplication(updated);
      notify.success(t("toast.statusUpdated") || "Status updated");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.saveFailed") || "Failed to update status";
      setActionError(msg);
      notify.error(t("toast.saveFailed") || "Failed", msg);
    }
  };

  const handleRunAnalysis = async (force = false) => {
    if (!application || cvCheckCost.blocked) return;
    setAnalyzing(true);
    setActionError(null);
    notify.info(t("toast.analysisStarted") || "AI analysis started");
    try {
      const updated = await analyzeWorker(application.id, force);
      setApplication(updated);
      // Normally the run is only queued ("analyzing") and the polling effect
      // reports the outcome. A provider/config failure detected up front
      // still answers 200 with the failure recorded, so check the outcome.
      if (updated.analysis_status === "analyzing") {
        awaitingResult.current = true;
      } else if (updated.analysis_status === "failed") {
        notify.error(
          t("toast.analysisFailed") || "AI analysis failed",
          updated.analysis_error || undefined,
        );
      } else if (updated.analysis_status === "completed") {
        notify.success(t("toast.analysisComplete") || "AI analysis complete");
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409) {
        // Someone (or an earlier click) already started a run: follow it.
        awaitingResult.current = true;
        try {
          setApplication(await getWorker(application.id));
        } catch {
          /* the next poll or a reload catches up */
        }
        return;
      }
      const msg = err instanceof Error ? err.message : t("toast.analysisFailed") || "AI analysis failed";
      setActionError(msg);
      notify.error(t("toast.analysisFailed") || "AI analysis failed", msg);
    } finally {
      void refreshAIUsage();
      setAnalyzing(false);
    }
  };

  const handleConvertToCandidate = async () => {
    if (!application) return;
    setConverting(true);
    setActionError(null);
    try {
      const updated = await convertToCandidate(application.id);
      setApplication(updated);
      notify.success(t("toast.statusUpdated") || "Moved to candidate pipeline");
      navigate(`/candidates/${application.id}`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.saveFailed") || "Failed to move to candidates";
      setActionError(msg);
      notify.error(t("toast.saveFailed") || "Failed", msg);
      setConverting(false);
    }
  };

  const handleDelete = async () => {
    if (!application) return;
    try {
      await deleteWorker(application.id);
      notify.success(t("toast.jobDeleted") || "Application deleted");
      navigate("/applications");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.deleteFailed") || "Failed to delete application";
      setActionError(msg);
      notify.error(t("toast.deleteFailed") || "Failed", msg);
    }
  };

  if (loading) {
    return (
      <div className="page">
        <PageHeader title={t("pages.applicationDetails") || "Application Details"} description={t("common.loading") || "Loading submission…"} />
        <Card>
          <Skeleton variant="title" />
          <SkeletonText lines={3} />
        </Card>
      </div>
    );
  }

  if (error || !application) {
    return (
      <div className="page">
        <PageHeader title={t("labels.notFoundTitle") || "Application not found"} description={t("errors.notFoundMessage") || "It may have been removed."} />
        <Card>
          <EmptyState
            tone="error"
            title={t("labels.notFoundTitle") || "Application not found"}
            message={error || (t("errors.notFoundMessage") || "The application you are looking for does not exist.")}
            action={
              <Button to="/applications" icon={<ArrowLeft size={16} />}>
                {t("common.back") || "Back to applications"}
              </Button>
            }
          />
        </Card>
      </div>
    );
  }



  return (
    <div className="page">
      <PageMeta title={application.name} noindex />
      <div className="candidate-hero">
        <PageHeader
          title={application.name}
          description={`${application.position ? `${application.position} · ${application.company_name}` : application.email} · ${t("applications.submittedAt") || "Submitted"} ${formatDate(application.submitted_at || application.created_at)}`}
          backButton={<BackButton fallbackPath="/applications" />}
        />
        <div className="candidate-hero-badges">
          <ApplicationStatusBadge value={application.application_status} />
          <AnalysisStatusBadge value={application.analysis_status} />
          <ApplicationSourceBadges
            source={application.source}
            candidate_notified_at={application.candidate_notified_at}
            candidate_notification={application.candidate_notification}
          />
          {canNotifyCandidate(application) && (
            <Button
              variant="secondary"
              onClick={handleNotifyCandidate}
              loading={notifying}
              icon={<Mail size={16} />}
              title={t("applications.notification.notifyHint")}
            >
              {t("applications.notification.notify")}
            </Button>
          )}
          {application.is_candidate ? (
            <Button variant="primary" to={`/candidates/${application.id}`}>
              {t("candidates.viewProfile") || "View Candidate Profile →"}
            </Button>
          ) : (
            <Button
              variant="primary"
              onClick={handleConvertToCandidate}
              disabled={converting}
              icon={<UserPlus size={16} />}
            >
              {converting ? (t("common.loading") || "Moving…") : (t("applications.moveToCandidate") || "Move to Candidate Pipeline")}
            </Button>
          )}
          <Button variant="danger-subtle" onClick={() => setConfirmDelete(true)} icon={<Trash2 size={16} />}>
            {t("common.delete") || "Delete"}
          </Button>
        </div>
        <ProfileLinks answers={application.responses} />
      </div>

      {actionError && (
        <div className="alert alert--error" style={{ marginBottom: "1.5rem" }}>
          {actionError}
        </div>
      )}

      {application.analysis_status === "failed" && (
        <div className="alert alert--warning" style={{ marginBottom: "1.5rem" }}>
          <strong>{t("toast.analysisFailed") || "AI Analysis Failed"}:</strong> {application.analysis_error || "Unknown error occurred."}
          <div style={{ marginTop: "0.5rem" }}>
            <Button
              variant="secondary"
              onClick={() => handleRunAnalysis(true)}
              disabled={analysisDisabled}
              icon={<RefreshCw size={14} />}
            >
              {analyzing ? (t("common.loading") || "Retrying…") : (t("common.retry") || "Retry AI Analysis")}
            </Button>
          </div>
        </div>
      )}

      <div className="candidate-grid">
        {/* Applicant Details */}
        <Card title={t("applications.applicantInfo") || "Applicant Information"}>
          <dl className="detail-list">
            <dt>{t("common.full_name") || t("auth.name") || "Full name"}</dt>
            <dd>{application.name}</dd>
            <dt>{t("common.email") || t("auth.email") || "Email"}</dt>
            <dd>{application.email}</dd>
            <dt>{t("jobs.position") || "Applied Position"}</dt>
            <dd>{application.position || "—"}</dd>
            <dt>{t("jobs.company") || "Company"}</dt>
            <dd>{application.company_name || "—"}</dd>
            <dt>{t("applications.submittedAt") || "Submitted Date"}</dt>
            <dd>{formatDate(application.submitted_at || application.created_at)}</dd>
            <dt>{t("candidates.pipelineStatus") || "Candidate Status"}</dt>
            <dd>
              {application.is_candidate ? (
                <span className="badge badge--success">{t("candidates.inPipeline") || "In Candidate Pipeline"}</span>
              ) : (
                <span className="badge badge--neutral">{t("candidates.applicationStage") || "Application Stage"}</span>
              )}
            </dd>
          </dl>
        </Card>

        {/* Pipeline & HR Controls */}
        <Card title={t("applications.hrReview") || "HR Application Review"}>
          <p className="muted-note" style={{ marginBottom: "1rem" }}>
            {t("applications.hrReviewNote") || "Application pipeline status is fully controlled by HR."}
          </p>
          <Select
            label={t("labels.status") || "Application Status"}
            value={application.application_status}
            onChange={handleStatusChange}
            options={appStatusOptions}
          />
          <CandidateUpdateNote update={application.candidate_update} />
          <div style={{ marginTop: "1.5rem" }}>
            <Button
              variant="secondary"
              onClick={() => handleRunAnalysis(true)}
              disabled={analysisDisabled}
              icon={<Sparkles size={15} />}
            >
              {analyzing
                ? (t("common.loading") || "Running AI Analysis…")
                : application.analysis_status === "completed"
                  ? (t("applications.reAnalyze") || "Re-analyze with AI")
                  : (t("applications.runAnalysis") || "Run AI Analysis")}
            </Button>
            <AICostHint cost={cvCheckCost} />
          </div>
        </Card>
      </div>

      {/* Dynamic Form Responses */}
      {application.responses && application.responses.length > 0 && (
        <Card title={t("applications.submittedAnswers") || "Submitted Application Answers"} subtitle={t("applications.submittedAnswersSubtitle")}>
          <ApplicationAnswers
            answers={application.responses}
            fileAction={
              <ResumeActions
                workerId={application.id}
                candidateName={application.name}
                resumePath={application.resume_path}
                variant="row"
              />
            }
          />
        </Card>
      )}

      {/* AI Analysis Section */}
      <Card
        title={t("applications.aiAnalysisTitle")}
        subtitle={t("applications.aiAnalysisSubtitle")}
        action={
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            {analysis && (
              isTranslating ? (
                <span className="badge badge--warning" style={{ fontSize: "0.75rem" }}>
                  <Languages size={12} style={{ display: "inline", marginRight: "4px" }} />
                  {t("applications.translatingBadge")}
                </span>
              ) : isFallback ? (
                <span
                  className="badge badge--neutral"
                  style={{ fontSize: "0.75rem" }}
                  title={t("applications.translationError")}
                >
                  {t("applications.showingOriginalBadge")}
                </span>
              ) : !isOriginal ? (
                <span className="badge badge--info" style={{ fontSize: "0.75rem" }}>
                  <Languages size={12} style={{ display: "inline", marginRight: "4px" }} />
                  {t("applications.translatedBadge")}
                </span>
              ) : null
            )}
            {application.analysis_status !== "analyzing" ? (
              <Button
                variant="secondary"
                onClick={() => handleRunAnalysis(true)}
                disabled={analysisDisabled}
                icon={<RefreshCw size={14} />}
              >
                {analyzing ? (t("common.loading") || "Analyzing…") : (t("applications.refreshAnalysis") || "Refresh Analysis")}
              </Button>
            ) : undefined}
          </div>
        }
      >
        {application.analysis_status === "analyzing" || analyzing ? (
          <div className="loading-state loading-state--analysis" role="status">
            <BrandLoader size="sm" decorative />
            <div>
              <p className="loading-state-title">
                {t("applications.analyzing") || "Analyzing resume against job requirements…"}
              </p>
              {pollTimedOut && <p className="muted-note">{t("applications.analysisStillRunning")}</p>}
            </div>
          </div>
        ) : !analysis ? (
          <EmptyState
            title={t("applications.noAnalysis") || "No AI analysis yet"}
            message={t("applications.noAnalysisMessage")}
            action={
              <Button
                variant="primary"
                onClick={() => handleRunAnalysis(true)}
                disabled={analysisDisabled}
                icon={<Sparkles size={15} />}
              >
                {t("applications.runAnalysis") || "Run AI Analysis"}
              </Button>
            }
          />
        ) : (
          <div
            className="analysis"
            style={{
              opacity: isTranslating ? 0.6 : 1,
              transition: "opacity 0.2s ease-in-out",
            }}
          >
            <div className="analysis-score">
              <div
                className="analysis-score-ring"
                style={{ "--score": `${matchPercentage * 3.6}deg` } as CSSProperties}
              >
                <span>{matchPercentage}%</span>
              </div>
              <div>
                <h3>{t("candidates.matchScore") || "Match Score"}</h3>
                <p>{t("candidates.matchSubtitle")}</p>
                <AIScoreNote model={analysis.model} promptVersion={analysis.prompt_version} />
              </div>
            </div>

            {/* Advisory AI Recommendation */}
            {aiRec && (
              <div
                className="alert alert--info"
                style={{ marginTop: "1rem", marginBottom: "1.5rem" }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                  <StatusBadge kind="hiring" value={analysis.ai_recommendation as AIRecommendationType} />
                  <div>
                    <strong>{t("applications.aiRecommendation", { label: aiRec.label })}</strong>
                    <div style={{ fontSize: "0.875rem", color: "var(--color-text-secondary)" }}>
                      {aiRec.desc}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* Summary */}
            {analysis.summary && (
              <div style={{ marginBottom: "1.5rem" }}>
                <h4 className="mini-heading">{t("applications.summary") || "Summary"}</h4>
                <p className="analysis-summary">{analysis.summary}</p>
              </div>
            )}

            {/* Matched vs Missing Requirements */}
            <div className="analysis-skills" style={{ marginBottom: "1.5rem" }}>
              <div>
                <h4>{t("candidates.matchedRequirements") || "Matched Requirements"}</h4>
                {analysis.matched_requirements?.length === 0 ? (
                  <p className="muted-note">{t("common.noData") || "No specific requirements matched."}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.matched_requirements?.map((req, idx) => (
                      <li key={idx} className="skill-match">
                        <span aria-hidden="true"><CheckCircle2 size={14} style={{ display: "inline", verticalAlign: "middle" }} /></span> {req}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4>{t("candidates.missingRequirements") || "Missing Requirements"}</h4>
                {analysis.missing_requirements?.length === 0 ? (
                  <p className="muted-note">{t("applications.allRequirementsMet")}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.missing_requirements?.map((req, idx) => (
                      <li key={idx} className="skill-missing">
                        <span aria-hidden="true"><AlertCircle size={14} style={{ display: "inline", verticalAlign: "middle" }} /></span> {req}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {/* Matched vs Missing Skills */}
            <div className="analysis-skills" style={{ marginBottom: "1.5rem" }}>
              <div>
                <h4>{t("candidates.matchedSkills") || "Matched Skills"}</h4>
                {analysis.matched_skills?.length === 0 ? (
                  <p className="muted-note">{t("common.noData") || "None extracted."}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.matched_skills?.map((skill, idx) => (
                      <li key={idx} className="skill-match">
                        <span aria-hidden="true"><CheckCircle2 size={14} style={{ display: "inline", verticalAlign: "middle" }} /></span> {skill}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4>{t("candidates.missingSkills") || "Missing Skills"}</h4>
                {analysis.missing_skills?.length === 0 ? (
                  <p className="muted-note">{t("applications.allSkillsMatched")}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.missing_skills?.map((skill, idx) => (
                      <li key={idx} className="skill-missing">
                        <span aria-hidden="true"><AlertCircle size={14} style={{ display: "inline", verticalAlign: "middle" }} /></span> {skill}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {/* Strengths & Weaknesses / Risks */}
            <div className="candidate-grid" style={{ marginBottom: "1.5rem" }}>
              <div>
                <h4 className="mini-heading">{t("candidates.strengths") || "Strengths"}</h4>
                {analysis.strengths?.length === 0 ? (
                  <p className="muted-note">{t("common.noData") || "No standout strengths recorded."}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.strengths?.map((s, idx) => (
                      <li key={idx} className="skill-match">
                        + {s}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4 className="mini-heading">{t("candidates.weaknesses") || "Weaknesses / Potential Risks"}</h4>
                {analysis.weaknesses?.length === 0 && analysis.risks?.length === 0 ? (
                  <p className="muted-note">{t("common.noData") || "No specific risks or weaknesses identified."}</p>
                ) : (
                  <ul className="skill-list">
                    {analysis.weaknesses?.map((w, idx) => (
                      <li key={idx} className="skill-missing">
                        ! {w}
                      </li>
                    ))}
                    {analysis.risks?.map((r, idx) => (
                      <li key={idx} className="skill-missing">
                        ⚠ {r}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {/* Experience & Education breakdown */}
            {(analysis.experience_analysis || analysis.education_analysis) && (
              <div className="candidate-grid" style={{ marginBottom: "1.5rem" }}>
                {analysis.experience_analysis && (
                  <div>
                    <h4 className="mini-heading">{t("candidates.experienceAnalysis") || "Experience Analysis"}</h4>
                    <p style={{ fontSize: "0.9375rem" }}>{analysis.experience_analysis}</p>
                  </div>
                )}
                {analysis.education_analysis && (
                  <div>
                    <h4 className="mini-heading">{t("candidates.educationAnalysis") || "Education Analysis"}</h4>
                    <p style={{ fontSize: "0.9375rem" }}>{analysis.education_analysis}</p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </Card>

      {/* Comparative Analysis - Two Dimensions */}
      <ComparativeAnalysis
        applicationId={application.id}
        jobId={application.job_id}
        requirementsFitScore={matchPercentage}
        isAnalyzed={application.analysis_status === "completed"}
      />

      {/* Resume File Card */}
      <Card
        title={t("candidates.resume") || "Resume"}
        subtitle={application.resume_path ? t("applications.resumeFileType", { type: (application.resume_path.split(".").pop() || "").toUpperCase() }) : t("applications.noResume")}
        action={
          application.resume_path ? (
            <ResumeActions
              workerId={application.id}
              candidateName={application.name}
              resumePath={application.resume_path}
            />
          ) : undefined
        }
      >
        {!application.resume_path && <p className="muted-note">{t("applications.noResume")}</p>}
      </Card>

      <ConfirmDialog
        open={confirmDelete}
        title={t("applications.deleteTitle")}
        message={t("applications.deleteMessage", { name: application.name })}
        confirmLabel={t("common.delete") || "Delete"}
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}
