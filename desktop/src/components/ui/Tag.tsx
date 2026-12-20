import type { ReactNode } from "react";
import styles from "./Tag.module.css";

export type TagTone = "neutral" | "success" | "warning" | "panel" | "selection";

/** Etiqueta (Figma: "No servidor", "✓ Conectado" etc. — 11px SemiBold, raio 6). */
export function Tag({ tone = "neutral", children }: { tone?: TagTone; children: ReactNode }) {
  return <span className={`${styles.tag} ${styles[tone]}`}>{children}</span>;
}
