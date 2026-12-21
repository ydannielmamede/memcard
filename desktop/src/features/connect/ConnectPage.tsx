import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import {
  mapErrorCodeToDialogId,
  normalizeCommandError,
  tauriClient,
} from "../../services/tauriClient";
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
  const toast = useOptionalToast();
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
  const [davUrl, setDavUrl] = useState<string>(backend.webdav?.baseUrl ?? "");
  const [davUser, setDavUser] = useState<string>(backend.webdav?.username ?? "");
  const [davPass, setDavPass] = useState<string>("");
  const [davAllowHttp, setDavAllowHttp] = useState<boolean>(
    backend.webdav?.allowInsecureLocalHttp ?? backend.settings.allowInsecureLocalHttp,
  );
  const [davBusy, setDavBusy] = useState(false);
  const [davMsg, setDavMsg] = useState<string | null>(null);
  const [davErr, setDavErr] = useState<string | null>(null);

  useEffect(() => {
    if (!backend.isTauri) return;
    if (backend.webdav?.baseUrl && !davUrl) {
      setDavUrl(backend.webdav.baseUrl);
    }
    if (backend.webdav?.username && !davUser) {
      setDavUser(backend.webdav.username);
    }
    if (backend.webdav) {
      setDavAllowHttp(backend.webdav.allowInsecureLocalHttp);
    }
  }, [backend.isTauri, backend.webdav, davUrl, davUser]);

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
      if (res.ok) {
        setNoticeMsg("Conexão funcionando! Agora clique em salvar.");
        toast.success("Conexão com o servidor funcionando!");
      } else {
        setNoticeMsg("O servidor respondeu, mas com um alerta.");
        toast.warning("Servidor respondeu com alerta.");
      }
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setTestResult(null);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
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
      toast.success("Conectado ao servidor MemCard!");
      navigate("/overview");
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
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
      toast.info("Servidor desconectado deste PC.");
    } catch (err) {
      const msg = normalizeCommandError(err).message;
      setErrorMsg(msg);
      toast.error(msg);
    }
  };

  const handleSaveFilesServer = async () => {
    setDavBusy(true);
    setDavErr(null);
    setDavMsg(null);
    try {
      if (davAllowHttp && !backend.settings.allowInsecureLocalHttp) {
        await backend.updateSettings({
          ...backend.settings,
          allowInsecureLocalHttp: true,
        });
      }
      const res = await tauriClient.saveAndTestWebDav(
        davUrl.trim(),
        davUser.trim(),
        davPass,
        davAllowHttp,
      );
      setDavPass("");
      if (res.ok) {
        setDavMsg("Servidor de arquivos conectado e pronto!");
        toast.success("Pasta de saves conectada e pronta!");
      } else {
        setDavMsg(res.message);
        toast.warning(res.message);
      }
      await backend.refresh();
    } catch (err) {
      const msg = normalizeCommandError(err).message;
      setDavErr(msg);
      toast.error(msg);
    } finally {
      setDavBusy(false);
    }
  };

  const savedProfile = backend.serverProfile;
  const keyring = backend.appStatus?.keyring ?? null;

  return (
    <>
      <PageHeader
        eyebrow="CONFIGURAÇÃO INICIAL"
        title="Conectar ao MemCard"
        subtitle="Conecte ao seu servidor em dois passos simples para acessar e sincronizar seus saves."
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
                    ? "△ Acesso expirado"
                    : backend.connectionState === "offline"
                      ? "○ Sem conexão (usando cópia local)"
                      : "○ Salvo"}
              </Tag>
              <span className={styles.diagnosticValue}>{savedProfile.baseUrl}</span>
            </div>
            <p className={styles.vaultDescription}>
              {backend.whoAmI
                ? `Conectado como ${backend.whoAmI.userName}. ${
                    backend.whoAmI.allowRestore
                      ? "Você pode restaurar e enviar saves normalmente."
                      : "Modo somente consulta (restauração desativada no servidor)."
                  }`
                : "Informe uma nova chave de acesso abaixo para reconectar ou desconecte para trocar de servidor."}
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
            <p className={styles.sectionEyebrow}>{"PASSO 1  /  SERVIDOR"}</p>
            <h2 className={styles.sectionTitle}>Endereço e chave de acesso</h2>

            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor="connect-server-url">
                Endereço do servidor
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
                Chave de acesso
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
              Permitir conexão local sem HTTPS (apenas na sua rede de casa)
            </label>

            <p id="connect-token-helper" className={styles.helperText}>
              Você gera essa chave no painel web em <strong>Sistema → Segurança</strong>.
            </p>

            {errorMsg ? (
              <Callout tone="error" onDismiss={() => setErrorMsg(null)}>
                {errorMsg}
              </Callout>
            ) : null}
            {noticeMsg ? (
              <Callout tone="success" onDismiss={() => setNoticeMsg(null)}>
                {noticeMsg}
              </Callout>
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
            <p className={styles.sectionEyebrow}>{"STATUS"}</p>
            <h2 className={styles.sectionTitle}>Resultado do teste</h2>
            {!testResult && !testing ? (
              <p className={styles.diagnosticStatus}>
                ○ Clique em <strong>Testar conexão</strong> para confirmar se o servidor está acessível.
              </p>
            ) : null}
            {testing ? (
              <p className={styles.diagnosticStatus} role="status" aria-live="polite">
                ◌ Testando conexão com o servidor…
              </p>
            ) : null}
            {testResult ? (
              <>
                <div className={styles.statusTagRow}>
                  <Tag tone={testResult.httpsValid ? "success" : "warning"}>
                    {testResult.httpsValid ? "✓ Conexão segura" : "△ Rede local"}
                  </Tag>
                  <Tag tone={testResult.dbOk ? "success" : "warning"}>
                    {testResult.dbOk ? "Servidor OK" : "Servidor com alerta"}
                  </Tag>
                  <Tag tone={testResult.scannerAlive ? "success" : "warning"}>
                    {testResult.scannerAlive ? "Atualização ativa" : "Atualização parada"}
                  </Tag>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>Conta</span>
                  <span className={styles.diagnosticValue}>
                    {testResult.userName ?? "Acesso ativo"}
                  </span>
                </div>
                <div className={styles.divider} />
                <div className={styles.diagnosticRow}>
                  <span className={styles.diagnosticLabel}>Restauração</span>
                  <span className={styles.diagnosticValue}>
                    {testResult.allowRestore ? "Permitida" : "Somente consulta"}
                  </span>
                </div>
                <AdvancedDetails title="Detalhes técnicos do teste">
                  <div className={styles.diagnosticRow}>
                    <span className={styles.diagnosticLabel}>API</span>
                    <span className={styles.diagnosticValue}>{testResult.apiVersion ?? "—"}</span>
                  </div>
                  <div className={styles.diagnosticRow}>
                    <span className={styles.diagnosticLabel}>Escopos</span>
                    <span className={styles.diagnosticValue}>
                      {testResult.scopes.length > 0 ? testResult.scopes.join(", ") : "não informados"}
                    </span>
                  </div>
                  <div className={styles.diagnosticRow}>
                    <span className={styles.diagnosticLabel}>ALLOW_RESTORE</span>
                    <span className={styles.diagnosticValue}>
                      {testResult.allowRestore ? "Habilitado" : "Desativado"}
                    </span>
                  </div>
                </AdvancedDetails>
              </>
            ) : null}
          </Panel>
        </div>

        <Panel className={styles.vaultPanel}>
          <p className={styles.sectionEyebrow}>{"PASSO 2  /  SINCRONIZAÇÃO DE ARQUIVOS"}</p>
          <div className={styles.statusTagRow} style={{ justifyContent: "space-between" }}>
            <h2 className={styles.vaultTitle}>Pasta de saves (PC e Nintendo Switch)</h2>
            <Tag tone={backend.webdav ? "success" : "neutral"}>
              {backend.webdav ? "✓ Pronto para sincronizar" : "Opcional para sincronizar"}
            </Tag>
          </div>
          <p className={styles.vaultDescription}>
            Informe o endereço da pasta de arquivos do servidor para enviar e baixar saves
            automaticamente entre este PC e o Nintendo Switch.
          </p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
            <input
              type="url"
              aria-label="Endereço da pasta de saves"
              placeholder="http://192.168.0.81:8080"
              value={davUrl}
              onChange={(e) => setDavUrl(e.target.value)}
              className={styles.urlInput}
            />
            <input
              type="text"
              aria-label="Usuário da pasta de saves"
              placeholder="Usuário"
              value={davUser}
              onChange={(e) => setDavUser(e.target.value)}
              className={styles.urlInput}
            />
            <input
              type="password"
              aria-label="Senha da pasta de saves"
              placeholder="Senha"
              value={davPass}
              onChange={(e) => setDavPass(e.target.value)}
              className={styles.urlInput}
            />
          </div>
          <label className={styles.helperText} style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <input
              type="checkbox"
              checked={davAllowHttp}
              onChange={(e) => setDavAllowHttp(e.target.checked)}
            />
            Permitir conexão local sem HTTPS (apenas na sua rede de casa)
          </label>
          {davErr ? (
            <Callout tone="error" onDismiss={() => setDavErr(null)}>
              {davErr}
            </Callout>
          ) : null}
          {davMsg ? (
            <Callout tone="success" onDismiss={() => setDavMsg(null)}>
              {davMsg}
            </Callout>
          ) : null}
          <div className={styles.actionRow}>
            <Button
              tone="accent"
              disabled={davBusy || !davUrl.trim()}
              onClick={() => void handleSaveFilesServer()}
            >
              {davBusy ? "Conectando…" : "Testar e salvar"}
            </Button>
            {backend.webdav ? (
              <>
                <LinkButton to="/games">Ver meus jogos</LinkButton>
                <LinkButton to="/pc-sync">Configurar Jogos no PC</LinkButton>
                <LinkButton to="/pc-sync?tab=recomps">Configurar Switch Recomps</LinkButton>
              </>
            ) : null}
          </div>
        </Panel>

        <AdvancedDetails title="Detalhes técnicos da conexão">
          <p className={styles.helperText}>
            <strong>Cofre de senhas do sistema:</strong>{" "}
            {keyring?.available
              ? `Disponível (${keyring.backend}).`
              : "Indisponível — ative o GNOME Keyring ou KWallet."}
          </p>
          <p className={styles.helperText}>
            <strong>Escopos da chave de acesso (API v1):</strong> <code>readonly</code> (leitura),{" "}
            <code>scan</code> (atualização), <code>write</code> (edições e restauração),{" "}
            <code>admin</code> (dispositivos e chaves).
          </p>
          <p className={styles.helperText}>
            <strong>Protocolo da pasta de saves:</strong> WebDAV (ao salvar, a conexão do Nintendo
            Switch no computador é atualizada automaticamente).
          </p>
        </AdvancedDetails>
      </div>
    </>
  );
}
