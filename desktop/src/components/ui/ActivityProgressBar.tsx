import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import styles from "./ActivityProgressBar.module.css";

export type ActivityProgressBarProps = {
  active?: boolean;
  progressPct?: number | null;
  label?: string | null;
};

/**
 * Barra superior animada de atividade para sincronizações, verificações e conexões.
 * Quando usada sem props, observa automaticamente `activeProgress` e `connectionState`.
 */
export function ActivityProgressBar({
  active: activeProp,
  progressPct: progressProp,
  label: labelProp,
}: ActivityProgressBarProps) {
  const backend = useBackend();
  const { activeProgress: progress } = useOperationProgress();
  const isBackendBusy =
    Boolean(
      progress &&
        progress.status !== "completed" &&
        progress.status !== "failed" &&
        progress.status !== "cancelled",
    ) || backend.connectionState === "connecting";

  const active = activeProp ?? isBackendBusy;
  if (!active) return null;

  const pct =
    progressProp !== undefined
      ? progressProp
      : progress && progress.progressPct !== null && progress.progressPct > 0 && progress.progressPct < 100
        ? progress.progressPct
        : null;

  const label =
    labelProp ??
    (progress
      ? [progress.stage, progress.message].filter(Boolean).join(" — ")
      : "Conectando ao servidor MemCard…");

  return (
    <div className={styles.wrapper} role="progressbar" aria-label={label} aria-valuenow={pct ?? undefined} aria-valuemin={0} aria-valuemax={100}>
      <div className={styles.track}>
        {pct !== null ? (
          <div className={styles.fill} style={{ width: `${Math.min(100, Math.max(4, pct))}%` }} />
        ) : (
          <div className={styles.indeterminate} />
        )}
      </div>
      {label ? (
        <div className={styles.caption}>
          <span className={styles.dot} aria-hidden="true" />
          <span className={styles.text}>{label}</span>
        </div>
      ) : null}
    </div>
  );
}
