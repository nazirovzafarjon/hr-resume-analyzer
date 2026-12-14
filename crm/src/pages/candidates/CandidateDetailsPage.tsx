import { useEffect, useState, type CSSProperties } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, CheckCircle2, AlertCircle, Trash2, Languages } from "lucide-react";
import { useTranslatedAnalysis } from "../../hooks/useTranslatedAnalysis";
import {
  getWorker,
  updateWorker,
  deleteWorker,
} from "../../services/applicationsService";
import { formatDate } from "../../utils/date";
import PageHeader from "../../components/ui/PageHeader";
import BackButton from "../../components/ui/BackButton";
import PageMeta from "../../components/seo/PageMeta";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import EmptyState from "../../components/ui/EmptyState";
import StatusBadge from "../../components/ui/StatusBadge";
import ApplicationStatusBadge from "../../components/ui/ApplicationStatusBadge";
import Select from "../../components/forms/Select";
import ApplicationAnswers from "../../components/applications/ApplicationAnswers";
import ApplicationSourceBadges from "../../components/applications/ApplicationSourceBadges";
import ProfileLinks from "../../components/applications/ProfileLinks";
import ComparativeAnalysis from "../../components/applications/ComparativeAnalysis";
import ResumeActions from "../../components/applications/ResumeActions";
import ConfirmDialog from "../../components/ui/ConfirmDialog";
import { Skeleton, SkeletonText } from "../../components/ui/Skeleton";
import { useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
import AIScoreNote from "../../components/candidate/AIScoreNote";
import type {
  CandidateDetail,
  HiringStatus,
  InterviewStatus,
} from "../../types/candidate";

/** /candidates/:id — candidate profile, interview progress, and stored AI screening. */
export default function CandidateDetailsPage() {
  const { t } = useLanguage();
  const notify = useNotify();
  const params = useParams();
  const navigate = useNavigate();
  const id = Number(params.id);

  const [candidate, setCandidate] = useState<CandidateDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const rawAnalysis = candidate?.analysis;
  const {
    translatedAnalysis,
    isTranslating,
    isOriginal,
    isFallback,
  } = useTranslatedAnalysis(rawAnalysis, candidate?.id);
  const analysis = translatedAnalysis ?? rawAnalysis;
  const matchScore = Math.round(candidate?.ai_score || (analysis?.match_percentage ?? 0));

  const interviewOptions: { value: InterviewStatus; label: string }[] = [
    { value: "not_completed", label: t("statusMeta.interview.not_completed") || "Not completed" },
    { value: "in_process", label: t("statusMeta.interview.in_process") || "In process" },
    { value: "completed", label: t("statusMeta.interview.completed") || "Completed" },
  ];

  const hiringOptions: { value: HiringStatus; label: string }[] = [
    { value: "strong_hire", label: t("statusMeta.hiring.strong_hire") || "Strong Hire" },
    { value: "hire", label: t("statusMeta.hiring.hire") || "Hire" },
    { value: "weak_hire", label: t("statusMeta.hiring.weak_hire") || "Weak Hire" },
    { value: "do_not_hire", label: t("statusMeta.hiring.do_not_hire") || "Do Not Hire" },
  ];

  useEffect(() => {
    let cancelled = false;
    async function loadCandidate() {
      setLoading(true);
      setError(null);
      try {
        const data = await getWorker(id);
        if (!cancelled) setCandidate(data);
      } catch (err: unknown) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : t("errors.notFoundMessage") || "Candidate not found");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadCandidate();
    return () => {
      cancelled = true;
    };
  }, [id, t]);

  const setHiringDecision = async (status: HiringStatus) => {
    if (!candidate) return;
    try {
      const updated = await updateWorker(candidate.id, { hiring_status: status });
      setCandidate(updated);
      notify.success(t("toast.statusUpdated") || "Hiring decision updated");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.saveFailed") || "Failed to update hiring status";
      setActionError(msg);
      notify.error(t("toast.saveFailed") || "Failed", msg);
    }
  };

  const setInterviewStatus = async (status: InterviewStatus) => {
    if (!candidate) return;
    try {
      const updated = await updateWorker(candidate.id, { interview_status: status });
      setCandidate(updated);
      notify.success(t("toast.statusUpdated") || "Interview status updated");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.saveFailed") || "Failed to update interview status";
      setActionError(msg);
      notify.error(t("toast.saveFailed") || "Failed", msg);
    }
  };

  const handleDelete = async () => {
    if (!candidate) return;
    try {
      await deleteWorker(candidate.id);
      notify.success(t("toast.jobDeleted") || "Candidate removed");
      navigate("/candidates");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t("toast.deleteFailed") || "Failed to remove candidate";
      setActionError(msg);
      notify.error(t("toast.deleteFailed") || "Failed", msg);
    }
  };

  if (loading) {
    return (
      <div className="page">
        <PageHeader title={t("pages.candidateDetails") || "Candidate Details"} description={t("common.loading") || "Loading candidate…"} />
        <Card>
          <Skeleton variant="title" />
          <SkeletonText lines={3} />
        </Card>
      </div>
    );
  }

  if (error || !candidate) {
    return (
      <div className="page">
        <PageHeader title={t("labels.notFoundTitle") || "Candidate not found"} description={t("errors.notFoundMessage") || "This candidate may have been removed."} />
        <Card>
          <EmptyState
            tone="error"
            title={t("labels.notFoundTitle") || "Candidate not found"}
            message={error || (t("errors.notFoundMessage") || "The candidate you are looking for may have been deleted.")}
            action={
              <Button to="/candidates" icon={<ArrowLeft size={16} />}>
                {t("common.back") || "Back to candidates"}
              </Button>
            }
          />
        </Card>
      </div>
    );
  }


  return (
    <div className="page">
      <PageMeta title={candidate.name} noindex />
      <div className="candidate-hero">
        <PageHeader
          title={candidate.name}
          description={`${candidate.position ? `${candidate.position} · ${candidate.company_name}` : candidate.email}`}
          backButton={<BackButton fallbackPath="/candidates" />}
        />
        <div className="candidate-hero-badges">
          <StatusBadge kind="hiring" value={candidate.hiring_status} />
          <StatusBadge kind="interview" value={candidate.interview_status} />
          <ApplicationSourceBadges
            source={candidate.source}
            candidate_notified_at={candidate.candidate_notified_at}
            candidate_notification={candidate.candidate_notification}
          />
          <Button variant="secondary" to={`/applications/${candidate.id}`}>
            {t("candidates.viewApplication") || "View Application"}
          </Button>
          <Button variant="danger-subtle" onClick={() => setConfirmDelete(true)} icon={<Trash2 size={16} />}>
            {t("common.delete") || "Remove"}
          </Button>
        </div>
        <ProfileLinks answers={candidate.responses} />
      </div>

      {actionError && (
        <div className="alert alert--error" style={{ marginBottom: "1.5rem" }}>
          {actionError}
        </div>
      )}

      <div className="candidate-grid">
        {/* Candidate Info */}
        <Card title={t("candidates.info") || "Candidate Information"}>
          <dl className="detail-list">
            <dt>{t("common.full_name") || t("auth.name") || "Full name"}</dt>
            <dd>{candidate.name}</dd>
            <dt>{t("common.email") || t("auth.email") || "Email"}</dt>
            <dd>{candidate.email}</dd>
            <dt>{t("jobs.position") || "Applied position"}</dt>
            <dd>{candidate.position || "—"}</dd>
            <dt>{t("jobs.company") || "Company"}</dt>
            <dd>{candidate.company_name || "—"}</dd>
            <dt>{t("labels.status") || "Application Stage"}</dt>
            <dd>
              <ApplicationStatusBadge value={candidate.application_status} />
            </dd>
            <dt>{t("candidates.appliedDate") || "Candidate Since"}</dt>
            <dd>{formatDate(candidate.candidate_at || candidate.created_at)}</dd>
          </dl>
        </Card>

        {/* Manual HR Hiring Decision */}
        <Card title={t("candidates.hiringDecision") || "HR Hiring Decision"}>
          <div className="recommendation" style={{ marginBottom: "1rem" }}>
            <StatusBadge kind="hiring" value={candidate.hiring_status} />
          </div>
          <Select
            label={t("candidates.setDecision") || "Set Hiring Decision"}
            value={candidate.hiring_status}
            onChange={(v) => setHiringDecision(v as HiringStatus)}
            options={hiringOptions}
          />
        </Card>

        {/* Manual Interview Status & Progress */}
        <Card
          title={t("candidates.interviewProgress") || "Interview Progress"}
          action={
            <Link to="/interviews" className="btn btn--secondary btn--sm">
              {t("nav.interviews") || "Manage Interviews"}
            </Link>
          }
        >
          <p className="muted-note" style={{ marginBottom: "1rem" }}>
            {t("interviews.description") || "Interviews are manually scheduled and evaluated by HR."}
          </p>
          <fieldset className="radio-list">
            <legend className="sr-only">{t("interviewFilter")}</legend>
            {interviewOptions.map((option) => (
              <label key={option.value} className="radio-option">
                <input
                  type="radio"
                  name="interview-status"
                  value={option.value}
                  checked={candidate.interview_status === option.value}
                  onChange={() => setInterviewStatus(option.value)}
                />
                <span>{option.label}</span>
              </label>
            ))}
          </fieldset>

          {candidate.interviews && candidate.interviews.length > 0 && (
            <div style={{ marginTop: "1.5rem" }}>
              <h4 className="mini-heading">{t("interviews.title") || "Scheduled Rounds"}</h4>
              <ul className="bar-list">
                {candidate.interviews.map((iv) => (
                  <li key={iv.id} className="bar-item">
                    <span className="bar-label">{iv.interviewer}</span>
                    <span className="bar-value">{formatDate(iv.scheduled_at)}</span>
                    {iv.notes && <p className="table-secondary" style={{ width: "100%", marginTop: "0.25rem" }}>{t("interviews.notesInline", { notes: iv.notes })}</p>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      </div>

      {/* Submitted Dynamic Form Responses */}
      {candidate.responses && candidate.responses.length > 0 && (
        <Card title={t("applications.submittedAnswers") || "Submitted Application Answers"} subtitle={t("applications.submittedAnswersSubtitle")}>
          <ApplicationAnswers
            answers={candidate.responses}
            fileAction={
              <ResumeActions
                workerId={candidate.id}
                candidateName={candidate.name}
                resumePath={candidate.resume_path}
                variant="row"
              />
            }
          />
        </Card>
      )}

      {/* Saved AI Resume Analysis */}
      <Card
        title={t("candidates.aiScreening") || "Stored AI Screening Analysis"}
        subtitle={t("candidates.aiScreeningSubtitle")}
        action={
          analysis ? (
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
          ) : undefined
        }
      >
        {!analysis ? (
          <EmptyState
            title={t("applications.noAnalysis") || "No AI analysis recorded"}
            message={t("candidates.noAnalysisMessage")}
            action={
              <Link to={`/applications/${candidate.id}`} className="btn btn--primary">
                {t("candidates.viewApplication") || "Go to Application"}
              </Link>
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
                style={{ "--score": `${matchScore * 3.6}deg` } as CSSProperties}
              >
                <span>{matchScore}%</span>
              </div>
              <div>
                <h3>{t("candidates.matchScore") || "Match Score"}</h3>
                <p>{t("candidates.matchSubtitle")}</p>
                <AIScoreNote model={analysis.model} promptVersion={analysis.prompt_version} />
              </div>
            </div>

            {analysis.summary && (
              <div style={{ marginBottom: "1.5rem" }}>
                <h4 className="mini-heading">{t("applications.summary") || "Summary"}</h4>
                <p className="analysis-summary">{analysis.summary}</p>
              </div>
            )}

            <div className="analysis-skills" style={{ marginBottom: "1.5rem" }}>
              <div>
                <h4>{t("candidates.matchedSkills") || "Matched Skills & Requirements"}</h4>
                {analysis.matched_skills?.length === 0 ? (
                  <p className="muted-note">{t("common.noData") || "None recorded."}</p>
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
                <h4>{t("candidates.missingSkills") || "Missing Skills & Requirements"}</h4>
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

            {(analysis.strengths?.length > 0 || analysis.weaknesses?.length > 0) && (
              <div className="candidate-grid" style={{ marginBottom: "1.5rem" }}>
                {analysis.strengths?.length > 0 && (
                  <div>
                    <h4 className="mini-heading">{t("candidates.strengths") || "Key Strengths"}</h4>
                    <ul className="skill-list">
                      {analysis.strengths.map((s, idx) => (
                        <li key={idx} className="skill-match">+ {s}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {analysis.weaknesses?.length > 0 && (
                  <div>
                    <h4 className="mini-heading">{t("candidates.weaknesses") || "Potential Weaknesses / Gaps"}</h4>
                    <ul className="skill-list">
                      {analysis.weaknesses.map((w, idx) => (
                        <li key={idx} className="skill-missing">! {w}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            {(analysis.experience_analysis || analysis.education_analysis) && (
              <div className="candidate-grid">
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
      {candidate.job_id ? (
        <ComparativeAnalysis
          applicationId={candidate.id}
          jobId={candidate.job_id}
          requirementsFitScore={matchScore}
          isAnalyzed={candidate.analysis_status === "completed" || !!candidate.analysis}
        />
      ) : null}

      {/* Resume Card */}
      <Card
        title={t("candidates.resume") || "Resume"}
        subtitle={candidate.resume_path ? t("applications.resumeFileType", { type: (candidate.resume_path.split(".").pop() || "").toUpperCase() }) : t("applications.noResume")}
        action={
          candidate.resume_path ? (
            <ResumeActions
              workerId={candidate.id}
              candidateName={candidate.name}
              resumePath={candidate.resume_path}
            />
          ) : undefined
        }
      >
        {!candidate.resume_path && <p className="muted-note">{t("applications.noResume")}</p>}
      </Card>

      <ConfirmDialog
        open={confirmDelete}
        title={t("candidates.deleteTitle")}
        message={t("candidates.deleteMessage", { name: candidate.name })}
        confirmLabel={t("common.delete") || "Remove"}
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}