import type { ReactNode } from "react";
import styles from "./Tag.module.css";

export type TagTone =
  | "neutral"
  | "success"
  | "warning"
  | "error"
  | "info"
  | "pinned"
  | "panel"
  | "selection";

/** Etiqueta semântica em pílula com suporte opcional a indicador circular. */
export function Tag({
  tone = "neutral",
  dot = false,
  children,
}: {
  tone?: TagTone;
  dot?: boolean;
  children: ReactNode;
}) {
  return (
    <span className={`${styles.tag} ${styles[tone]}`}>
      {dot ? <span className={styles.dot} aria-hidden="true" /> : null}
      {children}
    </span>
  );
}
