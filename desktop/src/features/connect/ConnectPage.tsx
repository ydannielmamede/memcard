import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError } from "../../services/tauriClient";
import type { ConnectionTestResultDto } from "../../services/types";
import { CredentialsPanel } from "./components/CredentialsPanel";
import { DiagnosticsPanel } from "./components/DiagnosticsPanel";
import { SecretStoragePanel } from "./components/SecretStoragePanel";
import { CONNECT_DEFAULTS, resolveConnectVariant } from "./mocks/connectData";
import styles from "./ConnectPage.module.css";

/**
 * Conectar ao MemCard. Frames Figma: 2:154 (default), 2:4837 (connected), 2:4974 (connecting).
 * Em runtime Tauri, testa e salva URL/token reais no keyring do sistema e no perfil SQLite.
 */
export function ConnectPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveConnectVariant(rawVariant);
  const backend = useBackend();
  const { openDialog } = useDialog();
  const navigate = useNavigate();

  const [serverUrl, setServerUrl] = useState<string>(
    backend.isTauri ? (backend.serverProfile?.baseUrl ?? "") : CONNECT_DEFAULTS.serverUrl,
  );
  const [tokenValue, setTokenValue] = useState<string>(
    backend.isTauri ? "" : CONNECT_DEFAULTS.maskedToken,
  );
  const [allowInsecureLocalHttp, setAllowInsecureLocalHttp] = useState<boolean>(
    backend.settings.allowInsecureLocalHttp,
  );
  const [showToken, setShowToken] = useState(false);
  const [testing, setTesting] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResultDto | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!backend.isTauri) return;
    if (backend.serverProfile?.baseUrl && !serverUrl) {
      setServerUrl(backend.serverProfile.baseUrl);
    }
    setAllowInsecureLocalHttp(backend.settings.allowInsecureLocalHttp);
  }, [backend.isTauri, backend.serverProfile?.baseUrl, backend.settings.allowInsecureLocalHttp, serverUrl]);

  useEffect(() => {
    if (backend.isTauri) return undefined;
    if (variant !== "connecting") return undefined;
    const timer = window.setTimeout(() => {
      navigate("/connect/connected");
    }, CONNECT_DEFAULTS.autoAdvanceDelayMs);
    return () => window.clearTimeout(timer);
  }, [backend.isTauri, variant, navigate]);

  if (!backend.isTauri) {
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

  const ensureHttpSettingSynced = async () => {
    if (backend.settings.allowInsecureLocalHttp !== allowInsecureLocalHttp) {
      await backend.updateSettings({
        ...backend.settings,
        allowInsecureLocalHttp,
      });
    }
  };

  const handleTestConnection = async () => {
    setErrorMsg(null);
    setNoticeMsg(null);
    setTesting(true);
    try {
      await ensureHttpSettingSynced();
      const res = await backend.testServerConnection(
        serverUrl.trim(),
        tokenValue.trim(),
        allowInsecureLocalHttp,
      );
      setTestResult(res);
      setNoticeMsg(res.ok ? "Teste concluído com sucesso." : "Servidor respondeu degradado.");
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setTestResult(null);
      setErrorMsg(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    } finally {
      setTesting(false);
    }
  };

  const handleConnect = async () => {
    setErrorMsg(null);
    setNoticeMsg(null);
    setConnecting(true);
    try {
      await ensureHttpSettingSynced();
      await backend.connectServer(serverUrl.trim(), tokenValue.trim(), allowInsecureLocalHttp);
      setTokenValue("");
      setNoticeMsg("Conexão salva com segurança no cofre do sistema.");
      navigate("/overview");
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    } finally {
      setConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await backend.disconnectServer();
      setTestResult(null);
      setTokenValue("");
      setNoticeMsg("Servidor desconectado; credencial e cache local removidos.");
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const savedProfile = backend.serverProfile;
  const keyring = backend.appStatus?.keyring ?? null;

  return (
    <>
      <PageHeader
        eyebrow="ACESSO AO SERVIDOR"
        title="Conectar ao MemCard"
        subtitle="Teste e salve a conexão real com seu servidor pessoal."
      />
      <div className={styles.content}>
        {savedProfile ? (
          <Panel className={styles.vaultPanel}>
            <div className={styles.statusTagRow}>
              <Tag
                tone={
                  backend.connectionState === "connected"
                    ? "success"
                    : backend.connectionState === "expired" || backend.connectionState === "offline"
                      ? "warning"
                      : "neutral"
                }
              >
                {backend.connectionState === "connected"
                  ? "✓ Conectado"
                  : backend.connectionState === "expired"
                    ? "△ Token expirado/revogado"
                    : backend.connectionState === "offline"
                      ? "○ Offline (cache local disponível)"
                      : "○ Perfil salvo"}
              </Tag>
              <span className={styles.diagnosticValue}>{savedProfile.baseUrl}</span>
            </div>
            <p className={styles.vaultDescription}>
              {backend.whoAmI
                ? `Sessão ativa como ${backend.whoAmI.userName} (${backend.whoAmI.userRole}) · escopos: ${backend.whoAmI.scopes.join(", ") || "nenhum"} · restauração no servidor: ${backend.whoAmI.allowRestore ? "habilitada" : "desativada"}.`
                : "Informe um novo token abaixo para renovar a conexão ou desconecte para remover o perfil local."}
            </p>
            <div className={styles.actionRow}>
              <Button onClick={() => void backend.refresh()}>Verificar agora</Button>
              <LinkButton to="/overview" tone="accent">
                Ir à visão geral
              </LinkButton>
              <Button onClick={() => void handleDisconnect()}>Desconectar</Button>
            </div>
          </Panel>
        ) : null}

        <div className={styles.topGrid}>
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
                placeholder="https://memcard.home.arpa"
                value={serverUrl}
                onChange={(event) => setServerUrl(event.target.value)}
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
                  type={showToken ? "text" : "password"}
                  placeholder="mc_…"
                  value={tokenValue}
                  onChange={(event) => setTokenValue(event.target.value)}
                  className={styles.tokenInput}
                  aria-describedby="connect-token-helper"
                  autoComplete="off"
                  spellCheck={false}
                />
                <button
                  type="button"
                  className={styles.showTokenButton}
                  onClick={() => setShowToken((v) => !v)}
                >
                  {showToken ? "Ocultar" : "Mostrar"}
                </button>
              </div>
            </div>

            <label className={styles.helperText} style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input
                type="checkbox"
                checked={allowInsecureLocalHttp}
                onChange={(event) => setAllowInsecureLocalHttp(event.target.checked)}
              />
              Permitir HTTP sem TLS apenas em rede local (localhost / RFC1918 / .local / .home.arpa)
            </label>

            <p id="connect-token-helper" className={styles.helperText}>
              Escopos: <code>readonly</code> (leitura), <code>scan</code> (varredura),{" "}
              <code>write</code> (favoritos, retenção, pin, conflitos, restore, upload),{" "}
              <code>admin</code> (tokens, dispositivos e preferências globais).
            </p>

            {errorMsg ? (
              <p role="alert" style={{ color: "var(--danger, #f87171)", fontSize: 13 }}>
                {errorMsg}
              </p>
            ) : null}
            {noticeMsg ? (
              <p role="status" style={{ color: "var(--success, #4ade80)", fontSize: 13 }}>
                {noticeMsg}
              </p>
            ) : null}

            <div className={styles.actionRow}>
              <Button
                disabled={testing || connecting || !serverUrl.trim() || !tokenValue.trim()}
                onClick={() => void handleTestConnection()}
              >
                {testing ? "Testando…" : "Testar conexão"}
              </Button>
              <Button
                tone="accent"
                disabled={testing || connecting || !serverUrl.trim() || !tokenValue.trim()}
                onClick={() => void handleConnect()}
              >
                {connecting ? "Conectando…" : savedProfile ? "Renovar e salvar" : "Conectar e salvar"}
              </Button>
            </div>
          </Panel>

          <Panel className={styles.diagnosticsPanel}>
            <p className={styles.sectionEyebrow}>{"02  /  DIAGNÓSTICO"}</p>
            <h2 className={styles.sectionTitle}>Resultado do teste</h2>
            {!testResult && !testing ? (
              <p className={styles.diagnosticStatus}>
                ○ Nenhum teste executado nesta sessão. Clique em Testar conexão para validar HTTPS, API e escopos.
              </p>
            ) : null}
            {testing ? (
              <p className={styles.diagnosticStatus} role="status" aria-live="polite">
                ◌ Verificando /healthz/, /api/v1/ e /api/v1/me/…
              </p>
            ) : null}
            {testResult ? (
              <>
                <div className={styles.statusTagRow}>
                  <Tag tone={testResult.httpsValid ? "success" : "warning"}>
                    {testResult.httpsValid ? "✓ HTTPS válido" : "△ HTTP local"}
                  </Tag>
                  <Tag tone={testResult.dbOk ? "success" : "warning"}>
                    {testResult.dbOk ? "DB OK" : "DB degradado"}
                  </Tag>
                  <Tag tone={testResult.scannerAlive ? "success" : "warning"}>
                    {testResult.scannerAlive ? "Scanner ativo" : "Scanner inativo"}
                  </Tag>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>API</span>
                  <span className={styles.diagnosticValue}>{testResult.apiVersion ?? "—"}</span>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>Identidade</span>
                  <span className={styles.diagnosticValue}>
                    {testResult.userName ?? "Token"} ({testResult.userRole ?? "readonly"})
                  </span>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>Escopos</span>
                  <span className={styles.diagnosticValue}>
                    {testResult.scopes.length > 0 ? testResult.scopes.join(", ") : "não informados"}
                  </span>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>ALLOW_RESTORE</span>
                  <span className={styles.diagnosticValue}>
                    {testResult.allowRestore ? "Habilitado" : "Somente leitura"}
                  </span>
                </div>
              </>
            ) : null}
          </Panel>
        </div>

        <Panel className={styles.vaultPanel}>
          <h2 className={styles.vaultTitle}>Armazenamento de segredos</h2>
          <div className={styles.statusTagRow}>
            <Tag tone={keyring?.available ? "success" : "warning"}>
              {keyring?.available ? `✓ Cofre disponível (${keyring.backend})` : "△ Cofre indisponível"}
            </Tag>
          </div>
          <p className={styles.vaultDescription}>
            {keyring?.message ??
              "O token nunca é salvo no SQLite nem em arquivos de texto puro; exige o cofre do sistema operacional."}
          </p>
        </Panel>
      </div>
    </>
  );
}
