import type { ReactNode } from "react";
import styles from "./MetricCard.module.css";

export type MetricTone = "default" | "success" | "danger" | "accent";

/** KPI card do Design System Obsidian + Electric Lime. */
export function MetricCard({
  label,
  value,
  tone = "default",
  hint,
}: {
  label: string;
  value: ReactNode;
  tone?: MetricTone;
  hint?: ReactNode;
}) {
  return (
    <div className={[styles.card, tone !== "default" ? styles[tone] : ""].filter(Boolean).join(" ")}>
      <span className={styles.label}>{label}</span>
      <span className={styles.value}>{value}</span>
      {hint ? <span className={styles.hint}>{hint}</span> : null}
    </div>
  );
}
