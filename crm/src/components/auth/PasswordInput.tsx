import { useId, useState, type ChangeEvent, type ReactNode } from "react";
import { Eye, EyeOff } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import { FieldError } from "./FieldMessage";
import { describedBy } from "./describedBy";

type PasswordInputProps = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Marks the field as visited, so its validation message may show. */
  onBlur?: () => void;
  name?: string;
  placeholder?: string;
  autoComplete?: string;
  error?: string;
  /** Shows the success state (green border) once the value checks out. */
  valid?: boolean;
  required?: boolean;
  disabled?: boolean;
  /**
   * Extra content under the input that describes it (the live password
   * requirements). It is linked to the input through aria-describedby.
   */
  description?: (id: string) => ReactNode;
};

/** Password input with a show/hide visibility toggle (hidden by default). */
export default function PasswordInput({
  label,
  value,
  onChange,
  onBlur,
  name,
  placeholder,
  autoComplete,
  error,
  valid = false,
  required = false,
  disabled = false,
  description,
}: PasswordInputProps) {
  const { t } = useLanguage();
  const id = useId();
  const errorId = `${id}-error`;
  const descriptionId = `${id}-description`;
  const [visible, setVisible] = useState(false);
  const showValid = valid && !error;

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    onChange(event.target.value);
  }

  const toggleLabel = visible ? t("auth.hidePassword") : t("auth.showPassword");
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
          className={`field-input field-input--with-toggle${stateClass}`}
          type={visible ? "text" : "password"}
          value={value}
          onChange={handleChange}
          onBlur={onBlur}
          placeholder={placeholder}
          autoComplete={autoComplete}
          disabled={disabled}
          required={required || undefined}
          aria-required={required || undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(error && errorId, description && descriptionId)}
          spellCheck={false}
          autoCapitalize="none"
          autoCorrect="off"
        />
        <button
          type="button"
          className="password-toggle"
          onClick={() => setVisible((current) => !current)}
          aria-label={toggleLabel}
          title={toggleLabel}
          // No aria-pressed: the label already names the next action, and a
          // pressed state would contradict it (same rule as ThemeToggle).
          disabled={disabled}
        >
          {visible ? (
            <EyeOff size={18} strokeWidth={1.8} aria-hidden="true" />
          ) : (
            <Eye size={18} strokeWidth={1.8} aria-hidden="true" />
          )}
        </button>
      </div>
      <FieldError id={errorId} message={error} />
      {description?.(descriptionId)}
    </div>
  );
}
