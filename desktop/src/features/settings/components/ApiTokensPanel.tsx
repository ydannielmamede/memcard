import { Fragment } from "react";
import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import {
  API_TOKENS,
  API_TOKENS_HEADER,
  READ_ONLY_PERMISSION_DIALOG_ID,
  REVOKE_TOKEN_DIALOG_ID,
} from "../mocks/settingsData";
import styles from "../SettingsPage.module.css";

export function ApiTokensPanel({
  isReadOnly,
  onOpenDialog,
}: {
  isReadOnly: boolean;
  onOpenDialog: (id: string) => void;
}) {
  const targetDialogId = isReadOnly ? READ_ONLY_PERMISSION_DIALOG_ID : REVOKE_TOKEN_DIALOG_ID;

  return (
    <Panel className={styles.tokensPanel}>
      <div className={styles.sectionHeader}>
        <h2 className={styles.sectionTitle}>{API_TOKENS_HEADER.title}</h2>
        <p className={styles.sectionSubtitle}>{API_TOKENS_HEADER.subtitle}</p>
      </div>

      {API_TOKENS.map((token) => (
        <Fragment key={token.id}>
          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.sectionTitle}>{token.name}</h3>
              <p className={styles.tokenMetadata}>{token.metadata}</p>
            </div>
            <div className={styles.actionGroup}>
              <Button
                className={isReadOnly ? styles.restrictedAction : styles.compactAction}
                aria-disabled={isReadOnly ? "true" : undefined}
                aria-label={
                  isReadOnly
                    ? `Revogar ${token.name} (requer Administrador)`
                    : `Revogar ${token.name}`
                }
                onClick={() => onOpenDialog(targetDialogId)}
              >
                {isReadOnly ? "⛨ Revogar" : "Revogar"}
              </Button>
              <Tag tone="neutral">No servidor</Tag>
            </div>
          </div>
        </Fragment>
      ))}
    </Panel>
  );
}
