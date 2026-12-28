import type { ReactNode } from "react";
import { usePresence } from "../../styles/motion";
import styles from "./Collapsible.module.css";

export type CollapsibleProps = {
  open: boolean;
  children: ReactNode;
  className?: string;
  contentClassName?: string;
  unmountWhenClosed?: boolean;
};

/**
 * Container expansível fluido usando grid-template-rows (0fr -> 1fr) + opacidade.
 * Não mede height em JavaScript e funciona bem com conteúdo dinâmico.
 */
export function Collapsible({
  open,
  children,
  className,
  contentClassName,
  unmountWhenClosed = false,
}: CollapsibleProps) {
  const presence = usePresence(open, 220);

  if (unmountWhenClosed && !presence.mounted) {
    return null;
  }

  return (
    <div
      className={[styles.root, className].filter(Boolean).join(" ")}
      data-open={open ? "true" : "false"}
      aria-hidden={!open}
    >
      <div className={styles.inner}>
        <div className={[styles.content, contentClassName].filter(Boolean).join(" ")}>
          {children}
        </div>
      </div>
    </div>
  );
}
