import { useDialog } from "../../../app/providers/Dialogs";
import { Button } from "../../../components/ui/Button";
import { Tag } from "../../../components/ui/Tag";
import { SCANNER_ALERT } from "../mocks/overviewData";
import styles from "../OverviewPage.module.css";

export function ScannerAlertBanner({ dialogId }: { dialogId: string }) {
  const { openDialog } = useDialog();
  return (
    <section className={styles.scannerAlert} aria-label="Aviso do scanner">
      <div className={styles.scannerAlertCopy}>
        <p className={styles.scannerAlertTitle}>{SCANNER_ALERT.title}</p>
        <p className={styles.scannerAlertBody}>{SCANNER_ALERT.body}</p>
      </div>
      <Button tone="warning" onClick={() => openDialog(dialogId)}>
        {SCANNER_ALERT.actionLabel}
      </Button>
      <Tag tone="warning">{SCANNER_ALERT.scopeLabel}</Tag>
    </section>
  );
}
