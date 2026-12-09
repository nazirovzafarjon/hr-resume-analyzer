import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Check } from "lucide-react";
import {
  analyzeVacancy,
  createJob,
  createJobDraft,
  fetchJobDraft,
  publishApplicationForm,
  readRequirementFile,
  updateJobDraft,
} from "../../services/jobsService";
import { buildDefaultApplicationFields, reviewFieldsFromAnalysis, validateApplicationFields } from "../../utils/applicationFields";
import { LANGUAGE_LABELS, useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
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
import SaveDraftDialog from "../../components/jobs/SaveDraftDialog";
import Spinner from "../../components/ui/Spinner";
import { useLeaveGuard } from "../../hooks/useLeaveGuard";
import { refreshAIUsage } from "../../hooks/useAIUsage";
import { useAIActionCost } from "../../hooks/useAIActionCost";
import AICostHint from "../../components/ai/AICostHint";
import { FORM_LANGUAGES, type ApplicationFieldDef, type FormLanguage } from "../../types/applicationForm";
import type { JobAIAnalysisResult, JobDraft, JobDraftData } from "../../types/job";
import { ApiError, getAiErrorMessage, getErrorMessage } from "../../utils/apiError";
import { isImageFile, isRequirementFileErrorCode } from "../../utils/requirementFile";

type Step = "input" | "processing" | "review" | "published";

/** Each language under its own name, as in the interface language selector. */
const FORM_LANGUAGE_OPTIONS = FORM_LANGUAGES.map((value) => ({
  value,
  label: LANGUAGE_LABELS[value],
}));

/** `?draft=<id>`: a positive integer, anything else means "no draft". */
function parseDraftId(value: string | null): number | null {
  const id = Number(value);
  return value && Number.isSafeInteger(id) && id > 0 ? id : null;
}

/**
 * Compares two saved states regardless of key order (the server returns its
 * own order), so a resumed draft nobody touched does not count as changed.
 */
function draftSnapshot(data: JobDraftData): string {
  return JSON.stringify(data, (_key, value: unknown) =>
    value && typeof value === "object" && !Array.isArray(value)
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : value,
  );
}

/**
 * /jobs/create — AI-driven vacancy flow with real backend integration.
 * Manual input and/or an uploaded .txt requirement file, plus extra AI
 * instructions, are sent to POST /jobs/analyze; the structured result is
 * then reviewed and edited before the job is created.
 *
 * Leaving half way (sidebar, Back, the AI-settings link…) asks whether to
 * keep the unfinished job as a draft; `?draft=<id>` resumes a saved one.
 */
export default function JobCreatePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const draftParam = parseDraftId(searchParams.get("draft"));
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
  // The server is reading the attached file (`ocr`: an image or a scan, slower).
  const [fileReading, setFileReading] = useState<"text" | "ocr" | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [fileNote, setFileNote] = useState<{ ocr: boolean; truncated: boolean; pages: number; pagesRead: number } | null>(
    null,
  );
  // Only the latest pick may fill the text: an older, slower read is dropped.
  const fileRequestRef = useRef(0);
  const [instructions, setInstructions] = useState("");
  const [companyError, setCompanyError] = useState<string | undefined>();
  const [positionError, setPositionError] = useState<string | undefined>();
  const [step, setStep] = useState<Step>("input");
  const [analysis, setAnalysis] = useState<JobAIAnalysisResult | null>(null);
  const [formFields, setFormFields] = useState<ApplicationFieldDef[]>(() => buildDefaultApplicationFields(language));
  const [token, setToken] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  // This month's AI job creations: the button is off when none are left.
  const aiCost = useAIActionCost("job");
  const [publishing, setPublishing] = useState(false);
  const [createdJobId, setCreatedJobId] = useState<number | null>(null);
  // True when HR skipped AI: the review step then shows no AI summary card.
  const [manualEntry, setManualEntry] = useState(false);
  // The saved draft this flow continues (null until first saved/resumed),
  // and the state it was saved with: unchanged work needs no new save.
  const [draftId, setDraftId] = useState<number | null>(null);
  const [savedSnapshot, setSavedSnapshot] = useState<string | null>(null);
  const [loadingDraft, setLoadingDraft] = useState(draftParam !== null);
  const [savingDraft, setSavingDraft] = useState(false);
  const mountedRef = useRef(true);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  /** Puts a saved draft back into the flow, on the step it was saved on. */
  function applyDraft(draft: JobDraft) {
    const data = draft.data;
    setDraftId(draft.id);
    setFormLanguage(data.form_language ?? language);
    setCompany(data.company_name);
    setPosition(data.position);
    setDescription(data.description);
    setExperience(data.required_experience);
    setSkills(data.required_skills);
    setInstructions(data.ai_instructions);
    setFileName(data.requirement_file_name);
    setFileSize(data.requirement_file_size);
    setFileText(data.requirement_file_text);
    if (data.step === "review" && data.review) {
      const { manual_entry, ...review } = data.review;
      setAnalysis({ ...review, application_fields: null });
      setManualEntry(manual_entry);
      setFormFields(data.form_fields);
      setStep("review");
    }
    setSavedSnapshot(draftSnapshot(data));
  }

  // Resume a saved draft (/jobs/create?draft=<id>) exactly where it was left.
  useEffect(() => {
    if (draftParam === null) return;
    let cancelled = false;
    fetchJobDraft(draftParam)
      .then((draft) => {
        if (!cancelled) applyDraft(draft);
      })
      .catch((err) => {
        if (cancelled) return;
        notify.error(t("jobs.drafts.loadFailed"), getErrorMessage(err));
        // Start a fresh job instead of a broken page.
        setLoadingDraft(false);
        setSearchParams({}, { replace: true });
      })
      .finally(() => {
        if (!cancelled) setLoadingDraft(false);
      });
    return () => {
      cancelled = true;
    };
  }, [draftParam]); // eslint-disable-line react-hooks/exhaustive-deps

  // A failed analysis returns to the (re-mounted) input form with the error
  // panel at its very bottom — bring it into view so the way forward is seen.
  useEffect(() => {
    if (step !== "input" || !analysisError) return;
    formRef.current
      ?.querySelector(".job-form-error")
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [step, analysisError]);

  /** The flow's current state, in the shape the drafts API stores. */
  function buildDraftData(): JobDraftData {
    const onReview = step === "review" && analysis !== null;
    return {
      step: onReview ? "review" : "input",
      form_language: formLanguage,
      company_name: company,
      position,
      description,
      required_experience: experience,
      required_skills: skills,
      ai_instructions: instructions,
      requirement_file_name: fileName,
      requirement_file_size: fileSize,
      requirement_file_text: fileText,
      review: onReview
        ? {
            company_name: analysis.company_name,
            position: analysis.position,
            description: analysis.description,
            required_skills: analysis.required_skills,
            required_experience: analysis.required_experience,
            manual_entry: manualEntry,
          }
        : null,
      form_fields: onReview ? formFields : [],
    };
  }

  /**
   * Saves the flow as a draft (a new one, or the one it continues). Returns
   * false when saving failed; the error is already shown.
   */
  async function saveDraft(): Promise<boolean> {
    const data = buildDraftData();
    setSavingDraft(true);
    try {
      let saved: JobDraft;
      try {
        saved = draftId !== null ? await updateJobDraft(draftId, data) : await createJobDraft(data);
      } catch (err) {
        // Deleted meanwhile (e.g. from another tab): keep the work as a new draft.
        if (!(draftId !== null && err instanceof ApiError && err.status === 404)) throw err;
        saved = await createJobDraft(data);
      }
      if (mountedRef.current) {
        setDraftId(saved.id);
        setSavedSnapshot(draftSnapshot(data));
      }
      notify.success(t("jobs.drafts.saved"), t("jobs.drafts.savedHint"));
      return true;
    } catch (err) {
      notify.error(t("jobs.drafts.saveFailed"), getErrorMessage(err));
      return false;
    } finally {
      if (mountedRef.current) setSavingDraft(false);
    }
  }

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

  function requirementFileErrorMessage(err: unknown): string {
    if (err instanceof ApiError) {
      if (isRequirementFileErrorCode(err.code)) return t(`jobs.requirementFile.errors.${err.code}`);
      if (err.status === 429) return t("jobs.requirementFile.errors.rate_limited");
    }
    return getErrorMessage(err, t("jobs.requirementFile.errors.unreadable"));
  }

  /**
   * The server reads the file's text (OCR for images and scans) and nothing is
   * stored; HR then checks the text before it goes into the AI analysis.
   */
  async function handleFileSelect(file: File | null) {
    const request = ++fileRequestRef.current;
    setFileError(null);
    setFileNote(null);
    if (!file) {
      setFileReading(null);
      setFileName(null);
      setFileSize(null);
      setFileText("");
      return;
    }
    setFileName(file.name);
    setFileSize(file.size);
    setFileText("");
    setFileReading(isImageFile(file) ? "ocr" : "text");
    try {
      const result = await readRequirementFile(file);
      if (!mountedRef.current || request !== fileRequestRef.current) return;
      setFileText(result.text);
      setFileNote({ ocr: result.ocr, truncated: result.truncated, pages: result.pages, pagesRead: result.pages_read });
    } catch (err) {
      if (!mountedRef.current || request !== fileRequestRef.current) return;
      setFileError(requirementFileErrorMessage(err));
      setFileName(null);
      setFileSize(null);
    } finally {
      if (mountedRef.current && request === fileRequestRef.current) setFileReading(null);
    }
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
    // Enter in a field submits the form too, so the button being off is not enough.
    if (aiCost.blocked) return;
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
        // A finished analysis used one of this month's AI job creations.
        void refreshAIUsage();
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
        // The backend deletes the draft this job was finished from.
        draft_id: draftId,
      });
      setDraftId(null);
      setCreatedJobId(job.id);
      let publicToken = job.application_form?.public_token ?? null;
      if (!publicToken && formFields.length > 0) {
        // Defensive: publish only if the backend did not return a token.
        publicToken = (await publishApplicationForm(job.id)).public_token;
      }
      if (!publicToken) {
        // Nothing shareable yet — finish the form from the job page.
        allowNextNavigation();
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

  const hasWork =
    step !== "published" &&
    !loadingDraft &&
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
  // Cheap enough per render (a few KB of text), and exact: any edit after the
  // last save counts, an unchanged resumed draft does not.
  const currentSnapshot = useMemo(
    () => (hasWork && savedSnapshot !== null ? draftSnapshot(buildDraftData()) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [hasWork, savedSnapshot, step, analysis, formFields, manualEntry, formLanguage, company, position,
      description, experience, skills, instructions, fileName, fileSize, fileText],
  );
  const isDirty = hasWork && (savedSnapshot === null || currentSnapshot !== savedSnapshot);
  const { blocker, allowNextNavigation } = useLeaveGuard(isDirty);

  async function handleSaveDraftAndLeave() {
    if (!(await saveDraft())) return;
    if (blocker.state === "blocked") {
      blocker.proceed();
    } else {
      allowNextNavigation();
      navigate("/jobs");
    }
  }

  const saveDraftButton = (
    <Button
      variant="secondary"
      onClick={handleSaveDraftAndLeave}
      loading={savingDraft}
      disabled={savingDraft || analyzing || publishing || !hasWork}
    >
      {savingDraft ? t("jobs.drafts.savingDraft") : t("jobs.drafts.saveAsDraft")}
    </Button>
  );

  if (loadingDraft) {
    return (
      <div className="page">
        <PageMeta title={t("jobs.createPageTitle")} noindex />
        <PageHeader
          title={t("jobs.createPageTitle")}
          description={t("jobs.createPageDescription")}
          backButton={<BackButton fallbackPath="/jobs" />}
        />
        <Card>
          <div className="job-draft-loading" role="status">
            <Spinner />
            <span>{t("jobs.drafts.loading")}</span>
          </div>
        </Card>
      </div>
    );
  }

  return (
    <div className="page">
      <PageMeta title={t("jobs.createPageTitle")} noindex />
      <PageHeader
        title={t("jobs.createPageTitle")}
        description={t("jobs.createPageDescription")}
        backButton={<BackButton fallbackPath="/jobs" />}
      />

      <SaveDraftDialog
        open={blocker.state === "blocked"}
        saving={savingDraft}
        existingDraft={draftId !== null}
        onSaveDraft={handleSaveDraftAndLeave}
        onDiscard={() => blocker.proceed?.()}
        onStay={() => blocker.reset?.()}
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
                reading={fileReading}
                error={fileError}
              />
              {fileName && !fileReading ? (
                <TextArea
                  label={t("jobs.requirementFile.textLabel")}
                  value={fileText}
                  onChange={(v) => setFileText(v)}
                  rows={8}
                  hint={[
                    fileNote?.ocr ? t("jobs.requirementFile.ocrHint") : t("jobs.requirementFile.textHint"),
                    fileNote && fileNote.pagesRead < fileNote.pages
                      ? t("jobs.requirementFile.pagesNote", {
                          read: String(fileNote.pagesRead),
                          pages: String(fileNote.pages),
                        })
                      : "",
                    fileNote?.truncated ? t("jobs.requirementFile.truncated") : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  disabled={analyzing}
                />
              ) : null}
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
                />
                {saveDraftButton}
                <Button
                  variant="secondary"
                  onClick={handleContinueWithoutAi}
                  disabled={analyzing || Boolean(fileReading)}
                >
                  {t("jobs.continueWithoutAi")}
                </Button>
                <Button
                  onClick={handleAnalyse}
                  loading={analyzing}
                  disabled={analyzing || Boolean(fileReading) || aiCost.blocked}
                >
                  {analyzing ? t("jobs.analysing") : t("jobs.analyseButton")}
                </Button>
              </div>
              <AICostHint cost={aiCost} className="job-form-ai-cost" />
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
                  {saveDraftButton}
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
