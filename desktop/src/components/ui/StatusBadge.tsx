import styles from "./StatusBadge.module.css";

export type StatusTone = "success" | "warning" | "info" | "danger" | "neutral";

function StatusGlyph({ tone }: { tone: StatusTone }) {
  switch (tone) {
    case "success":
      return (
        <svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M3.5 8.5 6.5 11.5 12.5 4.5"
            stroke="currentColor"
            strokeWidth="2.1"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "warning":
      return (
        <svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M8 3.2v5.4M8 11.8v.2"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
        </svg>
      );
    case "info":
      return (
        <svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <circle cx="8" cy="8" r="5.2" stroke="currentColor" strokeWidth="1.7" />
          <path
            d="M8 7.4v3.4M8 5.1v.2"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          />
        </svg>
      );
    case "danger":
      return (
        <svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M4.5 4.5l7 7M11.5 4.5l-7 7"
            stroke="currentColor"
            strokeWidth="2.1"
            strokeLinecap="round"
          />
        </svg>
      );
    default:
      return (
        <svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <circle cx="8" cy="8" r="4.5" stroke="currentColor" strokeWidth="1.8" />
        </svg>
      );
  }
}

export type StatusBadgeProps = {
  tone: StatusTone;
  label: string;
  title?: string;
  className?: string;
};

/**
 * Vocabulário único de status (cor + ícone + texto).
 * Regra global: posicionar sempre à esquerda junto ao título (nunca colado aos botões à direita).
 */
export function StatusBadge({ tone, label, title, className }: StatusBadgeProps) {
  return (
    <span
      className={[styles.badge, styles[tone], className].filter(Boolean).join(" ")}
      title={title}
    >
      <span className={styles.icon}>
        <StatusGlyph tone={tone} />
      </span>
      <span>{label}</span>
    </span>
  );
}
