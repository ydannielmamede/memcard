import { useEffect, useRef, useState, type ReactNode } from "react";
import { shouldAnimateExit } from "../../styles/motion";
import styles from "./Callout.module.css";

export type CalloutTone = "success" | "warning" | "error" | "info";

const ICONS: Record<CalloutTone, string> = {
  success: "✓",
  warning: "△",
  error: "✕",
  info: "ℹ",
};

export type CalloutProps = {
  tone: CalloutTone;
  title?: string;
  children: ReactNode;
  actions?: ReactNode;
  onDismiss?: () => void;
  className?: string;
};

/**
 * Faixa de feedback com cor semântica, ícone, ações opcionais e botão de fechar.
 * Usa `role="alert"` para erros e `role="status"` para os demais estados.
 */
export function Callout({
  tone,
  title,
  children,
  actions,
  onDismiss,
  className,
}: CalloutProps) {
  const [exiting, setExiting] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  const handleDismiss = () => {
    if (!onDismiss) return;
    if (!shouldAnimateExit()) {
      onDismiss();
      return;
    }
    setExiting(true);
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      onDismiss();
    }, 170);
  };

  return (
    <section
      className={[styles.callout, styles[tone], exiting ? styles.exiting : "", className]
        .filter(Boolean)
        .join(" ")}
      role={tone === "error" ? "alert" : "status"}
      aria-live={tone === "error" ? "assertive" : "polite"}
    >
      <div className={styles.leading}>
        <span className={styles.icon} aria-hidden="true">
          {ICONS[tone]}
        </span>
        <div className={styles.content}>
          {title ? <strong className={styles.title}>{title}</strong> : null}
          <div className={styles.body}>{children}</div>
        </div>
      </div>
      {actions || onDismiss ? (
        <div className={styles.trailing}>
          {actions}
          {onDismiss ? (
            <button
              type="button"
              className={styles.dismiss}
              onClick={handleDismiss}
              aria-label="Fechar aviso"
            >
              ×
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
