import { Panel } from "../../../components/ui/Panel";
import { SPACE_TYPES_ROWS, SPACE_TYPES_TITLE } from "../mocks/storageData";
import styles from "../StoragePage.module.css";

export function SpaceTypesPanel() {
  return (
    <Panel className={styles.spacePanel}>
      <h2 className={styles.sectionTitle}>{SPACE_TYPES_TITLE}</h2>
      {SPACE_TYPES_ROWS.map((item) => (
        <div key={item.id} className={styles.spaceRow}>
          <p className={styles.spaceLabel}>{item.label}</p>
          <p className={styles.spaceDescription}>{item.description}</p>
        </div>
      ))}
    </Panel>
  );
}
