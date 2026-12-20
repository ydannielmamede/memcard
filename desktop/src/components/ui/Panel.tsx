import type { ReactNode } from "react";
import styles from "./Panel.module.css";

/** Painel (Figma: surface/panel, borda border/default, raio 10, padding 16). */
export function Panel({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={[styles.panel, className].filter(Boolean).join(" ")}>{children}</section>;
}
