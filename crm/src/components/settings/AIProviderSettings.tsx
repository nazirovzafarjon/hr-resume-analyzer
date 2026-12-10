import { useEffect, useState } from "react";
import { PlugZap, Trash2 } from "lucide-react";
import Card from "../ui/Card";
import Badge from "../ui/Badge";
import Button from "../ui/Button";
import ConfirmDialog from "../ui/ConfirmDialog";
import ErrorState from "../ui/ErrorState";
import { SkeletonText } from "../ui/Skeleton";
import SegmentedControl from "../dashboard/SegmentedControl";
import Select from "../forms/Select";
import TextInput from "../forms/TextInput";
import PasswordInput from "../auth/PasswordInput";
import AuthMessage from "../auth/AuthMessage";
import { useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
import { refreshAIUsage } from "../../hooks/useAIUsage";
import {
  getAIProvider,
  removeAIProvider,
  saveAIProvider,
  testAIProvider,
} from "../../services/settingsService";
import { getErrorMessage } from "../../utils/apiError";
import { formatDate } from "../../utils/date";
import type { AIProviderInput, AIProviderName, AIProviderSettings } from "../../types/user";

const PROVIDER_LABELS: Record<AIProviderName, string> = {
  openrouter: "OpenRouter",
  groq: "Groq",
  gemini: "Google Gemini",
  openai: "OpenAI",
  deepseek: "DeepSeek",
  anthropic: "Anthropic Claude",
  generic: "Generic OpenAI-compatible",
};

type Errors = Partial<Record<"provider" | "apiKey" | "modelId" | "baseUrl", string>>;
type Mode = "default" | "custom";

/**
 * Settings -> AI provider.
 *
 * When the platform fallback is enabled (`!status.required`), HR chooses
 * between YolLab's built-in Free Plan (20 CV checks + 2 AI job creations per
 * month) and connecting their own API key for unlimited usage. The custom key
 * form and "Using your custom provider" badge appear only in Custom mode.
 */
export default function AIProviderSettings() {
  const { t } = useLanguage();
  const notify = useNotify();
  const [status, setStatus] = useState<AIProviderSettings | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [mode, setMode] = useState<Mode>("default");
  const [provider, setProvider] = useState<AIProviderName | "">("");
  const [apiKey, setApiKey] = useState("");
  const [modelId, setModelId] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState<"save" | "test" | "remove" | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // Shown after someone tries the own-key option while it is not offered yet.
  const [ownKeyNotice, setOwnKeyNotice] = useState(false);

  function apply(next: AIProviderSettings) {
    setStatus(next);
    setMode(next.required || (next.source === "custom" && next.user_config_enabled) ? "custom" : "default");
    setProvider(next.provider ?? "");
    setModelId(next.model_id ?? "");
    setBaseUrl(next.base_url ?? "");
    setApiKey("");
    setErrors({});
  }

  useEffect(() => {
    let cancelled = false;
    getAIProvider()
      .then((data) => !cancelled && apply(data))
      .catch(() => !cancelled && setLoadError(true));
    return () => {
      cancelled = true;
    };
  }, []);

  if (loadError) {
    return <ErrorState message={t("settings.aiProvider.loadFailed")} />;
  }
  if (!status) {
    return (
      <Card title={t("settings.aiProvider.title")}>
        <SkeletonText lines={4} />
      </Card>
    );
  }

  const s = (key: string, params?: Record<string, string | number>) =>
    t(`settings.aiProvider.${key}`, params);
  // A saved key can be reused only for the provider it belongs to.
  const keepsSavedKey = status.configured && status.provider === provider;

  function handleModeChange(nextMode: Mode) {
    // Own API keys are not available yet: say so instead of showing the form.
    // (The server refuses saving one too, this only keeps the UI honest.)
    if (nextMode === "custom" && !status?.user_config_enabled) {
      setFeedback(null);
      setOwnKeyNotice(true);
      return;
    }
    setOwnKeyNotice(false);
    setMode(nextMode);
    setFeedback(null);
    setErrors({});
  }

  function validate(): AIProviderInput | null {
    const next: Errors = {};
    const key = apiKey.trim();
    const model = modelId.trim();
    if (!provider) next.provider = s("providerRequired");
    if (!key && !keepsSavedKey) next.apiKey = s("keyRequired");
    else if (key && /\s/.test(key)) next.apiKey = s("noSpaces");
    else if (key && key.length < 8) next.apiKey = s("keyTooShort");
    if (!model) next.modelId = s("modelRequired");
    else if (/\s/.test(model)) next.modelId = s("noSpaces");
    if (provider === "generic") {
      const url = baseUrl.trim();
      if (!url) next.baseUrl = s("baseUrlRequired");
      else if (!/^https:\/\//.test(url)) next.baseUrl = s("baseUrlHttps");
    }
    setErrors(next);
    if (Object.keys(next).length > 0 || !provider) return null;
    const input: AIProviderInput = { provider, model_id: model, ...(key ? { api_key: key } : {}) };
    if (provider === "generic") input.base_url = baseUrl.trim();
    return input;
  }

  async function handleSave() {
    setFeedback(null);
    const input = validate();
    if (!input) return;
    setBusy("save");
    try {
      apply(await saveAIProvider(input));
      // Own key on or off: the limit in the header changes with it.
      void refreshAIUsage();
      notify.success(s("saved"), s("savedMessage"));
    } catch (error) {
      setFeedback({ kind: "error", text: getErrorMessage(error) });
    } finally {
      setBusy(null);
    }
  }

  async function handleTest() {
    setFeedback(null);
    const input = validate();
    if (!input) return;
    setBusy("test");
    try {
      const result = await testAIProvider(input);
      setFeedback({ kind: result.ok ? "success" : "error", text: result.message });
    } catch (error) {
      setFeedback({ kind: "error", text: getErrorMessage(error) });
    } finally {
      setBusy(null);
    }
  }

  async function handleRemove() {
    setBusy("remove");
    try {
      apply(await removeAIProvider());
      void refreshAIUsage();
      setFeedback(null);
      notify.info(s("removed"), s("removedMessage"));
    } catch (error) {
      setFeedback({ kind: "error", text: getErrorMessage(error) });
    } finally {
      setBusy(null);
      setConfirmRemove(false);
    }
  }

  const custom = status.source === "custom";
  // No own provider and no platform fallback: AI features are off for this user.
  const missing = !custom && status.required;
  const effectiveMode: Mode = status.required ? "custom" : mode;
  const headerBadge =
    custom && effectiveMode === "custom" ? (
      <Badge tone="success">{s("usingCustom")}</Badge>
    ) : missing ? (
      <Badge tone="warning">{s("notConfigured")}</Badge>
    ) : undefined;

  const cvUsed =
    status.monthly_cv_limit != null
      ? Math.min(status.cv_checks_used_this_month, status.monthly_cv_limit)
      : status.cv_checks_used_this_month;
  const jobUsed =
    status.monthly_job_limit != null
      ? Math.min(status.job_analyses_used_this_month, status.monthly_job_limit)
      : status.job_analyses_used_this_month;
  const resetsAt = status.quota_resets_at ? formatDate(status.quota_resets_at) : "—";

  return (
    <Card
      title={s("title")}
      subtitle={status.required ? s("subtitleRequired") : s("subtitle")}
      action={headerBadge}
    >
      {!status.required && (
        <div className="ai-provider-mode">
          <SegmentedControl<Mode>
            value={effectiveMode}
            onChange={handleModeChange}
            disabled={busy !== null}
            ariaLabel={s("modeAriaLabel")}
            options={[
              { value: "default", label: s("modeFreePlan") },
              { value: "custom", label: s("modeCustom") },
            ]}
          />
        </div>
      )}

      {effectiveMode === "default" ? (
        <div className="ai-provider-plan">
          {custom ? (
            <>
              <p className="alert alert--info" role="status">
                {s("customCurrentlyActive")}
              </p>
              <div className="ai-provider-actions">
                <Button
                  variant="secondary"
                  onClick={() => setConfirmRemove(true)}
                  disabled={busy !== null}
                >
                  {s("switchToFreePlan")}
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="field-hint">{s("freePlanDesc")}</p>
              {(status.monthly_cv_limit != null || status.monthly_job_limit != null) && (
                <p className="alert alert--info" role="status">
                  {s("freeTier", {
                    cvUsed,
                    cvLimit: status.monthly_cv_limit ?? "∞",
                    jobUsed,
                    jobLimit: status.monthly_job_limit ?? "∞",
                    resetsAt,
                  })}
                </p>
              )}
              {ownKeyNotice && (
                <p className="alert alert--warning" role="alert">
                  {s("ownKeyUnavailable")}
                </p>
              )}
              <div className="ai-provider-actions">
                <Button
                  variant="secondary"
                  onClick={() => handleModeChange("custom")}
                  disabled={busy !== null}
                >
                  {s("connectOwnKey")}
                </Button>
              </div>
            </>
          )}
        </div>
      ) : (
        <form
          className="ai-provider-form"
          onSubmit={(event) => {
            event.preventDefault();
            handleSave();
          }}
          noValidate
        >
          {!status.can_save && <AuthMessage type="error">{s("disabled")}</AuthMessage>}
          {missing && status.can_save && (
            <p className="alert alert--info" role="status">
              {s("requiredHint")}
            </p>
          )}
          {!status.required && !custom && status.can_save && (
            <p className="alert alert--info" role="status">
              {s("customModeHint")}
            </p>
          )}

          <Select
            label={s("provider")}
            value={provider}
            onChange={(value) => setProvider(value as AIProviderName)}
            required
            options={[
              ...(provider ? [] : [{ value: "", label: "—" }]),
              ...status.supported_providers.map((name) => ({ value: name, label: PROVIDER_LABELS[name] ?? name })),
            ]}
          />
          {errors.provider && <p className="field-error">{errors.provider}</p>}

          <div>
            <PasswordInput
              label={keepsSavedKey ? s("apiKeyReplace") : s("apiKey")}
              value={apiKey}
              onChange={setApiKey}
              autoComplete="off"
              error={errors.apiKey}
            />
            <p className="field-hint">
              {keepsSavedKey && status.masked_api_key
                ? `${s("savedKey", { masked: status.masked_api_key })} · ${s("apiKeyHint")}`
                : s("apiKeyHint")}
            </p>
          </div>

          <TextInput
            label={s("modelId")}
            value={modelId}
            onChange={setModelId}
            placeholder="deepseek/deepseek-v4.1-flash"
            hint={s("modelHint")}
            error={errors.modelId}
            autoComplete="off"
            required
          />

          {provider === "generic" && (
            <TextInput
              label={s("baseUrl")}
              value={baseUrl || ""}
              onChange={(v) => setBaseUrl(v)}
              placeholder="https://api.example.com/v1"
              hint={s("baseUrlHint")}
              error={errors.baseUrl}
              autoComplete="off"
              required
            />
          )}

          {feedback && <AuthMessage type={feedback.kind}>{feedback.text}</AuthMessage>}

          <div className="ai-provider-actions">
            {status.configured && (
              <Button
                variant="danger-subtle"
                icon={<Trash2 size={15} />}
                onClick={() => setConfirmRemove(true)}
                disabled={busy !== null}
              >
                {s("remove")}
              </Button>
            )}
            <span className="ai-provider-actions-spacer" />
            <Button
              variant="secondary"
              icon={<PlugZap size={15} />}
              onClick={handleTest}
              loading={busy === "test"}
              disabled={busy !== null && busy !== "test"}
            >
              {s("test")}
            </Button>
            <Button
              type="submit"
              loading={busy === "save"}
              disabled={!status.can_save || (busy !== null && busy !== "save")}
            >
              {s("save")}
            </Button>
          </div>
        </form>
      )}

      <ConfirmDialog
        open={confirmRemove}
        title={s("removeTitle")}
        message={s("removeMessage")}
        confirmLabel={s("remove")}
        danger
        loading={busy === "remove"}
        onConfirm={handleRemove}
        onCancel={() => setConfirmRemove(false)}
      />
    </Card>
  );
}
