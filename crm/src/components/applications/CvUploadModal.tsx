import { useEffect, useId, useRef, useState, type DragEvent, type ReactNode } from "react";
import { ArrowLeft, FileUp } from "lucide-react";
import Modal from "../ui/Modal";
import Button from "../ui/Button";
import Select from "../forms/Select";
import { useLanguage } from "../../contexts/LanguageContext";
import { createApplicationFromCv, parseCv } from "../../services/applicationsService";
import { ApiError, getErrorMessage } from "../../utils/apiError";
import { CV_ACCEPT } from "../../utils/cvUpload";
import type { CandidateDetail } from "../../types/candidate";
import type { JobInput } from "../../types/job";
import CvBatchList from "./CvBatchList";
import AICostHint from "../ai/AICostHint";
import { refreshAIUsage } from "../../hooks/useAIUsage";
import { useAIActionCost } from "../../hooks/useAIActionCost";
import CvDraftForm from "./CvDraftForm";
import {
  MAX_CV_BATCH,
  MAX_RATE_LIMIT_WAITS,
  addFiles,
  countBy,
  nextReady,
  parseYears,
  rateLimitWait,
  readable,
  sameEmailFiles,
  valuesFrom,
  type CvItem,
  type CvValues,
} from "./cvBatch";

/** Mount it only while the dialog is open: each mount starts a fresh upload. */
type Props = {
  onClose: () => void;
  jobs: JobInput[];
  /** Vacancy picked in the page filter, preselected here. */
  defaultJobId?: number;
  /** A single CV was uploaded and saved: the page opens the application. */
  onSaved: (application: CandidateDetail) => void;
  /** Several CVs were uploaded; HR closed the dialog after saving `count` of them. */
  onBatchSaved: (count: number) => void;
};

/** Errors that every following file would get too: the batch stops on them. */
const BATCH_STOPPING = new Set([0, 401, 403, 404]);

/**
 * HR uploads candidates' CVs: pick the vacancy and one or more files (up to
 * {@link MAX_CV_BATCH}), AI fills a draft for each, HR checks each draft and
 * saves it. Nothing is created before Save, and on Save the candidate gets
 * the "review started" email unless HR unticks it.
 *
 * Files go to the server one at a time through the same endpoint as a single
 * upload, so the size, type, ownership, rate-limit and quota checks all stay
 * on the server. A 429 pauses the batch for the server's `Retry-After` and
 * resumes; a failing file is marked and the rest carry on.
 */
export default function CvUploadModal({ onClose, jobs, defaultJobId, onSaved, onBatchSaved }: Props) {
  const { t } = useLanguage();
  const c = (key: string, params?: Record<string, string | number>) =>
    t(`applications.cvUpload.${key}`, params);
  const fileInputId = useId();
  const fileInput = useRef<HTMLInputElement>(null);

  const [jobId, setJobId] = useState(() =>
    defaultJobId ? String(defaultJobId) : jobs.length === 1 ? String(jobs[0].id) : "",
  );
  const [items, setItemsState] = useState<CvItem[]>([]);
  // The read loop runs across awaits, so it reads the list from this ref.
  const itemsRef = useRef<CvItem[]>([]);
  const idSeq = useRef(0);
  const [reviewId, setReviewId] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmClose, setConfirmClose] = useState(false);

  const stopRef = useRef(false);
  const wakeRef = useRef<(() => void) | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      // Closing the dialog stops the batch, including a rate-limit pause.
      mountedRef.current = false;
      stopRef.current = true;
      wakeRef.current?.();
    };
  }, []);

  function setItems(update: (prev: CvItem[]) => CvItem[]) {
    itemsRef.current = update(itemsRef.current);
    setItemsState(itemsRef.current);
  }

  function patch(id: number, changes: Partial<CvItem>) {
    setItems((prev) => prev.map((item) => (item.id === id ? { ...item, ...changes } : item)));
  }

  const batchItems = readable(items);
  const single = batchItems.length <= 1;
  const queuedCount = countBy(items, "queued");
  const readyCount = countBy(items, "ready");
  const savedCount = countBy(items, "saved");
  const doneCount = countBy(items, "ready", "saved", "failed", "expired");
  const busy = running || saving;
  // What reading the queued files uses of this month's CV checks. Never
  // blocks: past the limit the drafts are simply filled in by hand.
  const uploadCost = useAIActionCost("cvUpload", Math.max(queuedCount, 1));
  // Drafts belong to the vacancy they were read for.
  const jobLocked = items.some((item) => ["reading", "waiting", "ready", "saved"].includes(item.status));
  const reviewing = items.find((item) => item.id === reviewId && item.status === "ready" && item.draft) ?? null;

  function pickFiles(files: FileList | null | undefined) {
    // Copy first: a browser's FileList is live and empties when the input is
    // cleared. Clearing lets HR pick the same file again after removing it.
    const picked = files ? Array.from(files) : [];
    if (fileInput.current) fileInput.current.value = "";
    if (picked.length === 0 || busy) return;
    setError(null);
    const { items: next, overflow } = addFiles(itemsRef.current, picked, () => ++idSeq.current);
    setItems(() => next);
    setNotice(overflow > 0 ? c("batch.overflow", { max: MAX_CV_BATCH, count: overflow }) : null);
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    pickFiles(event.dataTransfer.files);
  }

  function remove(id: number) {
    setItems((prev) => prev.filter((item) => item.id !== id));
    setNotice(null);
    setError(null);
  }

  /** Wait `ms`, or less if the batch is stopped or the dialog closes. */
  function sleep(ms: number) {
    return new Promise<void>((resolve) => {
      let timer = 0;
      const wake = () => {
        window.clearTimeout(timer);
        wakeRef.current = null;
        resolve();
      };
      timer = window.setTimeout(wake, ms);
      wakeRef.current = wake;
    });
  }

  /** Read one file into a draft. Returns false when the whole batch must stop. */
  async function readOne(job: number, id: number): Promise<boolean> {
    for (let waits = 0; ; waits += 1) {
      const item = itemsRef.current.find((entry) => entry.id === id);
      if (!item) return true;
      patch(id, { status: "reading", error: undefined, waitSeconds: undefined });
      try {
        const draft = await parseCv(job, item.file);
        if (!mountedRef.current) return false;
        patch(id, { status: "ready", draft, values: valuesFrom(draft), fieldErrors: {}, notify: true });
        return true;
      } catch (err) {
        if (!mountedRef.current) return false;
        const status = err instanceof ApiError ? err.status : 0;
        const message = getErrorMessage(err, t("errors.unknownTitle"));
        if (status === 429 && waits < MAX_RATE_LIMIT_WAITS) {
          const seconds = rateLimitWait(err instanceof ApiError ? err.retryAfterSeconds : undefined);
          patch(id, { status: "waiting", waitSeconds: seconds });
          await sleep(seconds * 1000);
          if (!mountedRef.current) return false;
          if (stopRef.current) {
            patch(id, { status: "queued", waitSeconds: undefined });
            return false;
          }
          continue;
        }
        if (status === 429 || BATCH_STOPPING.has(status)) {
          // Offline, signed out, vacancy gone or still rate limited: the
          // next files would fail the same way, so keep them queued.
          patch(id, { status: "queued", waitSeconds: undefined });
          setError(message);
          return false;
        }
        patch(id, { status: "failed", error: message });
        return true;
      }
    }
  }

  async function readAll() {
    if (running) return;
    if (!jobId) return setError(c("errors.chooseJob"));
    if (!itemsRef.current.some((item) => item.status === "queued")) return setError(c("errors.chooseFile"));
    const job = Number(jobId);
    stopRef.current = false;
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      for (;;) {
        if (stopRef.current) break;
        const next = itemsRef.current.find((item) => item.status === "queued");
        if (!next || !(await readOne(job, next.id))) break;
      }
    } finally {
      // Each AI read used half a CV check.
      void refreshAIUsage();
      if (mountedRef.current) {
        setRunning(false);
        setStopping(false);
        // One CV goes straight to its review, as a single upload always did.
        const all = readable(itemsRef.current);
        if (all.length === 1 && all[0].status === "ready") setReviewId(all[0].id);
      }
    }
  }

  function stop() {
    stopRef.current = true;
    setStopping(true);
    wakeRef.current?.();
  }

  function retry(id: number) {
    patch(id, { status: "queued", error: undefined, draft: undefined });
    void readAll();
  }

  function openReview(id: number) {
    setError(null);
    setReviewId(id);
  }

  async function save(item: CvItem) {
    if (!item.draft || saving) return;
    const errors: Partial<Record<keyof CvValues, string>> = {};
    if (!item.values.name.trim()) errors.name = c("errors.nameRequired");
    const years = parseYears(item.values.years);
    if (years === undefined) errors.years = c("errors.years");
    patch(item.id, { fieldErrors: errors });
    if (Object.keys(errors).length > 0) return;

    setSaving(true);
    setError(null);
    try {
      const email = item.values.email.trim();
      const saved = await createApplicationFromCv({
        job_id: item.draft.job_id,
        draft_token: item.draft.draft_token,
        name: item.values.name.trim(),
        email,
        phone: item.values.phone.trim(),
        years_of_experience: years ?? null,
        notify_candidate: item.notify && email !== "",
      });
      if (!mountedRef.current) return;
      if (single) {
        onSaved(saved);
        return;
      }
      patch(item.id, { status: "saved", savedId: saved.id });
      setReviewId(nextReady(itemsRef.current, item.id)?.id ?? null);
    } catch (err) {
      if (!mountedRef.current) return;
      if (err instanceof ApiError && err.status === 410) {
        // The draft ran out (or was saved in another tab): the file is still
        // here, so HR can read it again from the list.
        patch(item.id, { status: "expired", error: getErrorMessage(err), draft: undefined });
        setReviewId(null);
      }
      setError(getErrorMessage(err, t("errors.unknownTitle")));
    } finally {
      if (mountedRef.current) setSaving(false);
    }
  }

  function finish() {
    if (savedCount > 0) onBatchSaved(savedCount);
    else onClose();
  }

  function requestClose() {
    if (busy) return;
    if (readyCount > 0) setConfirmClose(true);
    else finish();
  }

  const errorAlert = error && (
    <div className="alert alert--error" role="alert">
      {error}
    </div>
  );

  // --- Close with unsaved drafts -------------------------------------------
  if (confirmClose) {
    return (
      <Modal
        open
        onClose={() => setConfirmClose(false)}
        title={c("batch.closeTitle")}
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmClose(false)}>
              {c("batch.keepReviewing")}
            </Button>
            <Button variant="danger" onClick={finish}>
              {c("batch.closeAnyway")}
            </Button>
          </>
        }
      >
        <p className="alert alert--warning">{c("batch.closeConfirm", { count: readyCount })}</p>
      </Modal>
    );
  }

  // --- Review one draft ----------------------------------------------------
  if (reviewing?.draft) {
    const hasNext = nextReady(items, reviewing.id) !== null;
    const position = batchItems.findIndex((item) => item.id === reviewing.id) + 1;
    return (
      <Modal
        open
        onClose={requestClose}
        title={c("reviewTitle")}
        description={c("reviewDescription")}
        size="lg"
        busy={busy}
        footer={
          single ? (
            <>
              <Button variant="secondary" onClick={() => remove(reviewing.id)} disabled={busy}>
                {c("otherFile")}
              </Button>
              <Button onClick={() => void save(reviewing)} loading={saving}>
                {c("save")}
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="secondary"
                icon={<ArrowLeft size={16} aria-hidden="true" />}
                onClick={() => setReviewId(null)}
                disabled={busy}
              >
                {c("batch.backToList")}
              </Button>
              <Button onClick={() => void save(reviewing)} loading={saving}>
                {hasNext ? c("batch.saveNext") : c("save")}
              </Button>
            </>
          )
        }
      >
        {!single && (
          <p className="cv-batch-position">
            {c("batch.position", { index: position, total: batchItems.length, file: reviewing.file.name })}
          </p>
        )}
        {errorAlert}
        <CvDraftForm
          draft={reviewing.draft}
          values={reviewing.values}
          fieldErrors={reviewing.fieldErrors}
          notify={reviewing.notify}
          busy={busy}
          sameEmailFiles={sameEmailFiles(items, reviewing)}
          onChange={(values) => patch(reviewing.id, { values })}
          onNotifyChange={(notify) => patch(reviewing.id, { notify })}
          onSubmit={() => void save(reviewing)}
        />
      </Modal>
    );
  }

  // --- Pick files, read them, see where each one is --------------------------
  const anyRead = doneCount > 0;
  let primary: ReactNode;
  if (running) {
    primary = (
      <Button variant="secondary" onClick={stop} loading={stopping}>
        {c("batch.stop")}
      </Button>
    );
  } else if (queuedCount > 0 || !anyRead) {
    primary = (
      <Button icon={<FileUp size={16} />} onClick={() => void readAll()} disabled={saving || !jobId || queuedCount === 0}>
        {queuedCount > 1 ? c("batch.readMany", { count: queuedCount }) : c("read")}
      </Button>
    );
  } else if (readyCount > 0) {
    primary = (
      <Button onClick={() => openReview(nextReady(items, null)?.id ?? 0)}>
        {c("batch.startReview", { count: readyCount })}
      </Button>
    );
  } else {
    primary = <Button onClick={finish}>{c("batch.done")}</Button>;
  }

  const footer = (
    <>
      {!running && (
        <Button variant="secondary" onClick={requestClose} disabled={saving}>
          {anyRead ? c("batch.close") : t("common.cancel")}
        </Button>
      )}
      {primary}
    </>
  );

  const progress = batchItems.length > 0 ? Math.round((doneCount / batchItems.length) * 100) : 0;
  const pickDisabled = busy || items.length >= MAX_CV_BATCH;

  return (
    <Modal
      open
      onClose={requestClose}
      title={c("title")}
      description={c("description")}
      footer={footer}
      size="lg"
      busy={busy}
    >
      {errorAlert}
      {notice && <p className="alert alert--warning">{notice}</p>}

      <div className="cv-upload">
        <Select
          label={c("job")}
          value={jobId}
          onChange={setJobId}
          required
          disabled={jobLocked || busy}
          hint={jobLocked ? c("batch.jobLocked") : undefined}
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
            {c("batch.files")}
            <span aria-hidden="true"> *</span>
          </span>
          <input
            ref={fileInput}
            id={fileInputId}
            type="file"
            multiple
            className="visually-hidden cv-file-input"
            accept={CV_ACCEPT}
            disabled={pickDisabled}
            onChange={(event) => pickFiles(event.target.files)}
          />
          <label
            htmlFor={fileInputId}
            className={`cv-dropzone${items.length > 0 ? " cv-dropzone--compact" : ""}${dragging ? " cv-dropzone--active" : ""}${pickDisabled ? " cv-dropzone--disabled" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              if (!pickDisabled) setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <FileUp size={22} aria-hidden="true" />
            <span>{items.length > 0 ? c("batch.addMore") : c("dropHere")}</span>
          </label>
          <p className="field-hint">{c("batch.fileHint", { max: MAX_CV_BATCH })}</p>
        </div>

        {(running || anyRead) && (
          <div className="cv-batch-progress">
            <p role="status" aria-live="polite">
              {running
                ? c("batch.reading", { done: doneCount, total: batchItems.length })
                : c("batch.summary", {
                    ready: readyCount,
                    saved: savedCount,
                    failed: countBy(items, "failed", "expired"),
                  })}
            </p>
            {running && (
              <div
                className="progress-bar"
                role="progressbar"
                aria-label={c("batch.readingLabel")}
                aria-valuenow={progress}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div className="progress-bar-fill" style={{ width: `${progress}%` }} />
              </div>
            )}
          </div>
        )}

        {items.length > 0 && (
          <CvBatchList items={items} locked={busy} onReview={openReview} onRetry={retry} onRemove={remove} />
        )}

        <p className="field-hint">
          {/* The total is for the files still to read; it would tick down while reading. */}
          {!running && queuedCount > 1
            ? c("batch.costHint", { count: queuedCount, units: queuedCount / 2 })
            : c("costHint")}
        </p>
        {!running && <AICostHint cost={uploadCost} />}
      </div>
    </Modal>
  );
}
