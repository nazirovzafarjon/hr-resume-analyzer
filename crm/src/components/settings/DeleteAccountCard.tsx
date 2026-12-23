import { useState, type FormEvent } from "react";
import PasswordInput from "../auth/PasswordInput";
import Button from "../ui/Button";
import Card from "../ui/Card";
import ConfirmDialog from "../ui/ConfirmDialog";
import { useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";
import { getErrorMessage } from "../../utils/apiError";

type Props = {
  kind: "hr" | "candidate";
  /** False for Google-only accounts, which must add a password first. */
  hasPassword: boolean;
  onDelete: (password: string) => Promise<void>;
  /** Drops the local session once the account is gone. */
  onDeleted: () => void;
};

/** Deletes the signed-in account after the password and a confirmation. */
export default function DeleteAccountCard({ kind, hasPassword, onDelete, onDeleted }: Props) {
  const { t } = useLanguage();
  const notify = useNotify();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!password) return setError(t("auth.passwordRequired"));
    setError(undefined);
    setConfirming(true);
  }

  async function handleConfirm() {
    setDeleting(true);
    try {
      await onDelete(password);
      notify.success(t("settings.deleteAccount.done"));
      onDeleted();
    } catch (reason) {
      setError(getErrorMessage(reason));
      setConfirming(false);
      setDeleting(false);
    }
  }

  return (
    <Card title={t("settings.deleteAccount.title")} subtitle={t(`settings.deleteAccount.${kind}`)}>
      {hasPassword ? (
        <form className="delete-account-form" onSubmit={handleSubmit} noValidate>
          <PasswordInput
            label={t("settings.deleteAccount.password")}
            autoComplete="current-password"
            value={password}
            onChange={setPassword}
            error={error}
          />
          <div>
            <Button type="submit" variant="danger">
              {t("settings.deleteAccount.button")}
            </Button>
          </div>
        </form>
      ) : (
        <p className="auth-subtitle" style={{ margin: 0 }}>
          {t("settings.deleteAccount.needsPassword")}
        </p>
      )}
      <ConfirmDialog
        open={confirming}
        title={t("settings.deleteAccount.confirmTitle")}
        message={t(`settings.deleteAccount.${kind}`)}
        confirmLabel={t("settings.deleteAccount.confirm")}
        cancelLabel={t("common.cancel")}
        loading={deleting}
        onConfirm={handleConfirm}
        onCancel={() => setConfirming(false)}
      />
    </Card>
  );
}
