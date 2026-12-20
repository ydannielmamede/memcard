import { Fragment } from "react";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import {
  CONNECTION_DIAGNOSTIC_ROWS,
  SAMPLE_ERROR_TRIGGERS,
  type ConnectVariant,
} from "../mocks/connectData";
import styles from "../ConnectPage.module.css";

type DiagnosticsPanelProps = {
  variant: ConnectVariant;
  onOpenDialog: (dialogId: string) => void;
};

export function DiagnosticsPanel({ variant, onOpenDialog }: DiagnosticsPanelProps) {
  return (
    <Panel className={styles.diagnosticsPanel}>
      <p className={styles.sectionEyebrow}>{"02  /  DIAGNÓSTICO"}</p>
      <h2 className={styles.sectionTitle}>Resultado do teste</h2>

      {variant === "default" ? (
        <p className={styles.diagnosticStatus}>
          ○ Nenhum teste executado. Use Testar conexão para verificar o acesso.
        </p>
      ) : null}

      {variant === "connecting" ? (
        <p className={styles.diagnosticStatus} role="status" aria-live="polite">
          ◌ Verificando HTTPS, versão da API e escopos…
        </p>
      ) : null}

      {variant === "connected" ? (
        <>
          <div className={styles.statusTagRow}>
            <Tag tone="success">✓ HTTPS válido</Tag>
          </div>
          {CONNECTION_DIAGNOSTIC_ROWS.map((row) => (
            <Fragment key={row.id}>
              <div className={styles.divider} />
              <div className={styles.diagnosticRow}>
                <span className={styles.diagnosticLabel}>{row.label}</span>
                <span className={styles.diagnosticValue}>{row.value}</span>
              </div>
            </Fragment>
          ))}
        </>
      ) : null}

      <div className={styles.sampleStates}>
        {SAMPLE_ERROR_TRIGGERS.map((trigger) => (
          <button
            key={trigger.id}
            type="button"
            className={styles.warningPill}
            onClick={() => onOpenDialog(trigger.dialogId)}
          >
            {trigger.label}
          </button>
        ))}
      </div>
    </Panel>
  );
}
