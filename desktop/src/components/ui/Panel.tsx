import type { ReactNode } from "react";
import styles from "./Panel.module.css";

export type PanelTone = "default" | "accent" | "success" | "warning" | "error" | "info";

/** Painel (surface/panel, borda sutil, sombra leve e destaque opcional por cor semântica). */
export function Panel({
  children,
  className,
  tone = "default",
}: {
  children: ReactNode;
  className?: string;
  tone?: PanelTone;
}) {
  const toneClass = tone !== "default" ? styles[tone] : undefined;
  return (
    <section className={[styles.panel, toneClass, className].filter(Boolean).join(" ")}>
      {children}
    </section>
  );
}
