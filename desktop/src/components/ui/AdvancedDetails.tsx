import type { ReactNode } from "react";
import styles from "./AdvancedDetails.module.css";

type AdvancedDetailsProps = {
  title?: string;
  children: ReactNode;
  defaultOpen?: boolean;
};

/** Bloco recolhido padrão para manter detalhes técnicos e opções avançadas fora do fluxo principal. */
export function AdvancedDetails({
  title = "Detalhes técnicos e opções avançadas",
  children,
  defaultOpen = false,
}: AdvancedDetailsProps) {
  return (
    <details className={styles.details} open={defaultOpen}>
      <summary className={styles.summary}>
        <span>{title}</span>
        <span className={styles.chevron} aria-hidden="true">
          ▸
        </span>
      </summary>
      <div className={styles.body}>{children}</div>
    </details>
  );
}
