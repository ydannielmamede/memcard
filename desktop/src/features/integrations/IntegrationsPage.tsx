import { Fragment } from "react";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import {
  INTEGRATIONS_PANEL_SUBTITLE,
  INTEGRATIONS_PANEL_TITLE,
  INTEGRATIONS_ROWS,
} from "./mocks/integrationsData";
import styles from "./IntegrationsPage.module.css";

/**
 * Outras integrações. Frame Figma: 2:549.
 */
export function IntegrationsPage(_props: { variant?: string }) {
  const { openDialog } = useDialog();

  return (
    <>
      <PageHeader
        eyebrow="INTEGRAÇÕES"
        title="Outras integrações"
        subtitle="Gerencie conexões opcionais com seus dispositivos e serviços."
      />
      <Panel className={styles.panel}>
        <h2 className={styles.panelTitle}>{INTEGRATIONS_PANEL_TITLE}</h2>
        <p className={styles.panelSubtitle}>{INTEGRATIONS_PANEL_SUBTITLE}</p>
        {INTEGRATIONS_ROWS.map((row) => {
          const { action } = row;
          return (
            <Fragment key={row.id}>
              <div className={styles.divider} aria-hidden="true" />
              <div className={styles.row}>
                <div className={styles.rowInfo}>
                  <h3 className={styles.rowTitle}>{row.name}</h3>
                  <p className={styles.rowDescription}>{row.description}</p>
                </div>
                <Tag tone="success">{row.statusLabel}</Tag>
                {action.kind === "link" ? (
                  <LinkButton to={action.to} className={styles.selectionAction}>
                    {row.actionLabel}
                  </LinkButton>
                ) : (
                  <Button
                    className={styles.selectionAction}
                    onClick={() => openDialog(action.id)}
                  >
                    {row.actionLabel}
                  </Button>
                )}
                <Tag tone="neutral">{row.scopeLabel}</Tag>
              </div>
            </Fragment>
          );
        })}
      </Panel>
    </>
  );
}
