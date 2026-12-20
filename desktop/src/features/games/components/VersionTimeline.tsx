import { Fragment } from "react";
import { Panel } from "../../../components/ui/Panel";
import type { GameVersionEntry } from "../mocks/catalog";
import styles from "./VersionTimeline.module.css";

type VersionTimelineProps = {
  entries: readonly GameVersionEntry[];
  onPinClick: () => void;
};

export function VersionTimeline({ entries, onPinClick }: VersionTimelineProps) {
  return (
    <Panel className={styles.panel}>
      <h2 className={styles.heading}>Histórico de versões</h2>
      {entries.map((entry) => (
        <Fragment key={entry.id}>
          <div className={styles.divider} />
          <div className={styles.entry}>
            <span className={styles.marker} aria-hidden="true">
              {entry.isLatest ? "◆" : "◇"}
            </span>
            <div className={styles.details}>
              <p className={styles.headline}>{entry.headline}</p>
              <p className={styles.hash}>{`${entry.size}   /   SHA-256  ${entry.sha256}`}</p>
              <p className={styles.note}>{entry.note}</p>
            </div>
            <span className={`${styles.pill} ${styles.verified}`}>{entry.integrityLabel}</span>
            {entry.pinState === "pinned" ? (
              <span className={`${styles.pill} ${styles.selection}`}>◆ Fixada</span>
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
        </Fragment>
      ))}
    </Panel>
  );
}
