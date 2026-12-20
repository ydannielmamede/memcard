import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { CONFLICT_INBOX_ITEMS, INBOX_BADGE_LABEL } from "../mocks/conflictsData";
import styles from "../ConflictsPage.module.css";

type ConflictInboxProps = {
  onOpenDialog: (dialogId: string) => void;
};

export function ConflictInbox({ onOpenDialog }: ConflictInboxProps) {
  return (
    <Panel className={styles.inboxPanel}>
      <h2 className={styles.inboxTitle}>Caixa de entrada</h2>
      <div className={styles.tagRow}>
        <Tag tone="warning">{INBOX_BADGE_LABEL}</Tag>
      </div>
      {CONFLICT_INBOX_ITEMS.map((item) =>
        item.active ? (
          <div key={item.id} className={`${styles.inboxItem} ${styles.inboxItemActive}`}>
            <span className={styles.inboxItemTitle}>{item.game}</span>
            <span className={styles.inboxItemSummary}>{item.summary}</span>
          </div>
        ) : (
          <button
            key={item.id}
            type="button"
            className={styles.inboxItem}
            onClick={() => item.dialogId && onOpenDialog(item.dialogId)}
          >
            <span className={styles.inboxItemTitle}>{item.game}</span>
            <span className={styles.inboxItemSummary}>{item.summary}</span>
          </button>
        ),
      )}
    </Panel>
  );
}
