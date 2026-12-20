import { Fragment } from "react";
import { Panel } from "../../../components/ui/Panel";
import {
  ACTION_HISTORY_COLUMNS,
  ACTION_HISTORY_ROWS,
  ACTION_HISTORY_TITLE,
} from "../mocks/settingsData";
import styles from "../SettingsPage.module.css";

export function ActionHistoryPanel() {
  return (
    <Panel>
      <h2 className={styles.sectionTitle}>{ACTION_HISTORY_TITLE}</h2>
      <div className={styles.table} role="table" aria-label={ACTION_HISTORY_TITLE}>
        <div className={styles.tableHeader} role="row">
          {ACTION_HISTORY_COLUMNS.map((col) => (
            <span key={col} className={styles.cell} role="columnheader">
              {col}
            </span>
          ))}
        </div>
        {ACTION_HISTORY_ROWS.map((entry) => (
          <Fragment key={entry.id}>
            <div className={styles.divider} aria-hidden="true" />
            <div className={styles.tableRow} role="row">
              <span className={styles.cell} role="cell">
                {entry.when}
              </span>
              <span className={styles.cell} role="cell">
                {entry.actor}
              </span>
              <span className={styles.cell} role="cell">
                {entry.action}
              </span>
            </div>
          </Fragment>
        ))}
      </div>
    </Panel>
  );
}
