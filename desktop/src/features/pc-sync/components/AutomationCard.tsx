import { Fragment } from "react";
import toggleDotIcon from "../../../assets/pc-sync/toggle-dot.svg";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { useDialog } from "../../../app/providers/Dialogs";
import { AUTOMATION_ITEMS } from "../mocks/pcSyncData";
import styles from "../PcSyncPage.module.css";

/** Painel de autorizações independentes de automação local (todas iniciam desligadas). */
export function AutomationCard() {
  const { openDialog } = useDialog();

  return (
    <Panel className={styles.listPanel}>
      <div className={styles.automationHeader}>
        <h2 className={styles.sectionTitle}>Automação</h2>
        <p className={styles.sectionDescription}>
          Tudo começa desligado. Revogar interrompe apenas a automação escolhida.
        </p>
      </div>

      {AUTOMATION_ITEMS.map((item) => (
        <Fragment key={item.id}>
          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.automationRow}>
            <div className={styles.automationCopy}>
              <h3 className={styles.sectionTitle}>{item.title}</h3>
              <p className={styles.sectionDescription}>{item.description}</p>
            </div>

            <button
              type="button"
              className={styles.togglePill}
              aria-pressed={false}
              aria-label={`${item.title}: Desligado`}
              onClick={() => openDialog(item.toggleDialogId)}
            >
              <img
                src={toggleDotIcon}
                alt=""
                width={12}
                height={12}
                className={styles.toggleDot}
              />
              <span>Desligado</span>
            </button>

            <button
              type="button"
              className={styles.revokeButton}
              aria-label={`Revogar ${item.title}`}
              onClick={() => openDialog(item.revokeDialogId)}
            >
              Revogar
            </button>

            <Tag tone="neutral">{item.scope}</Tag>
          </div>
        </Fragment>
      ))}
    </Panel>
  );
}
