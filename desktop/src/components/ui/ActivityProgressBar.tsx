import { useRef } from "react";
import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import { usePresence } from "../../styles/motion";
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
  const presence = usePresence(active, 180);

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

  const lastSnapshotRef = useRef<{ pct: number | null; label: string }>({ pct, label });
  if (active) {
    lastSnapshotRef.current = { pct, label };
  }
  const shown = active ? { pct, label } : lastSnapshotRef.current;

  if (!presence.mounted) return null;

  return (
    <div
      className={[styles.wrapper, presence.state === "exiting" ? styles.exiting : ""]
        .filter(Boolean)
        .join(" ")}
      role="progressbar"
      aria-label={shown.label}
      aria-valuenow={shown.pct ?? undefined}
      aria-valuemin={0}
      aria-valuemax={100}
      onAnimationEnd={presence.onAnimationEnd}
    >
      <div className={styles.track}>
        {shown.pct !== null ? (
          <div className={styles.fill} style={{ width: `${Math.min(100, Math.max(4, shown.pct))}%` }} />
        ) : (
          <div className={styles.indeterminate} />
        )}
      </div>
      {shown.label ? (
        <div className={styles.caption}>
          <span className={styles.dot} aria-hidden="true" />
          <span className={styles.text}>{shown.label}</span>
        </div>
      ) : null}
    </div>
  );
}
