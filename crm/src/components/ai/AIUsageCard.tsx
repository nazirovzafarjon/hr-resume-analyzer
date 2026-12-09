import { AlertTriangle, KeyRound, Sparkles } from "lucide-react";
import Card from "../ui/Card";
import Button from "../ui/Button";
import { formatQuota, quotaLevel, useAIUsage } from "../../hooks/useAIUsage";
import { useLanguage } from "../../contexts/LanguageContext";
import { formatLocalDay } from "../../utils/date";
import type { AIUsageQuota } from "../../types/user";

function QuotaMeter({ label, quota }: { label: string; quota: AIUsageQuota }) {
  const { t } = useLanguage();
  if (quota.limit === null || quota.remaining === null) {
    return (
      <div className="ai-usage-meter">
        <div className="ai-usage-meter-head">
          <span>{label}</span>
          <strong>{t("aiUsage.unlimitedShort")}</strong>
        </div>
      </div>
    );
  }
  const usedShare = quota.limit > 0 ? Math.min(100, Math.round((quota.used / quota.limit) * 100)) : 100;
  return (
    <div className={`ai-usage-meter ai-usage-meter--${quotaLevel(quota)}`}>
      <div className="ai-usage-meter-head">
        <span>{label}</span>
        <span>
          {t("aiUsage.card.left", { left: formatQuota(quota.remaining), limit: quota.limit })}
        </span>
      </div>
      <div
        className="progress-bar"
        role="progressbar"
        aria-label={label}
        aria-valuenow={quota.used}
        aria-valuemin={0}
        aria-valuemax={quota.limit}
        aria-valuetext={t("aiUsage.card.used", { used: formatQuota(quota.used), limit: quota.limit })}
      >
        <div className="progress-bar-fill" style={{ width: `${usedShare}%` }} />
      </div>
      <p className="ai-usage-meter-sub">
        {t("aiUsage.card.used", { used: formatQuota(quota.used), limit: quota.limit })}
      </p>
    </div>
  );
}

/**
 * Dashboard card: this month's AI limits with what is used and left, when
 * they start again, and how to lift them (the user's own AI key).
 */
export default function AIUsageCard() {
  const { t, language } = useLanguage();
  const { usage } = useAIUsage();
  if (!usage) return null;

  const settingsButton = (label: string) => (
    <Button variant="secondary" size="sm" to="/settings?tab=ai">
      {label}
    </Button>
  );

  if (usage.mode === "custom") {
    return (
      <Card className="ai-usage-card" icon={<KeyRound size={16} />} title={t("aiUsage.title")} action={settingsButton(t("aiUsage.openSettings"))}>
        <p className="ai-usage-card-lead">{t("aiUsage.ownKeyNoLimit")}</p>
        <p className="muted-note">{t("aiUsage.card.ownKeyText")}</p>
      </Card>
    );
  }
  if (usage.mode === "unavailable") {
    return (
      <Card className="ai-usage-card" icon={<AlertTriangle size={16} />} title={t("aiUsage.title")} action={settingsButton(t("aiUsage.connect"))}>
        <p className="ai-usage-card-lead">{t("aiUsage.notSetUp")}</p>
        <p className="muted-note">{t("aiUsage.card.notSetUpText")}</p>
      </Card>
    );
  }

  const resets = usage.resets_at ? t("aiUsage.resetsOn", { date: formatLocalDay(usage.resets_at, language) }) : null;
  return (
    <Card
      className="ai-usage-card"
      icon={<Sparkles size={16} />}
      title={t("aiUsage.title")}
      subtitle={resets ?? t("aiUsage.unlimited")}
      action={settingsButton(t("aiUsage.liftLimit"))}
    >
      <div className="ai-usage-meters">
        {usage.cv_checks && <QuotaMeter label={t("aiUsage.card.cvChecks")} quota={usage.cv_checks} />}
        {usage.job_analyses && <QuotaMeter label={t("aiUsage.card.jobAnalyses")} quota={usage.job_analyses} />}
      </div>
      <p className="muted-note ai-usage-card-costs">
        {t("aiUsage.card.costs", {
          check: formatQuota(usage.cv_check_cost),
          upload: formatQuota(usage.cv_upload_cost),
        })}
      </p>
    </Card>
  );
}
