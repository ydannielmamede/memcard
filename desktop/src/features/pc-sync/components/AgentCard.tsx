import { Button } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { useDialog } from "../../../app/providers/Dialogs";
import { AGENT_ACTIONS, AURORA_AGENT } from "../mocks/pcSyncData";
import styles from "../PcSyncPage.module.css";

/** Card do agente local Aurora com status de atualização e ações de manutenção. */
export function AgentCard() {
  const { openDialog } = useDialog();

  return (
    <Panel className={styles.agentPanel}>
      <div className={styles.agentHeader}>
        <div className={styles.agentIdentity}>
          <h2 className={styles.sectionTitle}>{AURORA_AGENT.title}</h2>
          <p className={styles.sectionDescription}>{AURORA_AGENT.meta}</p>
        </div>
        <Tag tone="warning">{AURORA_AGENT.statusBadge}</Tag>
      </div>

      <div className={styles.agentActions}>
        {AGENT_ACTIONS.map((action) => (
          <div key={action.id} className={styles.actionGroup}>
            <Button
              tone={action.tone}
              className={styles.actionButton}
              onClick={() => openDialog(action.dialogId)}
            >
              {action.label}
            </Button>
            <Tag tone="neutral">{action.scope}</Tag>
          </div>
        ))}
      </div>
    </Panel>
  );
}
