import { useId, useRef, useState, type DragEvent, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { FileUp, Mail } from "lucide-react";
import Modal from "../ui/Modal";
import Button from "../ui/Button";
import Select from "../forms/Select";
import FormField from "../forms/FormField";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  createApplicationFromCv,
  parseCv,
  type CvDraft,
  type CvDraftField,
} from "../../services/applicationsService";
import { ApiError, getErrorMessage } from "../../utils/apiError";
import { formatDate } from "../../utils/date";
import { CV_ACCEPT, cvFileProblem } from "../../utils/cvUpload";
import type { CandidateDetail } from "../../types/candidate";
import type { JobInput } from "../../types/job";

/** Mount it only while the dialog is open: each mount starts a fresh upload. */
type Props = {
  onClose: () => void;
  jobs: JobInput[];
  /** Vacancy picked in the page filter, preselected here. */
  defaultJobId?: number;
  /** Called with the saved application. */
  onSaved: (application: CandidateDetail) => void;
};

type Values = { name: string; email: string; phone: string; years: string };

const AI_MESSAGE: Record<CvDraft["ai_status"], string> = {
  completed: "aiCompleted",
  no_text: "aiNoText",
  limit_reached: "aiLimitReached",
  not_configured: "aiNotConfigured",
  failed: "aiFailed",
};

const EMAIL_MESSAGE: Partial<Record<CvDraft["email_status"], string>> = {
  missing: "emailMissing",
  invalid: "emailInvalid",
  no_mail_server: "emailNoMailServer",
};

function valuesFrom(draft: CvDraft): Values {
  return {
    name: draft.name,
    email: draft.email,
    phone: draft.phone,
    years: draft.years_of_experience == null ? "" : String(draft.years_of_experience),
  };
}

/** Years field: empty, or a number 0-60. */
function parseYears(raw: string): number | null | undefined {
  const text = raw.trim().replace(",", ".");
  if (!text) return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 60 ? value : undefined;
}

/**
 * HR uploads a candidate's CV: pick the vacancy and file, AI fills a draft,
 * HR checks the yellow fields and saves. Nothing is created before Save. On
 * Save the candidate gets the "review started" email unless HR unticks it.
 */
export default function CvUploadModal({ onClose, jobs, defaultJobId, onSaved }: Props) {
  const { t } = useLanguage();
  const c = (key: string, params?: Record<string, string | number>) =>
    t(`applications.cvUpload.${key}`, params);
  const fileInputId = useId();
  const fileInput = useRef<HTMLInputElement>(null);

  const [jobId, setJobId] = useState(() =>
    defaultJobId ? String(defaultJobId) : jobs.length === 1 ? String(jobs[0].id) : "",
  );
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [draft, setDraft] = useState<CvDraft | null>(null);
  const [values, setValues] = useState<Values>({ name: "", email: "", phone: "", years: "" });
  const [busy, setBusy] = useState<"read" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<keyof Values, string>>>({});
  const [notifyCandidate, setNotifyCandidate] = useState(true);

  function pickFile(next: File | null) {
    setError(null);
    if (!next) return;
    const problem = cvFileProblem(next);
    if (problem) {
      setFile(null);
      setError(c(`errors.${problem}`));
      return;
    }
    setFile(next);
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    pickFile(event.dataTransfer.files?.[0] ?? null);
  }

  async function readCv() {
    if (!jobId) return setError(c("errors.chooseJob"));
    if (!file) return setError(c("errors.chooseFile"));
    setBusy("read");
    setError(null);
    try {
      const result = await parseCv(Number(jobId), file);
      setDraft(result);
      setValues(valuesFrom(result));
      setFieldErrors({});
    } catch (err) {
      setError(getErrorMessage(err, t("errors.unknownTitle")));
    } finally {
      setBusy(null);
    }
  }

  function backToFile() {
    setDraft(null);
    setFile(null);
    setError(null);
    if (fileInput.current) fileInput.current.value = "";
  }

  async function save(event?: FormEvent) {
    event?.preventDefault();
    if (!draft || busy !== null) return;
    const errors: Partial<Record<keyof Values, string>> = {};
    if (!values.name.trim()) errors.name = c("errors.nameRequired");
    const years = parseYears(values.years);
    if (years === undefined) errors.years = c("errors.years");
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setBusy("save");
    setError(null);
    try {
      const saved = await createApplicationFromCv({
        job_id: draft.job_id,
        draft_token: draft.draft_token,
        name: values.name.trim(),
        email: values.email.trim(),
        phone: values.phone.trim(),
        years_of_experience: years ?? null,
        notify_candidate: notifyCandidate && values.email.trim() !== "",
      });
      onSaved(saved);
    } catch (err) {
      // 410: the draft expired or was already saved; start again from the file.
      if (err instanceof ApiError && err.status === 410) backToFile();
      setError(getErrorMessage(err, t("errors.unknownTitle")));
    } finally {
      setBusy(null);
    }
  }

  const unsure = new Set<CvDraftField>(draft?.unsure_fields ?? []);
  const fieldClass = (field: CvDraftField, key: keyof Values) =>
    `field-input${fieldErrors[key] ? " field-input--error" : unsure.has(field) ? " field-input--unsure" : ""}`;
  const others = (options: string[], current: string) => {
    const rest = options.filter((option) => option !== current);
    return rest.length ? c("alsoInCv", { values: rest.join(", ") }) : undefined;
  };
  const fieldHint = (field: CvDraftField, extra?: string) =>
    [unsure.has(field) ? c("unsure") : null, extra].filter(Boolean).join(" · ") || undefined;

  const hasEmail = values.email.trim() !== "";
  const emailNote =
    draft && values.email.trim() === draft.email ? EMAIL_MESSAGE[draft.email_status] : undefined;

  const footer = draft ? (
    <>
      <Button variant="secondary" onClick={backToFile} disabled={busy !== null}>
        {c("otherFile")}
      </Button>
      <Button onClick={() => void save()} loading={busy === "save"} disabled={busy === "read"}>
        {c("save")}
      </Button>
    </>
  ) : (
    <>
      <Button variant="secondary" onClick={onClose} disabled={busy !== null}>
        {t("common.cancel")}
      </Button>
      <Button
        icon={<FileUp size={16} />}
        onClick={readCv}
        loading={busy === "read"}
        disabled={busy === "save" || !jobId || !file}
      >
        {c("read")}
      </Button>
    </>
  );

  return (
    <Modal
      open
      onClose={onClose}
      title={draft ? c("reviewTitle") : c("title")}
      description={draft ? c("reviewDescription") : c("description")}
      footer={footer}
      size="lg"
      busy={busy !== null}
    >
      {error && (
        <div className="alert alert--error" role="alert">
          {error}
        </div>
      )}

      {!draft ? (
        <div className="cv-upload">
          <Select
            label={c("job")}
            value={jobId}
            onChange={setJobId}
            required
            options={[
              { value: "", label: c("selectJob") },
              ...jobs.map((job) => ({
                value: String(job.id),
                label: `${job.company_name} — ${job.position}`,
              })),
            ]}
          />
          <div className="field">
            <span className="field-label">
              {c("file")}
              <span aria-hidden="true"> *</span>
            </span>
            <input
              ref={fileInput}
              id={fileInputId}
              type="file"
              className="visually-hidden cv-file-input"
              accept={CV_ACCEPT}
              onChange={(event) => pickFile(event.target.files?.[0] ?? null)}
            />
            <label
              htmlFor={fileInputId}
              className={`cv-dropzone${dragging ? " cv-dropzone--active" : ""}`}
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <FileUp size={22} aria-hidden="true" />
              <span>{file ? file.name : c("dropHere")}</span>
            </label>
            <p className="field-hint">{c("fileHint")}</p>
          </div>
          <p className="field-hint">{c("costHint")}</p>
        </div>
      ) : (
        <form className="cv-upload" onSubmit={save} noValidate>
          <p className={`alert ${draft.ai_status === "completed" ? "alert--info" : "alert--warning"}`} role="status">
            {draft.ai_status === "completed" && draft.quota_charged
              ? c("aiCompletedCharged")
              : c(AI_MESSAGE[draft.ai_status])}
          </p>

          {draft.duplicates.map((duplicate) => (
            <p
              key={duplicate.application_id}
              className={`alert ${duplicate.same_job ? "alert--warning" : "alert--info"}`}
            >
              {duplicate.same_job
                ? c("duplicateSameJob", { date: formatDate(duplicate.submitted_at) })
                : c("duplicateOtherJob", {
                    position: duplicate.position,
                    company: duplicate.company_name,
                  })}{" "}
              <Link to={`/applications/${duplicate.application_id}`} target="_blank" rel="noopener noreferrer">
                {c("openApplication")}
              </Link>
            </p>
          ))}

          <FormField label={t("common.full_name")} required hint={fieldHint("name")} error={fieldErrors.name}>
            {(id) => (
              <input
                id={id}
                className={fieldClass("name", "name")}
                value={values.name}
                maxLength={255}
                autoComplete="off"
                onChange={(event) => setValues((v) => ({ ...v, name: event.target.value }))}
              />
            )}
          </FormField>
          <FormField
            label={t("common.email")}
            hint={fieldHint("email", [emailNote ? c(emailNote) : null, others(draft.email_options, values.email)].filter(Boolean).join(" · "))}
          >
            {(id) => (
              <input
                id={id}
                type="email"
                className={fieldClass("email", "email")}
                value={values.email}
                maxLength={255}
                autoComplete="off"
                onChange={(event) => setValues((v) => ({ ...v, email: event.target.value }))}
              />
            )}
          </FormField>
          <FormField label={t("common.phone")} hint={fieldHint("phone", others(draft.phone_options, values.phone))}>
            {(id) => (
              <input
                id={id}
                type="tel"
                className={fieldClass("phone", "phone")}
                value={values.phone}
                maxLength={32}
                autoComplete="off"
                onChange={(event) => setValues((v) => ({ ...v, phone: event.target.value }))}
              />
            )}
          </FormField>
          <FormField
            label={t("common.years_of_experience")}
            hint={fieldHint("years_of_experience")}
            error={fieldErrors.years}
          >
            {(id) => (
              <input
                id={id}
                inputMode="decimal"
                className={fieldClass("years_of_experience", "years")}
                value={values.years}
                maxLength={5}
                autoComplete="off"
                onChange={(event) => setValues((v) => ({ ...v, years: event.target.value }))}
              />
            )}
          </FormField>

          <div className="cv-upload-notify">
            <label className="toggle-row">
              <input
                type="checkbox"
                checked={notifyCandidate && hasEmail}
                disabled={!hasEmail || busy !== null}
                onChange={(event) => setNotifyCandidate(event.target.checked)}
              />
              <Mail size={16} aria-hidden="true" />
              {c("notifyCandidate")}
            </label>
            <p className="field-hint">
              {hasEmail ? (notifyCandidate ? c("notifyHint") : c("notifyOffHint")) : c("notifyNoEmail")}
            </p>
          </div>
          <p className="field-hint">{c("fullCheckHint")}</p>
        </form>
      )}
    </Modal>
  );
}
