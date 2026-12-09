import { useRef, useState } from "react";
import { FileText, Image as ImageIcon, UploadCloud } from "lucide-react";
import Button from "../ui/Button";
import { useLanguage } from "../../contexts/LanguageContext";
import { REQUIREMENT_FILE_ACCEPT, requirementFileProblem } from "../../utils/requirementFile";

type RequirementFileUploadProps = {
  fileName: string | null;
  fileSize?: number | null;
  onFileSelect: (file: File | null) => void;
  disabled?: boolean;
  /** The server is reading the file; `ocr` when it is an image (slower). */
  reading?: "text" | "ocr" | null;
  /** The server's answer when the file could not be read (already translated). */
  error?: string | null;
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const IMAGE_NAME = /\.(png|jpe?g|webp)$/i;

/**
 * Drag & drop requirement-document upload: PDF, Word (.docx), text, or a
 * photo/screenshot of the vacancy. The page sends it to the server, which
 * reads the text (OCR for images and scans); obvious mistakes (old .doc,
 * over 10 MB, another file type) are caught here before uploading.
 */
export default function RequirementFileUpload({
  fileName,
  fileSize,
  onFileSelect,
  disabled,
  reading = null,
  error = null,
}: RequirementFileUploadProps) {
  const { t } = useLanguage();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const busy = Boolean(disabled || reading);

  function handleFile(file: File | undefined) {
    if (!file) return;
    const problem = requirementFileProblem(file);
    if (problem) {
      setLocalError(t(`jobs.requirementFile.errors.${problem}`));
      return;
    }
    setLocalError(null);
    onFileSelect(file);
  }

  const shownError = localError ?? error;
  const isImage = fileName ? IMAGE_NAME.test(fileName) : false;

  return (
    <div>
      {!fileName && (
        <div
          className={`dropzone${dragging ? " is-dragging" : ""}`}
          role="button"
          tabIndex={0}
          aria-label={t("jobs.uploadAriaLabel")}
          aria-disabled={busy || undefined}
          onClick={() => !busy && inputRef.current?.click()}
          onKeyDown={(e) => {
            if ((e.key === "Enter" || e.key === " ") && !busy) {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            if (!busy) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (busy) return;
            handleFile(e.dataTransfer.files?.[0]);
          }}
        >
          <div className="dropzone-icon" aria-hidden="true">
            <UploadCloud size={22} />
          </div>
          <p className="dropzone-title">
            {dragging ? t("jobs.uploadRequirementFileDrop") : t("jobs.uploadRequirementFile")}
          </p>
          <p className="dropzone-sub">{t("jobs.uploadRequirementFileSub")}</p>
        </div>
      )}
      <input
        ref={inputRef}
        type="file"
        accept={REQUIREMENT_FILE_ACCEPT}
        className="sr-only"
        tabIndex={-1}
        disabled={busy}
        data-testid="requirement-file-input"
        onChange={(e) => {
          handleFile(e.target.files?.[0]);
          // The same file can be picked again after it was removed.
          e.target.value = "";
        }}
      />

      {shownError && (
        <p className="field-error" role="alert">
          {shownError}
        </p>
      )}

      {fileName && (
        <div className="file-preview" aria-busy={reading ? true : undefined}>
          <span className="file-preview-icon" aria-hidden="true">
            {reading ? (
              <span className="spinner">
                <span className="spinner-dot" />
                <span className="spinner-dot" />
                <span className="spinner-dot" />
              </span>
            ) : isImage ? (
              <ImageIcon size={20} />
            ) : (
              <FileText size={20} />
            )}
          </span>
          <div className="file-preview-meta">
            <p className="file-preview-name">{fileName}</p>
            <p className="file-preview-sub" role={reading ? "status" : undefined}>
              {reading === "ocr"
                ? t("jobs.requirementFile.readingOcr")
                : reading === "text"
                  ? t("jobs.requirementFile.reading")
                  : t("jobs.attachedFile")}
              {typeof fileSize === "number" ? ` · ${formatFileSize(fileSize)}` : ""}
            </p>
          </div>
          <Button
            variant="secondary"
            onClick={() => onFileSelect(null)}
            ariaLabel={t("jobs.removeFileAriaLabel")}
            disabled={disabled}
          >
            {t("jobs.removeFile")}
          </Button>
        </div>
      )}
    </div>
  );
}
