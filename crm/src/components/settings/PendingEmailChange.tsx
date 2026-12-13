import { useState, type FormEvent } from "react";
import Button from "../ui/Button";
import AuthMessage from "../auth/AuthMessage";
import { useLanguage } from "../../contexts/LanguageContext";
import { getErrorMessage } from "../../utils/apiError";

type Props = {
  /** The new address the code was sent to. */
  pendingEmail: string;
  /** Send the code; resolves once the account email has switched. */
  onConfirm: (code: string) => Promise<void>;
  /** Forget the pending change. */
  onCancel: () => Promise<void>;
};

/**
 * "Enter the code we sent to your new email" box, shared by the HR settings
 * and the Candidate Portal profile. The account email changes only on the
 * server, after the right code: this is just the form for it.
 */
export default function PendingEmailChange({ pendingEmail, onConfirm, onCancel }: Props) {
  const { t } = useLanguage();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) {
      setError(t("settings.emailChange.codeInvalid"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onConfirm(code.trim());
      setCode("");
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel() {
    setBusy(true);
    setError(null);
    try {
      await onCancel();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="pending-email-change"
      onSubmit={handleSubmit}
      style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)" }}
      aria-label={t("settings.emailChange.title")}
    >
      <p style={{ margin: 0 }}>{t("settings.emailChange.codeSent", { email: pendingEmail })}</p>
      <label className="field-label" htmlFor="pending-email-code">
        {t("settings.emailChange.codeLabel")}
      </label>
      <input
        id="pending-email-code"
        className={`field-input${error ? " field-input--error" : ""}`}
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        value={code}
        onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        aria-invalid={Boolean(error)}
      />
      {error && <AuthMessage type="error">{error}</AuthMessage>}
      <div style={{ display: "flex", gap: "var(--space-sm)", justifyContent: "flex-end", flexWrap: "wrap" }}>
        <Button type="button" variant="secondary" onClick={handleCancel} disabled={busy}>
          {t("settings.emailChange.cancel")}
        </Button>
        <Button type="submit" loading={busy}>
          {t("settings.emailChange.confirm")}
        </Button>
      </div>
    </form>
  );
}
