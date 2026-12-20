import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { CONNECT_DIALOG_IDS } from "../mocks/connectData";
import styles from "../ConnectPage.module.css";

type SecretStoragePanelProps = {
  onOpenDialog: (dialogId: string) => void;
};

export function SecretStoragePanel({ onOpenDialog }: SecretStoragePanelProps) {
  return (
    <Panel className={styles.vaultPanel}>
      <h2 className={styles.vaultTitle}>Armazenamento de segredos</h2>
      <div className={styles.statusTagRow}>
        <Tag tone="success">✓ Cofre do sistema encontrado</Tag>
      </div>
      <p className={styles.vaultDescription}>
        O token é salvo no cofre do Linux. Sem um cofre disponível, use um armazenamento local
        protegido por senha mestra.
      </p>
      <div className={styles.actionRow}>
        <Button onClick={() => onOpenDialog(CONNECT_DIALOG_IDS.vaultFallback)}>
          Ver opção com senha mestra
        </Button>
        <Tag tone="neutral">No PC local</Tag>
      </div>
    </Panel>
  );
}
