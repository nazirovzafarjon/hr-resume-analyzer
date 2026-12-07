import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

/** Visual tone of a notification. */
export type ToastTone = "success" | "error" | "warning" | "info";

export type ToastInput = {
  tone?: ToastTone;
  /** Short, scannable headline ("Job created"). */
  title: string;
  /** Optional supporting line with the detail ("Backend Developer at Acme"). */
  message?: string;
  /** Milliseconds before auto-dismiss. `0` keeps the toast until dismissed. */
  duration?: number;
  /** One follow-up button ("View"); the toast closes after it runs. */
  action?: { label: string; onClick: () => void };
  /** Replaces the tone's icon (e.g. a notification's own icon). */
  icon?: ReactNode;
};

export type Toast = ToastInput & {
  id: number;
  tone: ToastTone;
  duration: number;
  /** Playing its exit animation; removed from the queue right after. */
  leaving?: boolean;
};

type ToastContextValue = {
  toasts: Toast[];
  /** Show a notification. Returns its id so callers can dismiss it early. */
  notify: (input: ToastInput | string) => number;
  dismiss: (id: number) => void;
  clear: () => void;
  /** Stop a toast's auto-dismiss clock (pointer over it, or focus inside). */
  pause: (id: number) => void;
  /** Restart the clock with the time that was left. */
  resume: (id: number) => void;
};

/** Auto-dismiss clock of one toast; `handle` is unset while paused. */
type DismissClock = { handle?: number; deadline: number; remaining: number };

const ToastContext = createContext<ToastContextValue | undefined>(undefined);

/**
 * Cap on simultaneously visible toasts. Without a cap, a burst of API errors
 * (e.g. the auto-analyze flow reporting per-record failures) would stack an
 * unreadable wall of notifications, so the oldest is dropped instead.
 */
const MAX_VISIBLE = 4;

/** Length of the toast-out animation in index.css. */
export const TOAST_EXIT_MS = 160;

const DEFAULT_DURATIONS: Record<ToastTone, number> = {
  success: 4000,
  info: 4500,
  warning: 6000,
  // Errors stay a little longer — they usually carry an action to take.
  error: 7000,
};

/**
 * Global notification centre. Any component can call `useToast().notify(...)`
 * — for example after creating a job, copying an application link or when an
 * AI analysis finishes — and <Toaster /> renders the queue.
 *
 * Deliberately dependency-free and tiny: toasts are plain state, auto-dismiss
 * is one timeout per toast (paused while the user reads or interacts with
 * it, as WCAG 2.2.1 asks), and the id counter is a ref so re-renders never
 * re-create ids. A dismissed toast is flagged `leaving` for its exit
 * animation and dropped from the queue afterwards.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const clocks = useRef(new Map<number, DismissClock>());
  const exitTimers = useRef(new Set<number>());

  const dismiss = useCallback((id: number) => {
    const clock = clocks.current.get(id);
    if (clock?.handle !== undefined) window.clearTimeout(clock.handle);
    clocks.current.delete(id);
    setToasts((current) =>
      current.map((toast) => (toast.id === id && !toast.leaving ? { ...toast, leaving: true } : toast)),
    );
    const exit = window.setTimeout(() => {
      exitTimers.current.delete(exit);
      setToasts((current) => current.filter((toast) => toast.id !== id));
    }, TOAST_EXIT_MS);
    exitTimers.current.add(exit);
  }, []);

  const startClock = useCallback(
    (id: number, ms: number) => {
      clocks.current.set(id, {
        handle: window.setTimeout(() => dismiss(id), ms),
        deadline: Date.now() + ms,
        remaining: ms,
      });
    },
    [dismiss],
  );

  const pause = useCallback((id: number) => {
    const clock = clocks.current.get(id);
    if (!clock || clock.handle === undefined) return;
    window.clearTimeout(clock.handle);
    clock.handle = undefined;
    clock.remaining = Math.max(0, clock.deadline - Date.now());
  }, []);

  const resume = useCallback(
    (id: number) => {
      const clock = clocks.current.get(id);
      if (!clock || clock.handle !== undefined) return;
      startClock(id, clock.remaining);
    },
    [startClock],
  );

  // Nothing may fire into an unmounted provider.
  useEffect(() => {
    const clockMap = clocks.current;
    const exits = exitTimers.current;
    return () => {
      clockMap.forEach((clock) => window.clearTimeout(clock.handle));
      clockMap.clear();
      exits.forEach((timer) => window.clearTimeout(timer));
      exits.clear();
    };
  }, []);

  const notify = useCallback(
    (input: ToastInput | string): number => {
      const raw: ToastInput = typeof input === "string" ? { title: input } : input;
      const tone: ToastTone = raw.tone ?? "info";
      const id = nextId.current++;
      const toast: Toast = {
        ...raw,
        id,
        tone,
        duration: raw.duration ?? DEFAULT_DURATIONS[tone],
      };

      setToasts((current) => {
        const next = [...current, toast];
        const visible = next.filter((item) => !item.leaving);
        if (visible.length <= MAX_VISIBLE) return next;
        const dropped = new Set(visible.slice(0, visible.length - MAX_VISIBLE).map((item) => item.id));
        return next.filter((item) => !dropped.has(item.id));
      });

      if (toast.duration > 0) startClock(id, toast.duration);

      return id;
    },
    [startClock],
  );

  const clear = useCallback(() => {
    clocks.current.forEach((clock) => window.clearTimeout(clock.handle));
    clocks.current.clear();
    setToasts([]);
  }, []);

  const value = useMemo<ToastContextValue>(
    () => ({ toasts, notify, dismiss, clear, pause, resume }),
    [toasts, notify, dismiss, clear, pause, resume],
  );

  return <ToastContext.Provider value={value}>{children}</ToastContext.Provider>;
}

/** Access the notification centre; must be used within a ToastProvider. */
export function useToast(): ToastContextValue {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return context;
}

/** Convenience hook for the common tones, with i18n-agnostic strings. */
export function useNotify() {
  const { notify } = useToast();
  return useMemo(
    () => ({
      success: (title: string, message?: string) =>
        notify({ tone: "success", title, message }),
      error: (title: string, message?: string) =>
        notify({ tone: "error", title, message }),
      warning: (title: string, message?: string) =>
        notify({ tone: "warning", title, message }),
      info: (title: string, message?: string) => notify({ tone: "info", title, message }),
    }),
    [notify],
  );
}
