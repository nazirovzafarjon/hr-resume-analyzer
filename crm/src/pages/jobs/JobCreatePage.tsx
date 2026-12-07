import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Check } from "lucide-react";
import { analyzeVacancy, createJob, publishApplicationForm } from "../../services/jobsService";
import { buildDefaultApplicationFields, reviewFieldsFromAnalysis, validateApplicationFields } from "../../utils/applicationFields";
import { LANGUAGE_LABELS, useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
import { useUnsavedChangesWarning } from "../../hooks/useUnsavedChangesWarning";
import SegmentedControl from "../../components/dashboard/SegmentedControl";
import PageHeader from "../../components/ui/PageHeader";
import BackButton from "../../components/ui/BackButton";
import PageMeta from "../../components/seo/PageMeta";
import Card from "../../components/ui/Card";
import Button from "../../components/ui/Button";
import TextInput from "../../components/forms/TextInput";
import TextArea from "../../components/forms/TextArea";
import SkillsInput from "../../components/forms/SkillsInput";
import RequirementFileUpload from "../../components/jobs/RequirementFileUpload";
import AIProcessingCard from "../../components/jobs/AIProcessingCard";
import JobAIAnalysisCard from "../../components/jobs/JobAIAnalysisCard";
import ApplicationFormBuilder from "../../components/application-form/ApplicationFormBuilder";
import ApplicationLinkCard from "../../components/application-form/ApplicationLinkCard";
import { FORM_LANGUAGES, type ApplicationFieldDef, type FormLanguage } from "../../types/applicationForm";
import type { JobAIAnalysisResult } from "../../types/job";
import { getAiErrorMessage, getErrorMessage } from "../../utils/apiError";

type Step = "input" | "processing" | "review" | "published";

/** Each language under its own name, as in the interface language selector. */
const FORM_LANGUAGE_OPTIONS = FORM_LANGUAGES.map((value) => ({
  value,
  label: LANGUAGE_LABELS[value],
}));

/**
 * /jobs/create — AI-driven vacancy flow with real backend integration.
 * Manual input and/or an uploaded .txt requirement file, plus extra AI
 * instructions, are sent to POST /jobs/analyze; the structured result is
 * then reviewed and edited before the job is created.
 */
export default function JobCreatePage() {
  const navigate = useNavigate();
  const { t, language } = useLanguage();
  const notify = useNotify();
  // Asked before anything is generated: the AI (or our starter set) writes
  // the questions in this language. Starts at the interface language.
  const [formLanguage, setFormLanguage] = useState<FormLanguage>(language);
  const [company, setCompany] = useState("");
  const [position, setPosition] = useState("");
  const [experience, setExperience] = useState("");
  const [skills, setSkills] = useState<string[]>([]);
  const [description, setDescription] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);
  const [fileSize, setFileSize] = useState<number | null>(null);
  const [fileText, setFileText] = useState("");
  const [instructions, setInstructions] = useState("");
  const [companyError, setCompanyError] = useState<string | undefined>();
  const [positionError, setPositionError] = useState<string | undefined>();
  const [step, setStep] = useState<Step>("input");
  const [analysis, setAnalysis] = useState<JobAIAnalysisResult | null>(null);
  const [formFields, setFormFields] = useState<ApplicationFieldDef[]>(() => buildDefaultApplicationFields(language));
  const [token, setToken] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [createdJobId, setCreatedJobId] = useState<number | null>(null);
  // True when HR skipped AI: the review step then shows no AI summary card.
  const [manualEntry, setManualEntry] = useState(false);
  const mountedRef = useRef(true);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // A failed analysis returns to the (re-mounted) input form with the error
  // panel at its very bottom — bring it into view so the way forward is seen.
  useEffect(() => {
    if (step !== "input" || !analysisError) return;
    formRef.current
      ?.querySelector(".job-form-error")
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [step, analysisError]);

  function buildVacancyContent(): string {
    const parts: string[] = [];
    if (company.trim()) parts.push(`Company: ${company.trim()}`);
    if (position.trim()) parts.push(`Position: ${position.trim()}`);
    if (description.trim()) parts.push(`Description: ${description.trim()}`);
    if (skills.length > 0) parts.push(`Required Skills: ${skills.join(", ")}`);
    if (experience) parts.push(`Experience Level: ${experience}`);
    if (fileText.trim()) parts.push(`Requirement file (${fileName}):\n${fileText.trim()}`);
    if (instructions.trim()) parts.push(`Additional Instructions: ${instructions.trim()}`);
    return parts.join("\n\n");
  }

  /** Reads the real text of a .txt requirement file — no backend upload exists, so this is the only format we can honestly parse client-side. */
  async function handleFileSelect(file: File | null) {
    if (!file) {
      setFileName(null);
      setFileSize(null);
      setFileText("");
      return;
    }
    setFileName(file.name);
    setFileSize(file.size);
    setFileText(await file.text());
  }

  /**
   * Validates the basics together so every problem surfaces at once, then
   * moves focus to the first invalid field — on a long form the error would
   * otherwise sit off-screen while the user looks at the submit button.
   */
  function validateBasics(): boolean {
    const nextCompanyError = company.trim().length < 2 ? t("jobs.companyNameError") : undefined;
    const nextPositionError = position.trim().length < 2 ? t("jobs.positionError") : undefined;
    setCompanyError(nextCompanyError);
    setPositionError(nextPositionError);
    setAnalysisError(null);
    if (!nextCompanyError && !nextPositionError) return true;
    // Wait for React to render aria-invalid before looking for the field.
    requestAnimationFrame(() => {
      const field = formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
      field?.scrollIntoView({ behavior: "smooth", block: "center" });
      field?.focus({ preventScroll: true });
    });
    return false;
  }

  function handleAnalyse() {
    if (!validateBasics()) return;
    const content = buildVacancyContent();
    setManualEntry(false);

    setAnalyzing(true);
    setStep("processing");
    analyzeVacancy(content, formLanguage)
      .then((result) => {
        if (!mountedRef.current) return;
        setAnalysis(result);
        // AI drafts the questions; HR reviews them in the builder below.
        setFormFields(reviewFieldsFromAnalysis(result.application_fields, formLanguage));
        setStep("review");
      })
      .catch((err) => {
        if (!mountedRef.current) return;
        // Provider failures (expired key, timeout) come as 502/503 with a
        // safe `detail` that says what to fix, so show it, not "Something
        // went wrong".
        setAnalysisError(getAiErrorMessage(err, t("jobs.analysisFailed")));
        setStep("input");
      })
      .finally(() => {
        if (mountedRef.current) setAnalyzing(false);
      });
  }

  /** Skips AI: the review step is filled straight from what HR typed. */
  function handleContinueWithoutAi() {
    if (!validateBasics()) return;
    setAnalysis({
      company_name: company.trim(),
      position: position.trim(),
      description: [description.trim(), fileText.trim()].filter(Boolean).join("\n\n"),
      required_skills: skills.join(", "),
      required_experience: experience.trim(),
      application_fields: null,
    });
    setFormFields(buildDefaultApplicationFields(formLanguage));
    setManualEntry(true);
    setStep("review");
    // The AI path passes through the short "processing" card and lands at the
    // top; do the same here instead of leaving the user mid-page.
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function handleCreateJob() {
    if (!analysis) return;
    setPublishing(true);
    try {
      const job = await createJob({
        company_name: analysis.company_name.trim(),
        position: analysis.position.trim(),
        description: analysis.description.trim(),
        required_skills: analysis.required_skills.trim(),
        required_experience: analysis.required_experience.trim(),
        // Job + reviewed form are stored atomically; the public token comes
        // back with the job, so the shared link exists immediately.
        application_form:
          formFields.length > 0 ? { fields: formFields, language: formLanguage } : undefined,
      });
      setCreatedJobId(job.id);
      let publicToken = job.application_form?.public_token ?? null;
      if (!publicToken && formFields.length > 0) {
        // Defensive: publish only if the backend did not return a token.
        publicToken = (await publishApplicationForm(job.id)).public_token;
      }
      if (!publicToken) {
        // Nothing shareable yet — finish the form from the job page.
        navigate(`/jobs/${job.id}`);
        return;
      }
      setToken(publicToken);
      setStep("published");
    } catch (err) {
      setAnalysisError(getErrorMessage(err, t("jobs.createJobFailed")));
    } finally {
      setPublishing(false);
    }
  }

  function handleRegenerateToken() {
    if (!createdJobId) return;
    setPublishing(true);
    // Rotating the token immediately invalidates the previously shared link.
    publishApplicationForm(createdJobId, true)
      .then((result) => setToken(result.public_token))
      .catch((err) =>
        notify.error(t("applicationForm.link.regenerateFailed") || "Failed to regenerate the application link", getErrorMessage(err)),
      )
      .finally(() => setPublishing(false));
  }

  function openDetails() {
    if (createdJobId) navigate(`/jobs/${createdJobId}`);
  }

  const stepMarkers: { key: string; label: string; done: boolean; current: boolean }[] = [
    {
      key: "jobInfo",
      label: t("jobs.steps.jobInfo") || "Job Information",
      done: step !== "input",
      current: step === "input" || step === "processing",
    },
    {
      key: "reviewAndForm",
      label: t("jobs.steps.reviewAndForm") || "Review & Application Form",
      done: step === "published",
      current: step === "review",
    },
    {
      key: "publish",
      label: t("jobs.steps.publish") || "Publish",
      done: false,
      current: step === "published",
    },
  ];

  const previewJobInfo = analysis
    ? {
        company_name: analysis.company_name,
        position: analysis.position,
        description: analysis.description,
        required_skills: analysis.required_skills,
        required_experience: analysis.required_experience,
      }
    : undefined;

  const isDirty =
    step !== "published" &&
    Boolean(
      company.trim() ||
        position.trim() ||
        experience.trim() ||
        description.trim() ||
        skills.length > 0 ||
        fileText.trim() ||
        instructions.trim() ||
        step === "review",
    );
  useUnsavedChangesWarning(isDirty);

  return (
    <div className="page">
      <PageMeta title={t("jobs.createPageTitle")} noindex />
      <PageHeader
        title={t("jobs.createPageTitle")}
        description={t("jobs.createPageDescription")}
        backButton={<BackButton fallbackPath="/jobs" isDirty={isDirty} />}
      />

      <ol className="create-steps" aria-label={t("jobs.stepsAriaLabel") || "Job creation progress"}>
        {stepMarkers.map((marker, index) => (
          <li
            key={marker.key}
            className={`create-step${marker.current ? " is-current" : ""}${marker.done ? " is-done" : ""}`}
          >
            <span className="create-step-marker" aria-hidden="true">
              {marker.done ? <Check size={13} /> : index + 1}
            </span>
            <span className="create-step-label">{marker.label}</span>
          </li>
        ))}
      </ol>

      <div className="stack">
        {step === "input" && (
          <Card>
            <form
              ref={formRef}
              noValidate
              className="job-form"
              onSubmit={(e) => {
                e.preventDefault();
                handleAnalyse();
              }}
            >
              <fieldset className="form-section">
                <legend className="form-section-title">{t("jobs.sections.basics")}</legend>
                <p className="form-section-hint">{t("jobs.sections.basicsHint")}</p>
                <div className="two-col">
              <TextInput
                label={t("jobs.companyName")}
                required
                value={company}
                onChange={(v) => {
                  setCompany(v);
                  setCompanyError(undefined);
                }}
                placeholder={t("jobs.companyNamePlaceholder")}
                error={companyError}
                disabled={analyzing}
              />
              <TextInput
                label={t("jobs.position")}
                required
                value={position}
                onChange={(v) => {
                  setPosition(v);
                  setPositionError(undefined);
                }}
                placeholder={t("jobs.positionPlaceholder")}
                error={positionError}
                disabled={analyzing}
              />
                </div>
              <TextArea
                label={t("jobs.description")}
                value={description}
                onChange={(v) => setDescription(v)}
                rows={4}
                placeholder={t("jobs.descriptionPlaceholder")}
                hint={t("jobs.descriptionHint")}
                disabled={analyzing}
              />
              </fieldset>

              <fieldset className="form-section">
                <legend className="form-section-title">{t("jobs.sections.requirements")}</legend>
                <p className="form-section-hint">{t("jobs.sections.requirementsHint")}</p>
              <TextInput
                label={t("jobs.requiredExperience")}
                value={experience}
                onChange={(v) => setExperience(v)}
                placeholder={t("jobs.experiencePlaceholder")}
                hint={t("jobs.optional")}
                disabled={analyzing}
              />
              <SkillsInput
                label={t("jobs.skills")}
                skills={skills}
                onSkillsChange={setSkills}
                disabled={analyzing}
              />
              </fieldset>

              <fieldset className="form-section">
                <legend className="form-section-title">{t("jobs.sections.formLanguage")}</legend>
                <p className="form-section-hint">{t("jobs.sections.formLanguageHint")}</p>
                <SegmentedControl
                  value={formLanguage}
                  onChange={setFormLanguage}
                  options={FORM_LANGUAGE_OPTIONS}
                  disabled={analyzing}
                  ariaLabel={t("jobs.sections.formLanguage")}
                />
              </fieldset>

              <fieldset className="form-section">
                <legend className="form-section-title">{t("jobs.sections.ai")}</legend>
                <p className="form-section-hint">{t("jobs.sections.aiHint")}</p>
              <RequirementFileUpload
                fileName={fileName}
                fileSize={fileSize}
                onFileSelect={handleFileSelect}
                disabled={analyzing}
              />
              <TextArea
                label={t("jobs.aiInstructionsLabel")}
                value={instructions}
                onChange={(v) => setInstructions(v)}
                rows={2}
                placeholder={t("jobs.aiInstructionsPlaceholder")}
                disabled={analyzing}
              />
              </fieldset>
              <div className="job-form-actions">
                <BackButton
                  fallbackPath="/jobs"
                  label={t("jobs.cancel")}
                  variant="secondary"
                  size="md"
                  isDirty={isDirty}
                />
                <Button variant="secondary" onClick={handleContinueWithoutAi} disabled={analyzing}>
                  {t("jobs.continueWithoutAi")}
                </Button>
                <Button onClick={handleAnalyse} loading={analyzing} disabled={analyzing}>
                  {analyzing ? t("jobs.analysing") : t("jobs.analyseButton")}
                </Button>
              </div>
              {analysisError ? (
                <div className="job-form-error" role="alert">
                  <p className="field-error">{analysisError}</p>
                  <p className="form-section-hint">{t("jobs.continueWithoutAiHint")}</p>
                  <div className="job-form-error-actions">
                    <Button variant="secondary" size="sm" onClick={handleContinueWithoutAi}>
                      {t("jobs.continueWithoutAi")}
                    </Button>
                    <Link className="job-form-error-link" to="/settings?tab=ai">
                      {t("jobs.openAiSettings")}
                    </Link>
                  </div>
                </div>
              ) : null}
            </form>
          </Card>
        )}

        {step === "processing" && (
          <Card>
            <AIProcessingCard />
          </Card>
        )}

        {(step === "review" || step === "published") && analysis && (
          <div className="stack">
            {!manualEntry && <JobAIAnalysisCard analysis={analysis} />}
            <Card title={t("jobs.reviewTitle")} subtitle={t(manualEntry ? "jobs.reviewSubtitleManual" : "jobs.reviewSubtitle")}>
              <TextInput
                label={t("jobs.companyName")}
                required
                value={analysis.company_name}
                onChange={(v) => setAnalysis((prev) => (prev ? { ...prev, company_name: v } : null))}
                placeholder={t("jobs.companyNamePlaceholder")}
                disabled={step === "published"}
              />
              <TextInput
                label={t("jobs.position")}
                required
                value={analysis.position}
                onChange={(v) => setAnalysis((prev) => (prev ? { ...prev, position: v } : null))}
                placeholder={t("jobs.positionPlaceholder")}
                disabled={step === "published"}
              />
              <TextInput
                label={t("jobs.requiredExperience")}
                value={analysis.required_experience}
                onChange={(v) => setAnalysis((prev) => (prev ? { ...prev, required_experience: v } : null))}
                placeholder={t("jobs.experiencePlaceholder")}
                hint={t("jobs.optional")}
                disabled={step === "published"}
              />
              <TextArea
                label={t("jobs.description")}
                value={analysis.description}
                onChange={(v) => setAnalysis((prev) => (prev ? { ...prev, description: v } : null))}
                rows={4}
                placeholder={t("jobs.descriptionPlaceholder")}
                hint={t("jobs.optional")}
                disabled={step === "published"}
              />
              <SkillsInput
                label={t("jobs.skills")}
                skills={analysis.required_skills ? analysis.required_skills.split(/,\s*/).filter(Boolean) : []}
                onSkillsChange={(nextSkills) =>
                  setAnalysis((prev) => (prev ? { ...prev, required_skills: nextSkills.join(", ") } : null))
                }
                hint={t("jobs.optionalCommaSeparated")}
                disabled={step === "published"}
              />
            </Card>
            <ApplicationFormBuilder
              fields={formFields}
              onFieldsChange={setFormFields}
              errors={step === "review" ? validateApplicationFields(formFields) : undefined}
              previewJobInfo={previewJobInfo}
              subtitle={manualEntry ? t("applicationForm.builderSubtitleManual") : undefined}
            />
            {step === "published" && token && (
              <>
                <ApplicationLinkCard
                  token={token}
                  jobTitle={analysis.position || position || t("jobs.newVacancy")}
                  onRegenerate={handleRegenerateToken}
                  regenerating={publishing}
                />
                <Card>
                  <div className="job-form-actions">
                    <Button variant="secondary" to="/jobs">
                      {t("jobs.backToJobs")}
                    </Button>
                    <Button onClick={openDetails}>{t("jobs.openJobDetails")}</Button>
                  </div>
                </Card>
              </>
            )}
            {step === "review" && (
              <Card>
                <div className="job-form-actions">
                  <Button variant="secondary" onClick={() => setStep("input")} disabled={publishing}>
                    {t("jobs.back")}
                  </Button>
                  <Button onClick={handleCreateJob} loading={publishing} disabled={publishing}>
                    {publishing ? t("jobs.creating") : t("jobs.createJobShare")}
                  </Button>
                </div>
                {analysisError && (
                  <p className="field-error" role="alert">
                    {analysisError}
                  </p>
                )}
              </Card>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
