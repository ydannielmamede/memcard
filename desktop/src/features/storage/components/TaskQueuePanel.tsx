import { Fragment } from "react";
import { Panel } from "../../../components/ui/Panel";
import {
  SNAPSHOT_PROGRESS_PERCENT,
  TASK_QUEUE_COLUMNS,
  TASK_QUEUE_HEADER,
  TASK_QUEUE_ROWS,
} from "../mocks/storageData";
import styles from "../StoragePage.module.css";

export function TaskQueuePanel() {
  return (
    <Panel>
      <div className={styles.sectionHeader}>
        <h2 className={styles.sectionTitle}>{TASK_QUEUE_HEADER.title}</h2>
        <p className={styles.sectionSubtitle}>{TASK_QUEUE_HEADER.subtitle}</p>
      </div>

      <div className={styles.table} role="table" aria-label={TASK_QUEUE_HEADER.title}>
        <div className={styles.tableHeader} role="row">
          {TASK_QUEUE_COLUMNS.map((col) => (
            <span key={col} className={styles.cell} role="columnheader">
              {col}
            </span>
          ))}
        </div>

        {TASK_QUEUE_ROWS.map((task) => (
          <Fragment key={task.id}>
            <div className={styles.divider} aria-hidden="true" />
            <div className={styles.tableRow} role="row">
              <span className={styles.cell} role="cell">
                {task.name}
              </span>
              <span className={`${styles.cell} ${styles[`status_${task.tone}`]}`} role="cell">
                {task.statusLabel}
              </span>
              <span className={styles.cell} role="cell">
                {task.detail}
              </span>
            </div>
          </Fragment>
        ))}
      </div>

      <div
        className={styles.progressTrack}
        role="progressbar"
        aria-label="Progresso do snapshot do catálogo"
        aria-valuenow={SNAPSHOT_PROGRESS_PERCENT}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className={styles.progressFill} style={{ width: `${SNAPSHOT_PROGRESS_PERCENT}%` }} />
      </div>
    </Panel>
  );
}
