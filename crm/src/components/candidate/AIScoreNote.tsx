import { Info } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";

/**
 * What an AI match score is and is not, shown next to every HR-facing score.
 *
 * The score compares one resume with one job's requirements. It is not a
 * calibrated probability of success (that would need real hiring outcomes),
 * scores from different prompt versions are not comparable, and the AI never
 * decides: HR does.
 */
export default function AIScoreNote({ model, promptVersion }: { model?: string; promptVersion?: string }) {
  const { t } = useLanguage();
  const details = [model, promptVersion].filter(Boolean).join(" · ");
  return (
    <div className="analysis-score-note">
      <p className="muted-note">
        <Info size={13} aria-hidden="true" style={{ verticalAlign: "-2px", marginRight: "4px" }} />
        {t("candidates.scoreDisclaimer")}
      </p>
      {details && (
        <span className="badge badge--neutral" title={t("candidates.scoreVersionHint")}>
          {details}
        </span>
      )}
    </div>
  );
}
