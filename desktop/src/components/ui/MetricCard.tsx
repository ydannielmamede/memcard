import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import styles from "./MetricCard.module.css";

export type MetricTone = "default" | "success" | "danger" | "accent";

/** KPI card do Design System Obsidian + Electric Lime (opcionalmente clicável). */
export function MetricCard({
  label,
  value,
  tone = "default",
  hint,
  to,
}: {
  label: string;
  value: ReactNode;
  tone?: MetricTone;
  hint?: ReactNode;
  to?: string;
}) {
  const cls = [styles.card, tone !== "default" ? styles[tone] : "", to ? styles.clickable : ""]
    .filter(Boolean)
    .join(" ");

  const inner = (
    <>
      <span className={styles.headerRow}>
        <span className={styles.label}>{label}</span>
        {to ? (
          <span className={styles.arrow} aria-hidden="true">
            →
          </span>
        ) : null}
      </span>
      <span className={styles.value}>{value}</span>
      {hint ? <span className={styles.hint}>{hint}</span> : null}
    </>
  );

  if (to) {
    return (
      <Link to={to} className={cls}>
        {inner}
      </Link>
    );
  }
  return <div className={cls}>{inner}</div>;
}
