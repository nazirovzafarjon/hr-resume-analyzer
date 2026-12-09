import { actionsLeft, formatQuota, useAIUsage } from "./useAIUsage";
import { useLanguage } from "../contexts/LanguageContext";

/**
 * - `job`: AI job analysis (one AI job creation)
 * - `cvCheck`: a full AI check of a CV (one CV check)
 * - `cvUpload`: the AI read of HR-uploaded CVs into drafts (half a check each)
 */
export type AIAction = "job" | "cvCheck" | "cvUpload";

export type AIActionCost = {
  /** What to show next to the button; null while nothing is known. */
  message: string | null;
  tone: "muted" | "warning" | "error";
  /**
   * The AI cannot run: the button should be off. A CV upload is never
   * blocked: without AI, HR fills the draft by hand.
   */
  blocked: boolean;
};

const NOTHING: AIActionCost = { message: null, tone: "muted", blocked: false };

/**
 * What an AI action costs and what is left this month, for the text next to
 * its button. `count` is how many items the action covers (CV upload).
 */
export function useAIActionCost(action: AIAction, count = 1): AIActionCost {
  const { t } = useLanguage();
  const { usage } = useAIUsage();
  if (!usage) return NOTHING;

  if (usage.mode === "custom") return { message: t("aiUsage.ownKeyNoLimit"), tone: "muted", blocked: false };
  if (usage.mode === "unavailable") {
    return action === "cvUpload"
      ? { message: t("aiUsage.cost.uploadWithoutAi"), tone: "warning", blocked: false }
      : { message: t("aiUsage.cost.notSetUp"), tone: "error", blocked: true };
  }

  const quota = action === "job" ? usage.job_analyses : usage.cv_checks;
  const cost = action === "job" ? 1 : action === "cvCheck" ? usage.cv_check_cost : usage.cv_upload_cost;
  const left = actionsLeft(quota, cost);
  if (left === null || !quota || quota.limit === null || quota.remaining === null) return NOTHING;

  const params = { left: formatQuota(quota.remaining), limit: quota.limit };
  if (left === 0) {
    if (action === "cvUpload") return { message: t("aiUsage.cost.uploadLimitReached"), tone: "warning", blocked: false };
    return {
      message: t(action === "job" ? "aiUsage.cost.jobLimitReached" : "aiUsage.cost.cvLimitReached"),
      tone: "error",
      blocked: true,
    };
  }
  if (action === "cvUpload") {
    const message =
      count > left
        ? t("aiUsage.cost.uploadPartly", { ...params, fit: left, count })
        : t("aiUsage.cost.uploadLeft", params);
    return { message, tone: count > left ? "warning" : "muted", blocked: false };
  }
  return {
    message: t(action === "job" ? "aiUsage.cost.jobLeft" : "aiUsage.cost.cvLeft", params),
    tone: left <= 1 ? "warning" : "muted",
    blocked: false,
  };
}
