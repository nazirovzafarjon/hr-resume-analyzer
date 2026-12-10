import { Check, X } from "lucide-react";
import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH } from "../../utils/validate";
import { useLanguage } from "../../contexts/LanguageContext";

type PasswordRequirementsProps = {
  password: string;
  /**
   * The backend's minimum for this form: 8 when a password is chosen
   * (register, reset), 1 when it is changed from Settings. A minimum of 1 is
   * not listed, since the field's own "required" message already covers it.
   */
  minLength?: number;
  /** Set by PasswordInput, which links the list to the input. */
  id?: string;
};

type RequirementState = "pending" | "met" | "failed";

/**
 * Live checklist under a new-password field. It mirrors the backend's actual
 * constraints (minimum length, bcrypt's 72-byte limit); stricter rules must be
 * added together with backend validation, not invented here.
 *
 * Nothing is ticked while the field is empty. A met rule turns green with a
 * check, a broken maximum turns red with a cross, and each item carries its
 * state in words for screen readers, so colour is never the only signal.
 */
export default function PasswordRequirements({
  password,
  minLength = PASSWORD_MIN_LENGTH,
  id,
}: PasswordRequirementsProps) {
  const { t } = useLanguage();
  const length = password.length;
  const empty = length === 0;

  const requirements: { key: string; label: string; state: RequirementState }[] = [];
  if (minLength > 1) {
    requirements.push({
      key: "min",
      label: t("auth.passwordRules.minLength", { min: minLength }),
      state: !empty && length >= minLength ? "met" : "pending",
    });
  }
  requirements.push({
    key: "max",
    label: t("auth.passwordRules.maxLength", { max: PASSWORD_MAX_LENGTH }),
    state: empty ? "pending" : length <= PASSWORD_MAX_LENGTH ? "met" : "failed",
  });

  return (
    <div className="requirements-container" id={id}>
      <p className="visually-hidden">{t("auth.passwordRules.title")}</p>
      <ul className="requirements" aria-label={t("auth.passwordRules.title")}>
        {requirements.map(({ key, label, state }) => (
          <li key={key} className={`is-${state}`}>
            <span className="requirement-icon" aria-hidden="true">
              {state === "met" && <Check size={10} strokeWidth={3.2} />}
              {state === "failed" && <X size={10} strokeWidth={3.2} />}
              {state === "pending" && <span className="requirement-dot" />}
            </span>
            <span>
              {label}
              <span className="visually-hidden">
                {" — "}
                {t(state === "met" ? "auth.passwordRules.met" : "auth.passwordRules.notMet")}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
