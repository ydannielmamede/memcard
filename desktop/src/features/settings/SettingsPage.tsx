import { useDialog } from "../../app/providers/Dialogs";
import { PageHeader } from "../../components/ui/PageHeader";
import { ActionHistoryPanel } from "./components/ActionHistoryPanel";
import { ApiTokensPanel } from "./components/ApiTokensPanel";
import { DevicesPrefsRow } from "./components/DevicesPrefsRow";
import { SessionRolePanel } from "./components/SessionRolePanel";
import { READ_ONLY_ALERT, resolveSettingsVariant } from "./mocks/settingsData";
import styles from "./SettingsPage.module.css";

/**
 * Configurações e segurança. Frames Figma: 2:707 (default), 2:2478 (read-only).
 */
export function SettingsPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveSettingsVariant(rawVariant);
  const isReadOnly = variant === "read-only";
  const { openDialog } = useDialog();

  return (
    <>
      <PageHeader
        eyebrow="PREFERÊNCIAS DO SERVIDOR"
        title="Configurações e segurança"
        subtitle="Gerencie o acesso, as preferências e o histórico de ações."
      />
      <div className={styles.content}>
        {isReadOnly ? (
          <section className={styles.alertBanner} role="alert">
            <h2 className={styles.alertTitle}>{READ_ONLY_ALERT.title}</h2>
            <p className={styles.alertText}>{READ_ONLY_ALERT.description}</p>
          </section>
        ) : null}

        <SessionRolePanel variant={variant} />
        <ApiTokensPanel isReadOnly={isReadOnly} onOpenDialog={openDialog} />
        <DevicesPrefsRow isReadOnly={isReadOnly} onOpenDialog={openDialog} />
        <ActionHistoryPanel />
      </div>
    </>
  );
}
