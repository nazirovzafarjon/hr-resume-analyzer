import PasswordInput from "../auth/PasswordInput";
import { useLanguage } from "../../contexts/LanguageContext";

type Props = {
  /** False for Google-only accounts, which must add a password first. */
  hasPassword: boolean;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  disabled?: boolean;
};

/**
 * Shown once the email field holds a new address: the server switches emails
 * only for someone who knows the current password.
 */
export default function EmailChangePassword({ hasPassword, value, onChange, error, disabled }: Props) {
  const { t } = useLanguage();
  if (!hasPassword) {
    return (
      <p className="auth-subtitle" role="status" style={{ margin: 0 }}>
        {t("settings.emailChange.needsPassword")}
      </p>
    );
  }
  return (
    <PasswordInput
      label={t("settings.emailChange.currentPassword")}
      name="current-password"
      autoComplete="current-password"
      value={value}
      onChange={onChange}
      error={error}
      disabled={disabled}
    />
  );
}
