import { Button, LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { CONNECT_DIALOG_IDS, type ConnectVariant } from "../mocks/connectData";
import styles from "../ConnectPage.module.css";

type CredentialsPanelProps = {
  variant: ConnectVariant;
  serverUrl: string;
  tokenValue: string;
  onServerUrlChange: (value: string) => void;
  onTokenChange: (value: string) => void;
  onOpenDialog: (dialogId: string) => void;
};

export function CredentialsPanel({
  variant,
  serverUrl,
  tokenValue,
  onServerUrlChange,
  onTokenChange,
  onOpenDialog,
}: CredentialsPanelProps) {
  return (
    <Panel className={styles.credentialsPanel}>
      <p className={styles.sectionEyebrow}>{"01  /  CREDENCIAIS"}</p>
      <h2 className={styles.sectionTitle}>Endereço e acesso</h2>

      <div className={styles.field}>
        <label className={styles.fieldLabel} htmlFor="connect-server-url">
          URL do servidor
        </label>
        <input
          id="connect-server-url"
          type="url"
          value={serverUrl}
          onChange={(event) => onServerUrlChange(event.target.value)}
          className={styles.urlInput}
        />
      </div>

      <div className={styles.field}>
        <label className={styles.fieldLabel} htmlFor="connect-api-token">
          Token de API
        </label>
        <div className={styles.tokenField}>
          <input
            id="connect-api-token"
            type="password"
            value={tokenValue}
            onChange={(event) => onTokenChange(event.target.value)}
            className={styles.tokenInput}
            aria-describedby="connect-token-helper"
            autoComplete="off"
            spellCheck={false}
          />
          <button
            type="button"
            className={styles.showTokenButton}
            onClick={() => onOpenDialog(CONNECT_DIALOG_IDS.showToken)}
          >
            Mostrar
          </button>
        </div>
      </div>

      <p id="connect-token-helper" className={styles.helperText}>
        Crie um token no servidor com apenas os escopos necessários.
      </p>

      <div className={styles.actionRow}>
        {variant === "connecting" ? (
          <Button tone="accent" disabled aria-busy="true" className={styles.connectingButton}>
            Testando…
          </Button>
        ) : (
          <LinkButton to="/connect/connecting" tone="accent">
            Testar conexão
          </LinkButton>
        )}
        <Tag tone="neutral">No servidor</Tag>
      </div>

      {variant === "connected" ? (
        <div className={styles.actionRow}>
          <LinkButton to="/overview" tone="accent">
            Ir à visão geral
          </LinkButton>
          <Tag tone="neutral">No servidor</Tag>
        </div>
      ) : null}
    </Panel>
  );
}
