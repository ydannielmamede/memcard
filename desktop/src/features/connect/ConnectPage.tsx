import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useDialog } from "../../app/providers/Dialogs";
import { PageHeader } from "../../components/ui/PageHeader";
import { CredentialsPanel } from "./components/CredentialsPanel";
import { DiagnosticsPanel } from "./components/DiagnosticsPanel";
import { SecretStoragePanel } from "./components/SecretStoragePanel";
import { CONNECT_DEFAULTS, resolveConnectVariant } from "./mocks/connectData";
import styles from "./ConnectPage.module.css";

/**
 * Conectar ao MemCard. Frames Figma: 2:154 (default), 2:4837 (connected), 2:4974 (connecting).
 */
export function ConnectPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveConnectVariant(rawVariant);
  const { openDialog } = useDialog();
  const navigate = useNavigate();
  const [serverUrl, setServerUrl] = useState<string>(CONNECT_DEFAULTS.serverUrl);
  const [tokenValue, setTokenValue] = useState<string>(CONNECT_DEFAULTS.maskedToken);

  useEffect(() => {
    if (variant !== "connecting") return undefined;
    const timer = window.setTimeout(() => {
      navigate("/connect/connected");
    }, CONNECT_DEFAULTS.autoAdvanceDelayMs);
    return () => window.clearTimeout(timer);
  }, [variant, navigate]);

  return (
    <>
      <PageHeader
        eyebrow="ACESSO AO SERVIDOR"
        title="Conectar ao MemCard"
        subtitle="Informe os dados do seu servidor pessoal para começar."
      />
      <div className={styles.content}>
        <div className={styles.topGrid}>
          <CredentialsPanel
            variant={variant}
            serverUrl={serverUrl}
            tokenValue={tokenValue}
            onServerUrlChange={setServerUrl}
            onTokenChange={setTokenValue}
            onOpenDialog={openDialog}
          />
          <DiagnosticsPanel variant={variant} onOpenDialog={openDialog} />
        </div>
        <SecretStoragePanel onOpenDialog={openDialog} />
      </div>
    </>
  );
}
