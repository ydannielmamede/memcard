import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { shouldAnimateExit } from "../../styles/motion";
import { ActionIcon } from "./ActionIcon";
import styles from "./AdvancedDetails.module.css";

type AdvancedDetailsProps = {
  title?: string;
  children: ReactNode;
  defaultOpen?: boolean;
};

/** Bloco recolhido padrão com animação fluida de expandir/recolher (preserva <details>). */
export function AdvancedDetails({
  title = "Detalhes técnicos e opções avançadas",
  children,
  defaultOpen = false,
}: AdvancedDetailsProps) {
  const [domOpen, setDomOpen] = useState(defaultOpen);
  const [expanded, setExpanded] = useState(defaultOpen);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleSummaryClick = (event: MouseEvent<HTMLElement>) => {
    event.preventDefault();
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    if (!expanded) {
      setDomOpen(true);
      if (shouldAnimateExit()) {
        window.requestAnimationFrame(() => setExpanded(true));
      } else {
        setExpanded(true);
      }
    } else {
      setExpanded(false);
      if (shouldAnimateExit()) {
        timerRef.current = window.setTimeout(() => {
          setDomOpen(false);
          timerRef.current = null;
        }, 240);
      } else {
        setDomOpen(false);
      }
    }
  };

  return (
    <details
      className={styles.details}
      open={domOpen}
      data-expanded={expanded ? "true" : "false"}
    >
      <summary className={styles.summary} onClick={handleSummaryClick}>
        <span>{title}</span>
        <span className={styles.chevron} aria-hidden="true">
          <ActionIcon name="chevron-right" size={14} />
        </span>
      </summary>
      <div className={styles.collapseGrid}>
        <div className={styles.collapseInner}>
          <div className={styles.body}>{children}</div>
        </div>
      </div>
    </details>
  );
}
