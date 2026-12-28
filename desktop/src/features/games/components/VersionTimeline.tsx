import type { GameVersionEntry } from "../mocks/catalog";
import styles from "./VersionTimeline.module.css";

type VersionTimelineProps = {
  entries: readonly GameVersionEntry[];
  onPinClick: () => void;
};

export function VersionTimeline({ entries, onPinClick }: VersionTimelineProps) {
  return (
    <section className={styles.section}>
      <h2 className={styles.heading}>Histórico de versões</h2>
      <div className={styles.list}>
        {entries.map((entry, idx) => {
          const isPinned = entry.pinState === "pinned";
          return (
            <div
              key={entry.id}
              style={{ animationDelay: `${Math.min(idx, 8) * 35}ms` }}
              className={[
                styles.entry,
                entry.isLatest ? styles.entryLatest : "",
                !entry.isLatest && isPinned ? styles.entryPinned : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <div className={styles.details}>
                <div className={styles.headlineRow}>
                  <p className={styles.headline}>{entry.headline}</p>
                  {entry.isLatest ? (
                    <span className={`${styles.pill} ${styles.verified}`}>Atual no servidor</span>
                  ) : null}
                </div>
                <p className={styles.hash}>{`${entry.size} · SHA-256 ${entry.sha256}`}</p>
                {entry.note ? <p className={styles.note}>{entry.note}</p> : null}
              </div>
              <span className={`${styles.pill} ${styles.verified}`}>{entry.integrityLabel}</span>
              {isPinned ? (
                <span className={`${styles.pill} ${styles.pinned}`}>◆ Fixada</span>
              ) : entry.pinState === "can-pin" ? (
                <button
                  type="button"
                  className={`${styles.pill} ${styles.selection}`}
                  onClick={onPinClick}
                >
                  ◇ Fixar
                </button>
              ) : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}
