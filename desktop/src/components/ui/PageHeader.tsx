import type { ReactNode } from "react";
import styles from "./PageHeader.module.css";

/** Cabeçalho de página (Figma "Cabeçalho da página": eyebrow mono 10px, título 32px Bold, subtítulo 13px). */
export function PageHeader({ eyebrow, title, subtitle }: { eyebrow: string; title: string; subtitle?: ReactNode }) {
  return (
    <header className={styles.header}>
      <p className={styles.eyebrow}>{eyebrow}</p>
      <h1 className={styles.title}>{title}</h1>
      {subtitle ? <p className={styles.subtitle}>{subtitle}</p> : null}
    </header>
  );
}
