import { useId, type ChangeEvent } from "react";
import { Check } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import { FieldError } from "./FieldMessage";
import { describedBy } from "./describedBy";

type AuthInputProps = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Marks the field as visited, so its validation message may show. */
  onBlur?: () => void;
  type?: "text" | "email";
  name?: string;
  placeholder?: string;
  autoComplete?: string;
  error?: string;
  /** Shows the success state (green border and check) once a value checks out. */
  valid?: boolean;
  required?: boolean;
  maxLength?: number;
  disabled?: boolean;
};

/**
 * Text/email input with label and every state the auth forms need:
 * default, hover, focus, error (icon + message), valid and disabled.
 */
export default function AuthInput({
  label,
  value,
  onChange,
  onBlur,
  type = "text",
  name,
  placeholder,
  autoComplete,
  error,
  valid = false,
  required = false,
  maxLength,
  disabled = false,
}: AuthInputProps) {
  const { t } = useLanguage();
  const id = useId();
  const errorId = `${id}-error`;
  const showValid = valid && !error;

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    onChange(event.target.value);
  }

  const stateClass = error ? " field-input--error" : showValid ? " field-input--valid" : "";

  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <div className="field-input-wrapper">
        <input
          id={id}
          name={name}
          className={`field-input${showValid ? " field-input--with-status" : ""}${stateClass}`}
          type={type}
          value={value}
          onChange={handleChange}
          onBlur={onBlur}
          placeholder={placeholder}
          autoComplete={autoComplete}
          maxLength={maxLength}
          disabled={disabled}
          required={required || undefined}
          aria-required={required || undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(error && errorId)}
          spellCheck={type === "email" ? false : undefined}
          autoCapitalize={type === "email" ? "none" : undefined}
        />
        {showValid && (
          <span className="field-status-icon" title={t("auth.fieldValid")}>
            <Check size={16} strokeWidth={2.4} aria-hidden="true" />
          </span>
        )}
      </div>
      <FieldError id={errorId} message={error} />
    </div>
  );
}
