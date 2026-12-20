import { useDialog } from "../../app/providers/Dialogs";
import { PageHeader } from "../../components/ui/PageHeader";
import { RetentionPanel } from "./components/RetentionPanel";
import { SpaceTypesPanel } from "./components/SpaceTypesPanel";
import { TaskQueuePanel } from "./components/TaskQueuePanel";
import styles from "./StoragePage.module.css";

/**
 * Armazenamento e tarefas. Frame Figma: 2:628.
 */
export function StoragePage(_props: { variant?: string }) {
  const { openDialog } = useDialog();

  return (
    <>
      <PageHeader
        eyebrow="DADOS DO SERVIDOR"
        title="Armazenamento e tarefas"
        subtitle="Acompanhe a fila e simule políticas de retenção antes de aplicá-las."
      />
      <div className={styles.content}>
        <TaskQueuePanel />
        <RetentionPanel onOpenDialog={openDialog} />
        <SpaceTypesPanel />
      </div>
    </>
  );
}
