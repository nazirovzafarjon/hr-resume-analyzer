import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { Mail } from "lucide-react";
import FormField from "../forms/FormField";
import { useLanguage } from "../../contexts/LanguageContext";
import type { CvDraft, CvDraftField } from "../../services/applicationsService";
import { formatDate } from "../../utils/date";
import type { CvValues } from "./cvBatch";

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

type Props = {
  draft: CvDraft;
  values: CvValues;
  fieldErrors: Partial<Record<keyof CvValues, string>>;
  notify: boolean;
  busy: boolean;
  /** Other files in this batch with the same email. */
  sameEmailFiles: string[];
  onChange: (values: CvValues) => void;
  onNotifyChange: (notify: boolean) => void;
  onSubmit: () => void;
};

/**
 * Review form for one AI-read CV draft: HR checks the yellow (unsure) fields,
 * sees duplicates, and decides whether the candidate is emailed on save.
 */
export default function CvDraftForm({
  draft,
  values,
  fieldErrors,
  notify,
  busy,
  sameEmailFiles,
  onChange,
  onNotifyChange,
  onSubmit,
}: Props) {
  const { t } = useLanguage();
  const c = (key: string, params?: Record<string, string | number>) =>
    t(`applications.cvUpload.${key}`, params);

  const unsure = new Set<CvDraftField>(draft.unsure_fields);
  const fieldClass = (field: CvDraftField, key: keyof CvValues) =>
    `field-input${fieldErrors[key] ? " field-input--error" : unsure.has(field) ? " field-input--unsure" : ""}`;
  const others = (options: string[], current: string) => {
    const rest = options.filter((option) => option !== current);
    return rest.length ? c("alsoInCv", { values: rest.join(", ") }) : undefined;
  };
  const fieldHint = (field: CvDraftField, extra?: string) =>
    [unsure.has(field) ? c("unsure") : null, extra].filter(Boolean).join(" · ") || undefined;
  const set = (key: keyof CvValues) => (value: string) => onChange({ ...values, [key]: value });

  const hasEmail = values.email.trim() !== "";
  const emailNote = values.email.trim() === draft.email ? EMAIL_MESSAGE[draft.email_status] : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit();
  }

  return (
    <form className="cv-upload" onSubmit={submit} noValidate>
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

      {sameEmailFiles.length > 0 && (
        <p className="alert alert--warning">{c("batch.sameEmail", { files: sameEmailFiles.join(", ") })}</p>
      )}

      <FormField label={t("common.full_name")} required hint={fieldHint("name")} error={fieldErrors.name}>
        {(id) => (
          <input
            id={id}
            className={fieldClass("name", "name")}
            value={values.name}
            maxLength={255}
            autoComplete="off"
            onChange={(event) => set("name")(event.target.value)}
          />
        )}
      </FormField>
      <FormField
        label={t("common.email")}
        hint={fieldHint(
          "email",
          [emailNote ? c(emailNote) : null, others(draft.email_options, values.email)].filter(Boolean).join(" · "),
        )}
      >
        {(id) => (
          <input
            id={id}
            type="email"
            className={fieldClass("email", "email")}
            value={values.email}
            maxLength={255}
            autoComplete="off"
            onChange={(event) => set("email")(event.target.value)}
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
            onChange={(event) => set("phone")(event.target.value)}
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
            onChange={(event) => set("years")(event.target.value)}
          />
        )}
      </FormField>

      <div className="cv-upload-notify">
        <label className="toggle-row">
          <input
            type="checkbox"
            checked={notify && hasEmail}
            disabled={!hasEmail || busy}
            onChange={(event) => onNotifyChange(event.target.checked)}
          />
          <Mail size={16} aria-hidden="true" />
          {c("notifyCandidate")}
        </label>
        <p className="field-hint">
          {hasEmail ? (notify ? c("notifyHint") : c("notifyOffHint")) : c("notifyNoEmail")}
        </p>
      </div>
      <p className="field-hint">{c("fullCheckHint")}</p>
    </form>
  );
}
