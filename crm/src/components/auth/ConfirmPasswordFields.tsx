import PasswordInput from "./PasswordInput";
import PasswordRequirements from "./PasswordRequirements";
import { useLanguage } from "../../contexts/LanguageContext";

type Props = {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
};

/**
 * Asked when an email is confirmed outside the browser that registered: the
 * typed password becomes the account's password (see auth/registrationKey.ts).
 */
export default function ConfirmPasswordFields({ value, onChange, disabled }: Props) {
  const { t } = useLanguage();
  return (
    <>
      <p className="auth-subtitle" role="status">
        {t("auth.confirmPasswordNeeded")}
      </p>
      <PasswordInput
        label={t("auth.password")}
        name="new-password"
        value={value}
        onChange={onChange}
        autoComplete="new-password"
        disabled={disabled}
        description={(id) => <PasswordRequirements id={id} password={value} />}
      />
    </>
  );
}
