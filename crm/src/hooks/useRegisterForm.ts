import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLanguage } from "../contexts/LanguageContext";
import { getPasswordError, isValidEmail } from "../utils/validate";

export type RegisterField = "fullName" | "email" | "password" | "confirmPassword";

export type RegisterValues = Record<RegisterField, string>;

const FIELDS: RegisterField[] = ["fullName", "email", "password", "confirmPassword"];

const EMPTY: RegisterValues = { fullName: "", email: "", password: "", confirmPassword: "" };

/**
 * State and validation for the sign-up forms (HR and Candidate Portal; both
 * backends take the same full name / email / 8–72 character password).
 *
 * Errors follow "reward early, punish late": a field's message appears only
 * after the person leaves it (or tries to submit), then updates live while
 * they fix it. The success state shows as soon as a visited field is valid.
 * Nothing shouts while someone is still typing a field for the first time.
 */
export function useRegisterForm() {
  const { t } = useLanguage();
  const [values, setValues] = useState<RegisterValues>(EMPTY);
  const [touched, setTouched] = useState<Partial<Record<RegisterField, boolean>>>({});
  const [submitAttempts, setSubmitAttempts] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);

  const errors = useMemo(() => {
    const next: Partial<Record<RegisterField, string>> = {};
    if (!values.fullName.trim()) next.fullName = t("auth.nameRequired");
    if (!values.email.trim()) next.email = t("auth.emailRequired");
    else if (!isValidEmail(values.email)) next.email = t("auth.invalidEmail");
    const passwordError = getPasswordError(values.password, t);
    if (passwordError) next.password = passwordError;
    if (!values.confirmPassword) next.confirmPassword = t("auth.confirmPasswordRequired");
    else if (values.confirmPassword !== values.password) {
      next.confirmPassword = t("auth.passwordMismatch");
    }
    return next;
  }, [values, t]);

  const isValid = Object.keys(errors).length === 0;

  const visible = useCallback(
    (field: RegisterField) => submitAttempts > 0 || Boolean(touched[field]),
    [submitAttempts, touched],
  );

  // After a rejected submit, move focus to the first field that needs work so
  // keyboard and screen reader users land on the problem straight away.
  useEffect(() => {
    if (submitAttempts === 0) return;
    formRef.current?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus();
  }, [submitAttempts]);

  function field(name: RegisterField) {
    const shown = visible(name);
    return {
      value: values[name],
      onChange: (value: string) => setValues((prev) => ({ ...prev, [name]: value })),
      onBlur: () => setTouched((prev) => (prev[name] ? prev : { ...prev, [name]: true })),
      error: shown ? errors[name] : undefined,
      valid: shown && !errors[name],
      required: true,
    };
  }

  /** Call on submit: returns true when the form may be sent. */
  function validateForSubmit(): boolean {
    if (isValid) return true;
    setTouched(Object.fromEntries(FIELDS.map((name) => [name, true])));
    setSubmitAttempts((count) => count + 1);
    return false;
  }

  return { values, field, isValid, validateForSubmit, formRef };
}
