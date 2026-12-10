import { AlertCircle } from "lucide-react";

type FieldErrorProps = {
  id: string;
  message?: string;
};

/**
 * Validation message under an auth field. The icon (not only the red colour)
 * marks it as an error, and role="alert" makes screen readers announce it the
 * moment it appears; the input points at it through aria-describedby.
 */
export function FieldError({ id, message }: FieldErrorProps) {
  if (!message) return null;
  return (
    <p className="field-error auth-field-error" id={id} role="alert">
      <AlertCircle size={14} strokeWidth={2.2} aria-hidden="true" />
      <span>{message}</span>
    </p>
  );
}
