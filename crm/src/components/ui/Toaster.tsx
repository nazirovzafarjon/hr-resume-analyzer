import { useRef, type CSSProperties, type FocusEvent } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { useToast, type Toast, type ToastTone } from "../../contexts/ToastContext";
import { useLanguage } from "../../contexts/LanguageContext";

const TONE_ICONS: Record<ToastTone, typeof Info> = {
  success: CheckCircle2,
  error: XCircle,
  warning: AlertTriangle,
  info: Info,
};

/**
 * One notification. Its auto-dismiss clock stops while the pointer is over
 * it or focus is inside it (so it never vanishes mid-read or mid-click), and
 * a thin countdown line shows the time left, paused by the same CSS states.
 */
function ToastItem({ toast }: { toast: Toast }) {
  const { dismiss, pause, resume } = useToast();
  const { t } = useLanguage();
  const hovered = useRef(false);
  const focused = useRef(false);

  const Icon = TONE_ICONS[toast.tone];
  const assertive = toast.tone === "error";

  const sync = () => {
    if (hovered.current || focused.current) pause(toast.id);
    else resume(toast.id);
  };

  const handleBlur = (event: FocusEvent<HTMLDivElement>) => {
    // Focus moving between the toast's own controls is not leaving it.
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
    focused.current = false;
    sync();
  };

  return (
    <div
      className={`toast toast--${toast.tone}${toast.leaving ? " toast--leaving" : ""}`}
      role={assertive ? "alert" : "status"}
      aria-live={assertive ? "assertive" : "polite"}
      onMouseEnter={() => {
        hovered.current = true;
        sync();
      }}
      onMouseLeave={() => {
        hovered.current = false;
        sync();
      }}
      onFocus={() => {
        focused.current = true;
        sync();
      }}
      onBlur={handleBlur}
    >
      <span className="toast-icon" aria-hidden="true">
        {toast.icon ?? <Icon size={18} />}
      </span>
      <div className="toast-content">
        <p className="toast-title">{toast.title}</p>
        {toast.message && <p className="toast-message">{toast.message}</p>}
        {toast.action && (
          <button
            type="button"
            className="toast-action-button"
            onClick={() => {
              toast.action?.onClick();
              dismiss(toast.id);
            }}
          >
            {toast.action.label}
          </button>
        )}
      </div>
      <button
        type="button"
        className="toast-close"
        onClick={() => dismiss(toast.id)}
        aria-label={t("toast.dismiss")}
      >
        <X size={14} aria-hidden="true" />
      </button>
      {toast.duration > 0 && !toast.leaving && (
        <span
          className="toast-timer"
          aria-hidden="true"
          style={{ "--toast-duration": `${toast.duration}ms` } as CSSProperties}
        />
      )}
    </div>
  );
}

/**
 * Renders the global toast queue in a fixed viewport. Mounted once by the
 * providers, so every page can push notifications without owning UI.
 *
 * Errors are announced assertively (role="alert"), everything else politely
 * (role="status"), and each toast can be dismissed with the keyboard. A toast
 * may carry one action button ("View"), which closes it after running.
 */
export default function Toaster() {
  const { toasts } = useToast();

  if (toasts.length === 0) return null;

  return (
    <div className="toast-viewport">
      {toasts.map((toast) => (
        <ToastItem key={toast.id} toast={toast} />
      ))}
    </div>
  );
}
