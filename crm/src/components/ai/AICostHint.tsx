import { Link } from "react-router-dom";
import { useLanguage } from "../../contexts/LanguageContext";
import type { AIActionCost } from "../../hooks/useAIActionCost";

/**
 * The line next to an AI button: what it costs and what is left this month,
 * or why it is off. A blocked action links to Settings → AI provider.
 */
export default function AICostHint({ cost, className }: { cost: AIActionCost; className?: string }) {
  const { t } = useLanguage();
  if (!cost.message) return null;
  return (
    <p
      className={`ai-cost-hint ai-cost-hint--${cost.tone}${className ? ` ${className}` : ""}`}
      role={cost.blocked ? "alert" : undefined}
      data-testid="ai-cost-hint"
    >
      {cost.message}
      {cost.blocked && (
        <>
          {" "}
          <Link to="/settings?tab=ai">{t("aiUsage.openSettings")}</Link>
        </>
      )}
    </p>
  );
}
