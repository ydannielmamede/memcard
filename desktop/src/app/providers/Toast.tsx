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
import styles from "./Toast.module.css";

export type ToastTone = "success" | "warning" | "error" | "info";

type ToastEntry = {
  id: number;
  tone: ToastTone;
  message: string;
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

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastEntry[]>([]);
  const nextIdRef = useRef(1);
  const timersRef = useRef<Map<number, number>>(new Map());

  const dismiss = useCallback((id: number) => {
    const timer = timersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timersRef.current.delete(id);
    }
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (tone: ToastTone, message: string, durationMs?: number) => {
      const raw = message.trim();
      if (!raw) return;
      const trimmed = raw.length > 220 ? `${raw.slice(0, 217).trimEnd()}…` : raw;
      const id = nextIdRef.current++;
      const ttl = durationMs ?? (tone === "error" || tone === "warning" ? 7000 : 4500);
      setItems((prev) => [...prev.slice(-3), { id, tone, message: trimmed }]);
      if (ttl > 0) {
        const timer = window.setTimeout(() => dismiss(id), ttl);
        timersRef.current.set(id, timer);
      }
    },
    [dismiss],
  );

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.clear();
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
            className={`${styles.toast} ${styles[item.tone]}`}
            role={item.tone === "error" ? "alert" : "status"}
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
