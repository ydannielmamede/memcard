import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import {
  KNOWN_DEVICES,
  KNOWN_DEVICES_TITLE,
  PREFERENCES_DIALOG_ID,
  PREFERENCES_PANEL,
  READ_ONLY_PERMISSION_DIALOG_ID,
} from "../mocks/settingsData";
import styles from "../SettingsPage.module.css";

export function DevicesPrefsRow({
  isReadOnly,
  onOpenDialog,
}: {
  isReadOnly: boolean;
  onOpenDialog: (id: string) => void;
}) {
  const targetDialogId = isReadOnly ? READ_ONLY_PERMISSION_DIALOG_ID : PREFERENCES_DIALOG_ID;

  return (
    <div className={styles.splitRow}>
      <Panel className={styles.splitCard}>
        <h2 className={styles.sectionTitle}>{KNOWN_DEVICES_TITLE}</h2>
        {KNOWN_DEVICES.map((device) => (
          <p key={device} className={styles.sectionSubtitle}>
            {device}
          </p>
        ))}
      </Panel>

      <Panel className={styles.splitCard}>
        <h2 className={styles.sectionTitle}>{PREFERENCES_PANEL.title}</h2>
        {PREFERENCES_PANEL.lines.map((line) => (
          <p key={line} className={styles.sectionSubtitle}>
            {line}
          </p>
        ))}
        <div className={styles.actionGroup}>
          <Button
            className={isReadOnly ? styles.restrictedAction : styles.compactAction}
            aria-disabled={isReadOnly ? "true" : undefined}
            aria-label={
              isReadOnly ? "Revisar preferências (requer Administrador)" : undefined
            }
            onClick={() => onOpenDialog(targetDialogId)}
          >
            {isReadOnly ? PREFERENCES_PANEL.readOnlyActionLabel : PREFERENCES_PANEL.actionLabel}
          </Button>
          <Tag tone="neutral">{PREFERENCES_PANEL.scopeLabel}</Tag>
        </div>
      </Panel>
    </div>
  );
}
