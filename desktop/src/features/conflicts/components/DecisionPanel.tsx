import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { CONFLICTS_DIALOG_IDS, type ConflictsVariant } from "../mocks/conflictsData";
import styles from "../ConflictsPage.module.css";

type DecisionPanelProps = {
  variant: ConflictsVariant;
  onOpenDialog: (dialogId: string) => void;
};

export function DecisionPanel({ variant, onOpenDialog }: DecisionPanelProps) {
  const isBlocked = variant === "restore-blocked";

  return (
    <Panel className={styles.decisionPanel}>
      <div className={styles.decisionRow}>
        <p className={styles.decisionDescription}>
          Grava uma cópia isolada, sem substituir o save ativo.
        </p>
        <div className={styles.decisionActions}>
          <Button onClick={() => onOpenDialog(CONFLICTS_DIALOG_IDS.download)}>
            Baixar para testar
          </Button>
          <Tag tone="neutral">No PC local</Tag>
        </div>
      </div>

      <div className={styles.divider} />

      <div className={styles.decisionRow}>
        <p className={styles.decisionDescription}>
          Registra a decisão; não modifica nenhum save.
        </p>
        <div className={styles.decisionActions}>
          <Button onClick={() => onOpenDialog(CONFLICTS_DIALOG_IDS.resolve)}>
            Marcar como resolvido
          </Button>
          <Tag tone="neutral">No servidor</Tag>
        </div>
      </div>

      <div className={styles.divider} />

      <div className={styles.decisionRow}>
        <p className={styles.decisionDescription}>
          Substitui o save ativo somente após revisão e confirmação.
        </p>
        <div className={styles.decisionActions}>
          {isBlocked ? (
            <button
              type="button"
              className={styles.blockedRestoreButton}
              aria-disabled="true"
              onClick={() => onOpenDialog(CONFLICTS_DIALOG_IDS.restoreBlocked)}
            >
              ⛨ Restaurar
            </button>
          ) : (
            <Button tone="accent" onClick={() => onOpenDialog(CONFLICTS_DIALOG_IDS.restore)}>
              Restaurar
            </Button>
          )}
          <Tag tone="neutral">No servidor</Tag>
        </div>
      </div>
    </Panel>
  );
}
