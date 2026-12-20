import { Button, LinkButton } from "../../../components/ui/Button";
import { Tag } from "../../../components/ui/Tag";
import { useDialog } from "../../../app/providers/Dialogs";
import type { SetupStep } from "../mocks/steamSrmData";
import { PublishResultsTable } from "./PublishResultsTable";
import styles from "../SteamSrmPage.module.css";

/** Etapa numerada (01–07) do fluxo de configuração do Steam e SRM. */
export function SetupStepRow({ step }: { step: SetupStep }) {
  const { openDialog } = useDialog();

  return (
    <div className={styles.stepRow}>
      <span className={styles.stepNumber} aria-hidden="true">
        {step.number}
      </span>

      <div className={styles.stepBody}>
        <div className={styles.stepHeader}>
          <h2 className={styles.stepTitle}>{step.title}</h2>
          <Tag tone={step.statusTone}>{step.statusLabel}</Tag>
        </div>

        <p
          className={
            step.descriptionMono ? styles.stepDescriptionMono : styles.stepDescription
          }
        >
          {step.description}
        </p>

        {step.showPublishResults ? <PublishResultsTable /> : null}

        {step.action ? (
          <div className={styles.actionGroup}>
            {step.action.kind === "dialog" ? (
              <Button
                className={styles.actionButton}
                onClick={() => {
                  if (step.action?.kind === "dialog") {
                    openDialog(step.action.dialogId);
                  }
                }}
              >
                {step.action.label}
              </Button>
            ) : (
              <LinkButton to={step.action.to} className={styles.actionButton}>
                {step.action.label}
              </LinkButton>
            )}
            <Tag tone="neutral">{step.action.scope}</Tag>
          </div>
        ) : null}
      </div>
    </div>
  );
}
