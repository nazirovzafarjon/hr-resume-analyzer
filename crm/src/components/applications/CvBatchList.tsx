import { Link } from "react-router-dom";
import { ExternalLink, FileText, RotateCcw, X } from "lucide-react";
import Badge, { type BadgeTone } from "../ui/Badge";
import Button from "../ui/Button";
import { useLanguage } from "../../contexts/LanguageContext";
import { sameEmailFiles, type CvItem, type CvItemStatus } from "./cvBatch";

const STATUS_TONE: Record<CvItemStatus, BadgeTone> = {
  invalid: "danger",
  queued: "neutral",
  reading: "info",
  waiting: "warning",
  ready: "primary",
  saved: "success",
  failed: "danger",
  expired: "warning",
};

/** HR may drop these rows from the batch (a saved one is already an application). */
const REMOVABLE = new Set<CvItemStatus>(["invalid", "queued", "ready", "failed", "expired"]);

function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type Props = {
  items: CvItem[];
  /** True while files are being read or a draft is saved: rows are read-only. */
  locked: boolean;
  onReview: (id: number) => void;
  onRetry: (id: number) => void;
  onRemove: (id: number) => void;
};

/** One row per picked CV: what happened to it and what HR can do next. */
export default function CvBatchList({ items, locked, onReview, onRetry, onRemove }: Props) {
  const { t } = useLanguage();
  const c = (key: string, params?: Record<string, string | number>) =>
    t(`applications.cvUpload.batch.${key}`, params);

  function detail(item: CvItem): string {
    switch (item.status) {
      case "invalid":
        return t(`applications.cvUpload.errors.${item.problem ?? "fileType"}`);
      case "waiting":
        return c("waitingDetail", { seconds: item.waitSeconds ?? 0 });
      case "failed":
      case "expired":
        return item.error ?? "";
      case "ready":
      case "saved":
        return [item.values.name.trim() || c("noName"), item.values.email.trim()].filter(Boolean).join(" · ");
      default:
        return fileSize(item.file.size);
    }
  }

  return (
    <ul className="cv-batch-list" aria-label={c("listLabel")}>
      {items.map((item) => {
        const duplicate =
          (item.status === "ready" || item.status === "saved") &&
          (sameEmailFiles(items, item).length > 0 || Boolean(item.draft?.duplicates.some((d) => d.same_job)));
        return (
          <li key={item.id} className={`cv-batch-row cv-batch-row--${item.status}`}>
            <FileText size={18} aria-hidden="true" className="cv-batch-icon" />
            <div className="cv-batch-text">
              <span className="cv-batch-name" title={item.file.name}>
                {item.file.name}
              </span>
              <span className="cv-batch-detail">{detail(item)}</span>
            </div>
            <div className="cv-batch-badges">
              <Badge tone={STATUS_TONE[item.status]} dot pulse={item.status === "reading"}>
                {c(`status.${item.status}`)}
              </Badge>
              {duplicate && <Badge tone="warning">{c("duplicate")}</Badge>}
            </div>
            <div className="cv-batch-actions">
              {item.status === "ready" && (
                <Button size="sm" variant="secondary" onClick={() => onReview(item.id)} disabled={locked}>
                  {c("review")}
                </Button>
              )}
              {(item.status === "failed" || item.status === "expired") && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon={<RotateCcw size={14} aria-hidden="true" />}
                  onClick={() => onRetry(item.id)}
                  disabled={locked}
                >
                  {c("retry")}
                </Button>
              )}
              {item.status === "saved" && item.savedId !== undefined && (
                <Link
                  className="btn btn--ghost btn--sm"
                  to={`/applications/${item.savedId}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span className="btn-label">
                    <ExternalLink size={14} aria-hidden="true" />
                    {t("applications.cvUpload.openApplication")}
                  </span>
                </Link>
              )}
              {REMOVABLE.has(item.status) && (
                <Button
                  size="sm"
                  variant="ghost"
                  iconOnly
                  icon={<X size={14} aria-hidden="true" />}
                  ariaLabel={c("remove", { file: item.file.name })}
                  title={c("remove", { file: item.file.name })}
                  onClick={() => onRemove(item.id)}
                  disabled={locked}
                />
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
