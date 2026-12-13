import { useMemo, useState } from "react";
import Button from "../ui/Button";
import Card from "../ui/Card";
import EmptyState from "../ui/EmptyState";
import StatCard from "../ui/StatCard";
import Table, { type TableColumn } from "../ui/Table";
import { SkeletonCards } from "../ui/Skeleton";
import { ToolbarSelect } from "./filters";
import { useLanguage } from "../../contexts/LanguageContext";
import { useApiQuery } from "../../hooks/useApiQuery";
import { fetchAIUsage } from "../../services/adminService";
import { getErrorMessage } from "../../utils/apiError";
import { formatScore } from "./badges";
import { formatTokens, formatUsd } from "../../pages/admin/adminFormat";
import type { AIUsageReport, AIUsageRow } from "../../types/admin";

const PERIODS = [7, 30, 90, 365];

type PromptRow = AIUsageReport["prompt_versions"][number];

/**
 * Tokens and USD cost of AI work: totals, the projected cost of 1,000 CV
 * analyses, and the split by model and by HR user. A cost the backend does
 * not know is shown as "—" with the number of unpriced runs, never guessed.
 */
export default function AIUsageCard() {
  const { t } = useLanguage();
  const [days, setDays] = useState(30);
  const usage = useApiQuery(() => fetchAIUsage(days), `ai-usage-${days}`);
  const data = usage.data;

  const costCell = (row: AIUsageRow) => (
    <div>
      <div>{formatUsd(row.cost_usd)}</div>
      {row.unpriced_runs > 0 && (
        <div className="table-secondary">{t("admin.ai.usage.unpricedRuns", { count: row.unpriced_runs })}</div>
      )}
    </div>
  );

  const tokenCell = (row: AIUsageRow) => (
    <span className="table-muted">
      {formatTokens(row.input_tokens)} / {formatTokens(row.output_tokens)}
    </span>
  );

  const modelColumns = useMemo<TableColumn<AIUsageRow>[]>(
    () => [
      {
        header: t("admin.ai.provider"),
        render: (row) => (
          <div>
            <div>{row.model ?? "—"}</div>
            <div className="table-secondary">
              {row.provider ?? "—"}
              {row.source === "custom" ? ` · ${t("admin.ai.customKey")}` : ""}
            </div>
          </div>
        ),
      },
      { header: t("admin.ai.usage.runs"), className: "table-number", render: (row) => row.runs },
      { header: t("admin.ai.usage.tokens"), hideOnMobile: true, render: tokenCell },
      { header: t("admin.ai.usage.avgCost"), className: "table-number", hideOnMobile: true, render: (row) => formatUsd(row.avg_cost_usd) },
      { header: t("admin.ai.usage.cost"), className: "table-number", render: costCell },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps -- cells only read t
    [t],
  );

  const ownerColumns = useMemo<TableColumn<AIUsageRow>[]>(
    () => [
      { header: t("admin.ai.batchOwner"), render: (row) => row.owner_email ?? t("admin.ai.usage.deletedUser") },
      { header: t("admin.ai.usage.runs"), className: "table-number", render: (row) => row.runs },
      { header: t("admin.ai.usage.tokens"), hideOnMobile: true, render: tokenCell },
      { header: t("admin.ai.usage.cost"), className: "table-number", render: costCell },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps -- cells only read t
    [t],
  );

  const promptColumns = useMemo<TableColumn<PromptRow>[]>(
    () => [
      { header: t("admin.ai.usage.promptVersion"), render: (row) => row.prompt_version ?? t("admin.ai.usage.unversioned") },
      { header: t("admin.ai.usage.runs"), className: "table-number", render: (row) => row.runs },
      { header: t("admin.ai.usage.avgScore"), className: "table-number", render: (row) => formatScore(row.avg_score) },
    ],
    [t],
  );

  return (
    <Card
      title={t("admin.ai.usage.title")}
      subtitle={t("admin.ai.usage.subtitle")}
      action={
        <ToolbarSelect
          label={t("admin.ai.usage.period")}
          value={String(days)}
          onChange={(value) => setDays(Number(value))}
          options={PERIODS.map((value) => ({ value: String(value), label: t("admin.ai.usage.lastDays", { count: value }) }))}
        />
      }
    >
      {usage.error && !data ? (
        <EmptyState
          tone="error"
          title={t("errors.loadTitle")}
          message={getErrorMessage(usage.error, t("errors.loadMessage"))}
          action={<Button onClick={usage.reload}>{t("common.retry")}</Button>}
        />
      ) : !data ? (
        <SkeletonCards count={4} />
      ) : (
        <div className="ai-usage">
          <div className="stat-grid">
            <StatCard
              label={t("admin.ai.usage.totalCost")}
              value={formatUsd(data.totals.cost_usd)}
              hint={
                data.totals.unpriced_runs > 0
                  ? t("admin.ai.usage.unpricedRuns", { count: data.totals.unpriced_runs })
                  : t("admin.ai.usage.runsCount", { count: data.totals.runs })
              }
              tone={data.totals.unpriced_runs > 0 ? "warning" : "default"}
            />
            <StatCard
              label={t("admin.ai.usage.per1000")}
              value={formatUsd(data.cost_per_1000_cv_usd)}
              hint={t("admin.ai.usage.per1000Hint")}
              tone="primary"
            />
            <StatCard
              label={t("admin.ai.usage.inputTokens")}
              value={formatTokens(data.totals.input_tokens)}
              hint={t("admin.ai.usage.meteredRuns", { count: data.totals.metered_runs })}
            />
            <StatCard
              label={t("admin.ai.usage.outputTokens")}
              value={formatTokens(data.totals.output_tokens)}
            />
          </div>

          {data.totals.unpriced_runs > 0 && (
            <p className="admin-note">{t("admin.ai.usage.pricesNote")}</p>
          )}

          <h3 className="mini-heading">{t("admin.ai.usage.byModel")}</h3>
          <Table
            columns={modelColumns}
            rows={data.by_model}
            rowKey={(row) => `${row.provider}|${row.model}|${row.source}`}
            caption={t("admin.ai.usage.byModel")}
            emptyState={<EmptyState title={t("admin.ai.usage.emptyTitle")} message={t("admin.ai.usage.emptyMessage")} />}
          />
          {data.top_owners.length > 0 && (
            <>
              <h3 className="mini-heading">{t("admin.ai.usage.byOwner")}</h3>
              <Table
                columns={ownerColumns}
                rows={data.top_owners}
                rowKey={(row) => row.owner_email ?? "deleted"}
                caption={t("admin.ai.usage.byOwner")}
              />
            </>
          )}
          {data.prompt_versions.length > 0 && (
            <>
              <h3 className="mini-heading">{t("admin.ai.usage.byPrompt")}</h3>
              <Table
                columns={promptColumns}
                rows={data.prompt_versions}
                rowKey={(row) => row.prompt_version ?? "none"}
                caption={t("admin.ai.usage.byPrompt")}
              />
              <p className="admin-note">{t("admin.ai.usage.promptNote")}</p>
            </>
          )}
        </div>
      )}
    </Card>
  );
}
