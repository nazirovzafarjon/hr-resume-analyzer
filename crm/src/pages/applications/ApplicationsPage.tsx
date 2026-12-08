import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import ResumeActions from "../../components/applications/ResumeActions";
import ApplicationSourceBadges from "../../components/applications/ApplicationSourceBadges";
import CvUploadModal from "../../components/applications/CvUploadModal";
import { FileUp, Sparkles } from "lucide-react";
import { fetchApplications } from "../../services/applicationsService";
import { fetchJobs } from "../../services/jobsService";
import { formatDate } from "../../utils/date";
import PageHeader from "../../components/ui/PageHeader";
import PageMeta from "../../components/seo/PageMeta";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import EmptyState from "../../components/ui/EmptyState";
import FilterBar from "../../components/ui/FilterBar";
import StatCard from "../../components/ui/StatCard";
import Table, { type TableColumn } from "../../components/ui/Table";
import { SkeletonTable } from "../../components/ui/Skeleton";
import ApplicationStatusBadge, { AnalysisStatusBadge } from "../../components/ui/ApplicationStatusBadge";
import AutoAnalyzeModal from "../../components/applications/AutoAnalyzeModal";
import { useLanguage } from "../../contexts/LanguageContext";
import { useToast } from "../../contexts/ToastContext";
import { scoreTone } from "../../utils/statusLabels";
import { getErrorMessage } from "../../utils/apiError";
import type { Candidate, ApplicationStatus } from "../../types/candidate";
import type { JobInput } from "../../types/job";

const STATUS_FILTERS: ApplicationStatus[] = [
  "new",
  "reviewing",
  "shortlisted",
  "interview",
  "hired",
  "rejected",
  "withdrawn",
];

/**
 * /applications — the HR review desk.
 *
 * Answers three questions at a glance: who applied, what the AI thinks of them,
 * and where the application currently sits. Summary cards on top, then a
 * filterable table ordered so the most actionable rows are easy to scan.
 */
export default function ApplicationsPage() {
  const { t } = useLanguage();
  const { notify } = useToast();
  const navigate = useNavigate();
  const [applications, setApplications] = useState<Candidate[]>([]);
  const [jobs, setJobs] = useState<JobInput[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  // `?job=<id>` (from a job's "View applications" action) pre-selects that job.
  const [searchParams] = useSearchParams();
  const [jobFilter, setJobFilter] = useState(() => searchParams.get("job") ?? "all");
  const [statusFilter, setStatusFilter] = useState<ApplicationStatus | "all">("all");
  const [autoAnalyzeOpen, setAutoAnalyzeOpen] = useState(false);
  const [cvUploadOpen, setCvUploadOpen] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<number | undefined>();
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    async function loadData() {
      setLoading(true);
      setError(null);
      try {
        const [appsData, jobsData] = await Promise.all([
          fetchApplications(),
          fetchJobs().catch(() => [] as JobInput[]),
        ]);
        if (!cancelled) {
          setApplications(appsData);
          setJobs(jobsData);
        }
      } catch (err) {
        if (!cancelled) setError(getErrorMessage(err, t("errors.loadMessage")));
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadData();
    return () => {
      cancelled = true;
    };
  }, [t, reloadKey]);

  const filtersActive = search.trim() !== "" || jobFilter !== "all" || statusFilter !== "all";
  function clearFilters() {
    setSearch("");
    setJobFilter("all");
    setStatusFilter("all");
  }

  const stats = useMemo(() => {
    const count = (status: ApplicationStatus) =>
      applications.filter((app) => app.application_status === status).length;
    return {
      total: applications.length,
      fresh: count("new"),
      reviewing: count("reviewing"),
      shortlisted: count("shortlisted"),
    };
  }, [applications]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return applications.filter((app) => {
      const matchesSearch =
        !query ||
        app.name.toLowerCase().includes(query) ||
        app.email.toLowerCase().includes(query) ||
        app.position.toLowerCase().includes(query) ||
        app.company_name.toLowerCase().includes(query);
      const matchesJob = jobFilter === "all" || String(app.job_id) === jobFilter;
      const matchesStatus =
        statusFilter === "all" || app.application_status === statusFilter;
      return matchesSearch && matchesJob && matchesStatus;
    });
  }, [applications, search, jobFilter, statusFilter]);

  const columns = useMemo<TableColumn<Candidate>[]>(() => buildColumns(t), [t]);


  return (
    <div className="page">
      <PageMeta title={t("nav.applications")} noindex />
      <PageHeader
        title={t("applications.title")}
        description={t("applications.description")}
        action={
          <div className="page-header-actions">
            <Button
              variant="secondary"
              icon={<FileUp size={16} />}
              // A CV needs a vacancy to be uploaded for.
              disabled={loading || jobs.length === 0}
              title={!loading && jobs.length === 0 ? t("applications.goToJobs") : undefined}
              onClick={() => setCvUploadOpen(true)}
            >
              {t("applications.cvUpload.button")}
            </Button>
            <Button
              icon={<Sparkles size={16} />}
              // Nothing to analyse until the first application arrives.
              disabled={loading || applications.length === 0}
              title={!loading && applications.length === 0 ? t("applications.noApplications") : undefined}
              onClick={() => {
                setSelectedJobId(jobFilter !== "all" ? Number(jobFilter) : undefined);
                setAutoAnalyzeOpen(true);
              }}
            >
              {t("applications.autoAnalyze")}
            </Button>
          </div>
        }
      />

      <div className="stat-grid">
        <StatCard label={t("appStats.total")} value={stats.total} hint={t("appStats.totalHint")} />
        <StatCard label={t("appStats.fresh")} value={stats.fresh} hint={t("appStats.freshHint")} tone="info" />
        <StatCard label={t("appStats.reviewing")} value={stats.reviewing} hint={t("appStats.reviewingHint")} tone="warning" />
        <StatCard
          label={t("appStats.shortlisted")}
          value={stats.shortlisted}
          hint={t("appStats.shortlistedHint")}
          tone="primary"
        />
      </div>

      <Card flush>
        <FilterBar
          search={{ value: search, onChange: setSearch, placeholder: t("applications.searchPlaceholder") }}
          active={filtersActive}
          onClear={clearFilters}
        >
          <label className="toolbar-label">
            {t("nav.jobs")}
            <select
              className="field-select"
              value={jobFilter}
              onChange={(event) => setJobFilter(event.target.value)}
            >
              <option value="all">{t("allJobs")}</option>
              {jobs.map((job) => (
                <option key={job.id} value={String(job.id)}>
                  {job.company_name} — {job.position}
                </option>
              ))}
            </select>
          </label>

          <label className="toolbar-label">
            {t("labels.status")}
            <select
              className="field-select"
              value={statusFilter}
              onChange={(event) =>
                setStatusFilter(event.target.value as ApplicationStatus | "all")
              }
            >
              <option value="all">{t("applications.status.all")}</option>
              {STATUS_FILTERS.map((status) => (
                <option key={status} value={status}>
                  {t(`statusMeta.application.${status}`)}
                </option>
              ))}
            </select>
          </label>
        </FilterBar>

        {loading ? (
          <SkeletonTable rows={6} columns={5} />
        ) : error ? (
          <EmptyState
            tone="error"
            title={t("errors.loadTitle")}
            message={error}
            action={
              <Button variant="secondary" onClick={() => setReloadKey((key) => key + 1)}>
                {t("common.retry")}
              </Button>
            }
          />
        ) : applications.length === 0 ? (
          <EmptyState
            title={t("empty.applicationsTitle")}
            message={t("empty.applicationsMessage")}
            action={<Button variant="secondary" to="/jobs">{t("applications.goToJobs")}</Button>}
          />
        ) : filtered.length === 0 ? (
          <EmptyState
            title={t("empty.noMatchingTitle")}
            message={t("empty.noMatchingMessage")}
            action={<Button variant="secondary" onClick={clearFilters}>{t("common.clearFilters")}</Button>}
          />
        ) : (
          <Table rows={filtered} rowKey={(app) => app.id} columns={columns} caption={t("applications.title")} pageSize={20} />
        )}
      </Card>

      <AutoAnalyzeModal
        open={autoAnalyzeOpen}
        onClose={() => setAutoAnalyzeOpen(false)}
        onFinished={() => setReloadKey((key) => key + 1)}
        jobId={selectedJobId}
      />

      {cvUploadOpen && (
        <CvUploadModal
          onClose={() => setCvUploadOpen(false)}
          jobs={jobs}
          defaultJobId={jobFilter !== "all" ? Number(jobFilter) : undefined}
          onSaved={(saved) => {
            setCvUploadOpen(false);
            notify({ tone: "success", title: t("applications.cvUpload.saved") });
            navigate(`/applications/${saved.id}`);
          }}
          onBatchSaved={(count) => {
            setCvUploadOpen(false);
            notify({ tone: "success", title: t("applications.cvUpload.batch.savedMany", { count }) });
            setReloadKey((key) => key + 1);
          }}
        />
      )}
    </div>
  );
}
function buildColumns(t: (key: string) => string): TableColumn<Candidate>[] {
  return [
    {
      header: t("applications.candidate"),
      sort: (a, b) => a.name.localeCompare(b.name),
      render: (app) => (
        <div>
          <Link className="table-primary" to={`/applications/${app.id}`}>
            {app.name}
          </Link>
          <div className="table-secondary">{app.email}</div>
          {app.source === "hr_upload" && (
            <div className="table-badges">
              <ApplicationSourceBadges
                source={app.source}
                candidate_notified_at={app.candidate_notified_at}
                candidate_notification={app.candidate_notification}
              />
            </div>
          )}
        </div>
      ),
    },
    {
      header: t("applications.position"),
      render: (app) => (
        <div>
          <div className="table-primary">{app.position || "—"}</div>
          <div className="table-secondary">{app.company_name || "—"}</div>
        </div>
      ),
    },
    {
      header: t("applications.aiMatch"),
      sort: (a, b) => (a.ai_score || 0) - (b.ai_score || 0),
      render: (app) => {
        if (app.analysis_status === "analyzing") {
          return <span className="table-muted">{t("statusMeta.analysis.analyzing")}</span>;
        }
        const tone = scoreTone(app.analysis_status === "completed" ? app.ai_score : null);
        if (tone === "empty") return <span className="table-muted">—</span>;
        return (
          <span className={`score-pill score-pill--${tone}`}>{Math.round(app.ai_score)}%</span>
        );
      },
    },
    {
      header: t("applications.aiStatusColumn"),
      hideOnMobile: true,
      render: (app) => <AnalysisStatusBadge value={app.analysis_status} />,
    },
    {
      header: t("applications.applicationStatus"),
      render: (app) => <ApplicationStatusBadge value={app.application_status} />,
    },
    {
      header: t("applications.submitted"),
      hideOnMobile: true,
      sort: (a, b) => (a.submitted_at || "").localeCompare(b.submitted_at || ""),
      render: (app) => (
        <span className="table-muted">{formatDate(app.submitted_at || app.created_at)}</span>
      ),
    },
    {
      header: t("labels.actions"),
      hideOnMobile: true,
      headerClassName: "table-actions-cell",
      className: "table-actions-cell",
      render: (app) => (
        <span className="row-actions">
          <ResumeActions
            workerId={app.id}
            candidateName={app.name}
            resumePath={app.resume_path}
            variant="row"
          />
          <Link className="row-action" to={`/applications/${app.id}`}>
            {t("applications.view")}
          </Link>
        </span>
      ),
    },
  ];
}
