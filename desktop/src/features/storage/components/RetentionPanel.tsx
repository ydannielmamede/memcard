import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { RETENTION_POLICY } from "../mocks/storageData";
import styles from "../StoragePage.module.css";

export function RetentionPanel({ onOpenDialog }: { onOpenDialog: (id: string) => void }) {
  return (
    <Panel className={styles.retentionPanel}>
      <div className={styles.sectionHeader}>
        <h2 className={styles.sectionTitle}>{RETENTION_POLICY.title}</h2>
        <p className={styles.sectionSubtitle}>{RETENTION_POLICY.subtitle}</p>
      </div>

      <div className={styles.estimateRow}>
        <p className={styles.estimateValue}>{RETENTION_POLICY.estimateValue}</p>
        <p className={styles.estimateDescription}>{RETENTION_POLICY.estimateDescription}</p>
      </div>

      <div className={styles.actionsRow}>
        <div className={styles.actionGroup}>
          <Button
            className={styles.compactAction}
            onClick={() => onOpenDialog(RETENTION_POLICY.simulateDialogId)}
          >
            {RETENTION_POLICY.simulateLabel}
          </Button>
          <Tag tone="neutral">{RETENTION_POLICY.scopeLabel}</Tag>
        </div>

        <div className={styles.actionGroup}>
          <Button
            tone="accent"
            className={styles.compactAction}
            onClick={() => onOpenDialog(RETENTION_POLICY.cleanDialogId)}
          >
            {RETENTION_POLICY.cleanLabel}
          </Button>
          <Tag tone="neutral">{RETENTION_POLICY.scopeLabel}</Tag>
        </div>
      </div>
    </Panel>
  );
}
