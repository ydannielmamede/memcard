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
import { shouldAnimateExit } from "../../styles/motion";
import styles from "./Toast.module.css";

export type ToastTone = "success" | "warning" | "error" | "info";

type ToastEntry = {
  id: number;
  tone: ToastTone;
  message: string;
  durationMs: number;
  exiting: boolean;
  paused: boolean;
};

type TimerRecord = {
  timerId: number | null;
  startedAt: number;
  remainingMs: number;
};

export type ToastApi = {
  push: (tone: ToastTone, message: string, durationMs?: number) => void;
  success: (message: string) => void;
  warning: (message: string) => void;
  error: (message: string) => void;
  info: (message: string) => void;
  dismiss: (id: number) => void;
};

const ICONS: Record<ToastTone, string> = {
  success: "✓",
  warning: "△",
  error: "✕",
  info: "ℹ",
};

const ToastContext = createContext<ToastApi | null>(null);

const NOOP_TOAST: ToastApi = {
  push: () => {},
  success: () => {},
  warning: () => {},
  error: () => {},
  info: () => {},
  dismiss: () => {},
};

const EXIT_DURATION_MS = 180;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastEntry[]>([]);
  const nextIdRef = useRef(1);
  const timersRef = useRef<Map<number, TimerRecord>>(new Map());
  const exitTimersRef = useRef<Map<number, number>>(new Map());

  const clearAutoTimer = useCallback((id: number) => {
    const record = timersRef.current.get(id);
    if (record && record.timerId !== null) {
      window.clearTimeout(record.timerId);
    }
    timersRef.current.delete(id);
  }, []);

  const removeNow = useCallback(
    (id: number) => {
      clearAutoTimer(id);
      const exitTimer = exitTimersRef.current.get(id);
      if (exitTimer !== undefined) {
        window.clearTimeout(exitTimer);
        exitTimersRef.current.delete(id);
      }
      setItems((prev) => prev.filter((item) => item.id !== id));
    },
    [clearAutoTimer],
  );

  const dismiss = useCallback(
    (id: number) => {
      clearAutoTimer(id);
      if (!shouldAnimateExit()) {
        removeNow(id);
        return;
      }
      setItems((prev) =>
        prev.map((item) => (item.id === id ? { ...item, exiting: true } : item)),
      );
      if (!exitTimersRef.current.has(id)) {
        const timer = window.setTimeout(() => removeNow(id), EXIT_DURATION_MS);
        exitTimersRef.current.set(id, timer);
      }
    },
    [clearAutoTimer, removeNow],
  );

  const scheduleAutoDismiss = useCallback(
    (id: number, delayMs: number) => {
      if (delayMs <= 0) return;
      clearAutoTimer(id);
      const timerId = window.setTimeout(() => dismiss(id), delayMs);
      timersRef.current.set(id, {
        timerId,
        startedAt: Date.now(),
        remainingMs: delayMs,
      });
    },
    [clearAutoTimer, dismiss],
  );

  const pauseToast = useCallback((id: number) => {
    const record = timersRef.current.get(id);
    if (record && record.timerId !== null) {
      window.clearTimeout(record.timerId);
      const elapsed = Date.now() - record.startedAt;
      record.remainingMs = Math.max(0, record.remainingMs - elapsed);
      record.timerId = null;
    }
    setItems((prev) =>
      prev.map((item) => (item.id === id ? { ...item, paused: true } : item)),
    );
  }, []);

  const resumeToast = useCallback(
    (id: number) => {
      const record = timersRef.current.get(id);
      setItems((prev) =>
        prev.map((item) => (item.id === id ? { ...item, paused: false } : item)),
      );
      if (record && record.timerId === null && record.remainingMs > 0) {
        record.startedAt = Date.now();
        record.timerId = window.setTimeout(() => dismiss(id), record.remainingMs);
      }
    },
    [dismiss],
  );

  const push = useCallback(
    (tone: ToastTone, message: string, durationMs?: number) => {
      const raw = message.trim();
      if (!raw) return;
      const trimmed = raw.length > 220 ? `${raw.slice(0, 217).trimEnd()}…` : raw;
      const id = nextIdRef.current++;
      const ttl = durationMs ?? (tone === "error" || tone === "warning" ? 7000 : 4500);
      setItems((prev) => [
        ...prev.slice(-3),
        { id, tone, message: trimmed, durationMs: ttl, exiting: false, paused: false },
      ]);
      scheduleAutoDismiss(id, ttl);
    },
    [scheduleAutoDismiss],
  );

  useEffect(() => {
    const timers = timersRef.current;
    const exitTimers = exitTimersRef.current;
    return () => {
      timers.forEach((record) => {
        if (record.timerId !== null) window.clearTimeout(record.timerId);
      });
      timers.clear();
      exitTimers.forEach((timer) => window.clearTimeout(timer));
      exitTimers.clear();
    };
  }, []);

  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (msg) => push("success", msg),
      warning: (msg) => push("warning", msg),
      error: (msg) => push("error", msg),
      info: (msg) => push("info", msg),
      dismiss,
    }),
    [dismiss, push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className={styles.stack} aria-live="polite" aria-label="Notificações">
        {items.map((item) => (
          <div
            key={item.id}
            className={[
              styles.toast,
              styles[item.tone],
              item.exiting ? styles.exiting : "",
              item.paused ? styles.paused : "",
            ]
              .filter(Boolean)
              .join(" ")}
            role={item.tone === "error" ? "alert" : "status"}
            onMouseEnter={() => pauseToast(item.id)}
            onMouseLeave={() => resumeToast(item.id)}
          >
            <span className={styles.icon} aria-hidden="true">
              {ICONS[item.tone]}
            </span>
            <span className={styles.message}>{item.message}</span>
            <button
              type="button"
              className={styles.close}
              onClick={() => dismiss(item.id)}
              aria-label="Fechar notificação"
            >
              ×
            </button>
            {item.durationMs > 0 ? (
              <span
                className={styles.progressBar}
                style={{ animationDuration: `${item.durationMs}ms` }}
                aria-hidden="true"
              />
            ) : null}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/** Retorna a API de toast quando montado sob ToastProvider (no-op em testes isolados). */
export function useOptionalToast(): ToastApi {
  return useContext(ToastContext) ?? NOOP_TOAST;
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast precisa estar dentro de <ToastProvider>.");
  }
  return ctx;
}
