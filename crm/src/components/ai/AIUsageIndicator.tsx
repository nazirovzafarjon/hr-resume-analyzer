import { Link } from "react-router-dom";
import { AlertTriangle, KeyRound, Sparkles } from "lucide-react";
import { formatQuota, quotaLevel, useAIUsage } from "../../hooks/useAIUsage";
import { useLanguage } from "../../contexts/LanguageContext";
import { formatLocalDay } from "../../utils/date";

function worst(...levels: Array<"ok" | "low" | "empty">): "ok" | "low" | "empty" {
  return levels.includes("empty") ? "empty" : levels.includes("low") ? "low" : "ok";
}

/**
 * The AI limit in the header, on every HR page: what is left of this month's
 * free CV checks and AI job creations, "own key, no limit" for BYOK, or a
 * warning when AI is not set up. A link to Settings → AI provider, where the
 * limit can be lifted with the user's own key.
 */
export default function AIUsageIndicator() {
  const { t, language } = useLanguage();
  const { usage } = useAIUsage();
  if (!usage) return null;

  const to = "/settings?tab=ai";
  if (usage.mode === "custom") {
    return (
      <Link to={to} className="ai-usage-pill" title={t("aiUsage.ownKeyNoLimit")} aria-label={t("aiUsage.ownKeyNoLimit")}>
        <KeyRound size={14} aria-hidden="true" />
        <span className="ai-usage-pill-text">{t("aiUsage.ownKeyShort")}</span>
      </Link>
    );
  }
  if (usage.mode === "unavailable") {
    return (
      <Link
        to={to}
        className="ai-usage-pill ai-usage-pill--empty"
        title={t("aiUsage.notSetUp")}
        aria-label={t("aiUsage.notSetUp")}
      >
        <AlertTriangle size={14} aria-hidden="true" />
        <span className="ai-usage-pill-text">{t("aiUsage.notSetUpShort")}</span>
      </Link>
    );
  }

  const cv = usage.cv_checks;
  const jobs = usage.job_analyses;
  const cvLimited = cv?.limit != null && cv.remaining != null;
  const jobsLimited = jobs?.limit != null && jobs.remaining != null;
  if (!cvLimited && !jobsLimited) {
    return (
      <Link to={to} className="ai-usage-pill" title={t("aiUsage.unlimited")} aria-label={t("aiUsage.unlimited")}>
        <Sparkles size={14} aria-hidden="true" />
        <span className="ai-usage-pill-text">{t("aiUsage.unlimitedShort")}</span>
      </Link>
    );
  }

  const parts: string[] = [];
  if (cvLimited) {
    parts.push(t("aiUsage.cvLeft", { left: formatQuota(cv.remaining!), limit: cv.limit! }));
  }
  if (jobsLimited) {
    parts.push(t("aiUsage.jobsLeft", { left: formatQuota(jobs.remaining!), limit: jobs.limit! }));
  }
  const resets = usage.resets_at ? t("aiUsage.resetsOn", { date: formatLocalDay(usage.resets_at, language) }) : "";
  const label = `${t("aiUsage.title")}: ${parts.join(", ")}. ${resets}`.trim();
  const level = worst(quotaLevel(cv), quotaLevel(jobs));

  return (
    <Link to={to} className={`ai-usage-pill ai-usage-pill--${level}`} title={label} aria-label={label}>
      <Sparkles size={14} aria-hidden="true" />
      {cvLimited && (
        <span className="ai-usage-pill-part">
          <strong>{formatQuota(cv.remaining!)}</strong>/{cv.limit}
          <span className="ai-usage-pill-text"> {t("aiUsage.cvShort")}</span>
        </span>
      )}
      {jobsLimited && (
        <span className="ai-usage-pill-part">
          <strong>{formatQuota(jobs.remaining!)}</strong>/{jobs.limit}
          <span className="ai-usage-pill-text"> {t("aiUsage.jobsShort")}</span>
        </span>
      )}
    </Link>
  );
}
