import { useEffect, useRef, useState } from "react";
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
import { pluralize } from "../../services/formatters";
import {
  mapErrorCodeToDialogId,
  normalizeCommandError,
  tauriClient,
} from "../../services/tauriClient";
import type {
  ConnectionTestResultDto,
  DevicePairingStartDto,
  ServerDeviceDto,
} from "../../services/types";
import { CredentialsPanel } from "./components/CredentialsPanel";
import { DiagnosticsPanel } from "./components/DiagnosticsPanel";
import { SecretStoragePanel } from "./components/SecretStoragePanel";
import { CONNECT_DEFAULTS, resolveConnectVariant } from "./mocks/connectData";
import styles from "./ConnectPage.module.css";

type PairingPhase =
  | "idle"
  | "waiting"
  | "pairing_webdav"
  | "connected"
  | "expired"
  | "revoked"
  | "error";

const MOCK_DEVICES = [
  { id: "d1", name: "Este computador", notes: "Linux · MemCard Desktop", status: "Online" },
  { id: "d2", name: "Steam Deck", notes: "Windows (Proton) + Recompilados", status: "Online" },
  { id: "d3", name: "Pixel 7", notes: "Android · WebDAV", status: "Sincronizado" },
] as const;

/**
 * Conectar ao MemCard — Frames Figma `3:46` (desconectado centralizado) e `3:89` (conectado).
 * Preserva 100% do pareamento por URL, WebDAV separado e configuração manual avançada.
 */
export function ConnectPage({
  variant: rawVariant,
  embedded = false,
}: {
  variant?: string;
  embedded?: boolean;
}) {
  const variant = resolveConnectVariant(rawVariant);
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const navigate = useNavigate();

  const [serverUrl, setServerUrl] = useState<string>(
    backend.isTauri ? (backend.serverProfile?.baseUrl ?? "") : CONNECT_DEFAULTS.serverUrl,
  );
  const [deviceName, setDeviceName] = useState<string>("Meu Desktop");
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

  const [pairingPhase, setPairingPhase] = useState<PairingPhase>("idle");
  const [pairingInfo, setPairingInfo] = useState<DevicePairingStartDto | null>(null);
  const [pairingErr, setPairingErr] = useState<string | null>(null);
  const [pairingMsg, setPairingMsg] = useState<string | null>(null);
  const cancelledRef = useRef(false);
  const activePairingRef = useRef<{ url: string; secret: string; allowHttp: boolean } | null>(null);

  const [davUrl, setDavUrl] = useState<string>(backend.webdav?.baseUrl ?? "");
  const [davUser, setDavUser] = useState<string>(backend.webdav?.username ?? "");
  const [davPass, setDavPass] = useState<string>("");
  const [davAllowHttp, setDavAllowHttp] = useState<boolean>(
    backend.webdav?.allowInsecureLocalHttp ?? backend.settings.allowInsecureLocalHttp,
  );
  const [davBusy, setDavBusy] = useState(false);
  const [davMsg, setDavMsg] = useState<string | null>(null);
  const [davErr, setDavErr] = useState<string | null>(null);
  const [connectedDevices, setConnectedDevices] = useState<ServerDeviceDto[]>([]);
  const [deepLinkPair, setDeepLinkPair] = useState<{ server: string; code: string } | null>(null);
  const [deepLinkBusy, setDeepLinkBusy] = useState(false);
  const [deepLinkErr, setDeepLinkErr] = useState<string | null>(null);

  useEffect(() => {
    if (!backend.isTauri) return;
    if (backend.webdav?.baseUrl && !davUrl) setDavUrl(backend.webdav.baseUrl);
    if (backend.webdav?.username && !davUser) setDavUser(backend.webdav.username);
    if (backend.webdav) setDavAllowHttp(backend.webdav.allowInsecureLocalHttp);
  }, [backend.isTauri, backend.webdav, davUrl, davUser]);

  useEffect(() => {
    if (!backend.isTauri) return;
    if (backend.serverProfile?.baseUrl && !serverUrl) {
      setServerUrl(backend.serverProfile.baseUrl);
    }
    setAllowInsecureLocalHttp(backend.settings.allowInsecureLocalHttp);
  }, [backend.isTauri, backend.serverProfile?.baseUrl, backend.settings.allowInsecureLocalHttp, serverUrl]);

  useEffect(() => {
    if (!backend.isTauri) return;
    if (backend.connectionState === "revoked") {
      setPairingPhase("revoked");
    } else if (backend.connectionState === "expired" && pairingPhase === "idle") {
      setPairingPhase("expired");
    } else if (backend.connectionState === "connected" && pairingPhase === "idle") {
      setPairingPhase("connected");
    }
  }, [backend.isTauri, backend.connectionState, pairingPhase]);

  useEffect(() => {
    if (!backend.isTauri || backend.connectionState !== "connected") return;
    let active = true;
    tauriClient
      .listServerDevices()
      .then((list) => {
        if (active && Array.isArray(list)) setConnectedDevices(list);
      })
      .catch(() => {
        /* fallback silencioso quando offline ou sem escopo */
      });
    return () => {
      active = false;
    };
  }, [backend.isTauri, backend.connectionState]);

  useEffect(() => {
    if (!backend.isTauri) return;
    let unlisten: (() => void) | undefined;
    void tauriClient
      .consumePendingDeepLink()
      .then((pending) => {
        if (pending) setDeepLinkPair(pending);
      })
      .catch(() => {});
    void tauriClient
      .subscribeDeepLinkPair((payload) => {
        setDeepLinkErr(null);
        setDeepLinkPair(payload);
      })
      .then((fn) => {
        unlisten = fn;
      });
    return () => {
      if (unlisten) unlisten();
    };
  }, [backend.isTauri]);

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
    };
  }, []);

  useEffect(() => {
    if (backend.isTauri) return undefined;
    if (variant !== "connecting") return undefined;
    const timer = window.setTimeout(() => {
      navigate("/connect/connected");
    }, CONNECT_DEFAULTS.autoAdvanceDelayMs);
    return () => window.clearTimeout(timer);
  }, [backend.isTauri, variant, navigate]);

  if (!backend.isTauri) {
    if (variant === "connected") {
      return (
        <>
          <PageHeader
            eyebrow="ACESSO AO SERVIDOR"
            title="Conectar ao MemCard"
            subtitle="Este computador está pareado ao seu servidor pessoal."
            actions={
              <LinkButton to="/overview" tone="accent">
                Ir à visão geral
              </LinkButton>
            }
          />
          <div className={styles.content}>
            <Panel className={styles.vaultPanel}>
              <div className={styles.statusTagRow}>
                <Tag tone="success" dot>
                  Conectado
                </Tag>
                <span className={styles.diagnosticValue}>{CONNECT_DEFAULTS.serverUrl}</span>
              </div>
              <p className={styles.vaultDescription}>
                Conectado como <strong>Rafa Lima</strong> · Administrador.
              </p>
              <div className={styles.actionRow}>
                <LinkButton to="/connect">Desconectar</LinkButton>
              </div>
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Aparelhos conectados</h2>
              <div className={styles.deviceList}>
                {MOCK_DEVICES.map((dev) => (
                  <div key={dev.id} className={styles.deviceRow}>
                    <div>
                      <p className={styles.deviceName}>{dev.name}</p>
                      <p className={styles.deviceMeta}>{dev.notes}</p>
                    </div>
                    <Tag tone="success" dot>
                      {dev.status}
                    </Tag>
                  </div>
                ))}
              </div>
            </Panel>

            <div className={styles.topGrid}>
              <DiagnosticsPanel variant={variant} onOpenDialog={openDialog} />
              <SecretStoragePanel onOpenDialog={openDialog} />
            </div>
          </div>
        </>
      );
    }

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

  const handlePairWebDavStep = async () => {
    setDavBusy(true);
    setDavErr(null);
    setDavMsg(null);
    setPairingErr(null);
    setPairingPhase("pairing_webdav");
    try {
      const res = await tauriClient.pairWebDavFromPanel();
      if (res.ok) {
        setDavMsg("Pasta de saves (WebDAV) pareada e pronta!");
        setPairingMsg("Painel e pasta de saves conectados com sucesso.");
        toast.success("Pasta de saves conectada!");
      } else {
        setDavErr(res.message);
        toast.warning(res.message);
      }
      await backend.refresh();
      setPairingPhase("connected");
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setDavErr(normalized.message);
      if (normalized.code === "AUTH_REVOKED") {
        setPairingPhase("revoked");
      } else {
        setPairingPhase("connected");
      }
      toast.error(normalized.message);
    } finally {
      setDavBusy(false);
    }
  };

  const handleConfirmDeepLink = async () => {
    if (!deepLinkPair) return;
    setDeepLinkBusy(true);
    setDeepLinkErr(null);
    try {
      const allowHttp = deepLinkPair.server.startsWith("http://");
      const res = await tauriClient.claimDeepLinkPairing(
        deepLinkPair.server,
        deepLinkPair.code,
        deviceName.trim() || "MemCard Desktop",
        allowHttp,
      );
      if (res.paired) {
        await backend.refresh();
        if (res.webdavAvailable) {
          await handlePairWebDavStep();
        }
        setDeepLinkPair(null);
        setPairingPhase("connected");
        toast.success("PC conectado via memcard://pair!");
      }
    } catch (err) {
      const msg = normalizeCommandError(err).message;
      setDeepLinkErr(msg);
      toast.error(msg);
    } finally {
      setDeepLinkBusy(false);
    }
  };

  const handleStartPairing = async () => {
    const cleanUrl = serverUrl.trim();
    const cleanName = deviceName.trim() || "Meu Desktop";
    if (!cleanUrl) return;
    cancelledRef.current = false;
    setPairingErr(null);
    setPairingMsg(null);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await ensureHttpSettingSynced();
      const started = await tauriClient.startServerPairing(
        cleanUrl,
        cleanName,
        allowInsecureLocalHttp,
      );
      setPairingInfo(started);
      setPairingPhase("waiting");
      activePairingRef.current = {
        url: cleanUrl,
        secret: started.pollingSecret,
        allowHttp: allowInsecureLocalHttp,
      };
      setPairingMsg(
        "Aprove este dispositivo no painel web confirmando o código e o nome exibidos.",
      );

      let transientErrors = 0;
      for (let attempt = 0; attempt < 150; attempt += 1) {
        if (cancelledRef.current) return;
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
        if (cancelledRef.current) return;
        try {
          const poll = await tauriClient.pollServerPairing(
            cleanUrl,
            started.pollingSecret,
            allowInsecureLocalHttp,
          );
          transientErrors = 0;
          if (poll.paired) {
            activePairingRef.current = null;
            setPairingInfo(null);
            await backend.refresh();
            if (poll.webdavAvailable) {
              await handlePairWebDavStep();
            } else {
              setPairingPhase("connected");
              setPairingMsg(
                "Painel conectado! Credencial salva com segurança no cofre do sistema.",
              );
              toast.success("Desktop pareado ao painel MemCard!");
            }
            return;
          }
        } catch (pollErr) {
          const normalized = normalizeCommandError(pollErr);
          if (normalized.code === "CONFLICT") {
            activePairingRef.current = null;
            setPairingInfo(null);
            setPairingPhase("expired");
            setPairingErr(normalized.message);
            return;
          }
          transientErrors += 1;
          if (transientErrors >= 5) {
            activePairingRef.current = null;
            setPairingPhase("error");
            setPairingErr(normalized.message);
            return;
          }
        }
      }
      activePairingRef.current = null;
      setPairingInfo(null);
      setPairingPhase("expired");
      setPairingErr("O tempo limite do código expirou. Clique em Tentar novamente.");
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setPairingPhase("error");
      setPairingErr(normalized.message);
      toast.error(normalized.message);
    }
  };

  const handleCancelPairing = async () => {
    cancelledRef.current = true;
    const active = activePairingRef.current;
    activePairingRef.current = null;
    setPairingInfo(null);
    setPairingPhase("idle");
    setPairingMsg("Pareamento cancelado.");
    setPairingErr(null);
    if (active) {
      try {
        await tauriClient.cancelServerPairing(active.url, active.secret, active.allowHttp);
      } catch {
        // Melhor esforço: o código expira automaticamente no servidor.
      }
    }
  };

  const handleResetPairing = () => {
    cancelledRef.current = true;
    activePairingRef.current = null;
    setPairingInfo(null);
    setPairingErr(null);
    setPairingMsg(null);
    setPairingPhase("idle");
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
    setPairingErr(null);
    setPairingMsg(null);
    try {
      await backend.disconnectServer();
      setTestResult(null);
      setTokenValue("");
      setConnectedDevices([]);
      setPairingPhase("idle");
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
  const isRevoked = backend.connectionState === "revoked" || pairingPhase === "revoked";

  const manualAdvancedBlock = (
    <AdvancedDetails title="Configuração manual (avançado)">
      <div className={styles.topGrid}>
        <div className={styles.credentialsPanel}>
          <h3 className={styles.sectionTitle}>Conectar com token manual</h3>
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

          <p id="connect-token-helper" className={styles.helperText}>
            Você gera essa chave manualmente no painel web em{" "}
            <strong>Configurações → Segurança</strong>.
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
              {connecting
                ? "Conectando…"
                : savedProfile
                  ? "Renovar e salvar"
                  : "Conectar e salvar"}
            </Button>
          </div>
        </div>

        <div className={styles.diagnosticsPanel}>
          <h3 className={styles.sectionTitle}>Resultado do teste manual</h3>
          {!testResult && !testing ? (
            <p className={styles.diagnosticStatus}>
              Clique em <strong>Testar conexão</strong> para confirmar se o servidor está acessível.
            </p>
          ) : null}
          {testing ? (
            <p className={styles.diagnosticStatus} role="status" aria-live="polite">
              Testando conexão com o servidor…
            </p>
          ) : null}
          {testResult ? (
            <>
              <div className={styles.statusTagRow}>
                <Tag tone={testResult.httpsValid ? "success" : "warning"} dot>
                  {testResult.httpsValid ? "Conexão segura" : "Rede local"}
                </Tag>
                <Tag tone={testResult.dbOk ? "success" : "warning"} dot>
                  {testResult.dbOk ? "Servidor OK" : "Servidor com alerta"}
                </Tag>
                <Tag tone={testResult.scannerAlive ? "success" : "warning"} dot>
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
            </>
          ) : null}
        </div>
      </div>

      <div style={{ marginTop: 16, display: "grid", gap: 10 }}>
        <h3 className={styles.sectionTitle}>WebDAV manual</h3>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
            gap: 10,
          }}
        >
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
        <label
          className={styles.helperText}
          style={{ display: "flex", gap: 8, alignItems: "center" }}
        >
          <input
            type="checkbox"
            checked={davAllowHttp}
            onChange={(e) => setDavAllowHttp(e.target.checked)}
          />
          Permitir conexão local sem HTTPS (apenas na sua rede de casa)
        </label>
        <div className={styles.actionRow}>
          <Button
            tone="accent"
            disabled={davBusy || !davUrl.trim()}
            onClick={() => void handleSaveFilesServer()}
          >
            {davBusy ? "Conectando…" : "Testar e salvar"}
          </Button>
        </div>
      </div>

      <p className={styles.helperText} style={{ marginTop: 12 }}>
        <strong>Cofre de senhas do sistema:</strong>{" "}
        {keyring?.available
          ? `Disponível (${keyring.backend}).`
          : "Indisponível — ative o GNOME Keyring ou KWallet."}
      </p>
    </AdvancedDetails>
  );

  // Frame 3:46 — Desconectado (centralizado minimalista)
  if (!savedProfile) {
    return (
      <div className={styles.content}>
        <div className={styles.centeredWrap}>
          <div className={styles.centeredCard}>
            <div className={styles.heroIconBox} aria-hidden="true">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <rect x="6" y="3" width="12" height="18" rx="3" />
                <path d="M10 7h4" />
              </svg>
            </div>
            <h1 className={styles.centeredTitle}>Conecte ao seu servidor</h1>
            <p className={styles.centeredSubtitle}>
              Informe o endereço do MemCard para ver seus jogos, versões e conflitos neste computador.
            </p>

            <div className={styles.centeredForm}>
              <div className={styles.field}>
                <label className={styles.fieldLabel} htmlFor="pair-server-url">
                  Endereço do painel
                </label>
                <input
                  id="pair-server-url"
                  type="url"
                  placeholder="https://memcard.home.arpa"
                  value={serverUrl}
                  onChange={(event) => setServerUrl(event.target.value)}
                  className={styles.urlInput}
                  disabled={pairingPhase === "waiting" || pairingPhase === "pairing_webdav"}
                />
              </div>

              <div className={styles.field}>
                <label className={styles.fieldLabel} htmlFor="pair-device-name">
                  Nome deste dispositivo
                </label>
                <input
                  id="pair-device-name"
                  type="text"
                  maxLength={50}
                  placeholder="Meu Desktop"
                  value={deviceName}
                  onChange={(event) => setDeviceName(event.target.value)}
                  className={styles.urlInput}
                  disabled={pairingPhase === "waiting" || pairingPhase === "pairing_webdav"}
                />
              </div>

              <label
                className={styles.helperText}
                style={{ display: "flex", gap: 8, alignItems: "center" }}
              >
                <input
                  type="checkbox"
                  checked={allowInsecureLocalHttp}
                  onChange={(event) => setAllowInsecureLocalHttp(event.target.checked)}
                  disabled={pairingPhase === "waiting" || pairingPhase === "pairing_webdav"}
                />
                Permitir conexão local sem HTTPS (apenas na sua rede de casa)
              </label>

              {pairingErr ? (
                <Callout tone="error" onDismiss={() => setPairingErr(null)}>
                  {pairingErr}
                </Callout>
              ) : null}
              {pairingMsg ? (
                <Callout tone="success" onDismiss={() => setPairingMsg(null)}>
                  {pairingMsg}
                </Callout>
              ) : null}

              {pairingPhase === "waiting" && pairingInfo ? (
                <div role="status" aria-live="polite" className={styles.pairingBox}>
                  <strong>Aguardando aprovação no painel</strong>
                  <span className={styles.pairingCode}>{pairingInfo.code}</span>
                  <span className={styles.helperText}>
                    Confirme no navegador que o nome do dispositivo é{" "}
                    <strong>{pairingInfo.deviceName || deviceName}</strong>.
                  </span>
                  <a href={pairingInfo.approvalUrl} target="_blank" rel="noreferrer">
                    Abrir página de aprovação manualmente
                  </a>
                  <div className={styles.actionRow}>
                    <Button onClick={() => void handleCancelPairing()}>Cancelar</Button>
                  </div>
                </div>
              ) : pairingPhase === "pairing_webdav" ? (
                <p role="status" className={styles.diagnosticStatus}>
                  Pareando pasta de saves (WebDAV) com o painel…
                </p>
              ) : (
                <div className={styles.actionRow}>
                  <Button
                    tone="accent"
                    className={styles.fullWidthBtn}
                    disabled={!serverUrl.trim()}
                    onClick={() => void handleStartPairing()}
                  >
                    {pairingPhase === "expired" || pairingPhase === "error"
                      ? "Tentar novamente"
                      : "Iniciar pareamento"}
                  </Button>
                  {pairingPhase === "expired" || pairingPhase === "error" ? (
                    <Button onClick={handleResetPairing}>Voltar</Button>
                  ) : null}
                </div>
              )}
            </div>
          </div>
        </div>

        {manualAdvancedBlock}
      </div>
    );
  }

  // Frame 3:89 — Conectado
  return (
    <>
      {!embedded ? (
        <PageHeader
          title="Conectar ao MemCard"
          subtitle="Gerencie o pareamento deste computador e veja os aparelhos conectados ao servidor."
          actions={
            backend.connectionState === "connected" ? (
              <LinkButton to="/overview" tone="accent">
                Ir à visão geral
              </LinkButton>
            ) : undefined
          }
        />
      ) : null}
      <div className={styles.content}>
        <Panel className={styles.vaultPanel}>
          <div className={styles.statusTagRow}>
            <Tag
              dot
              tone={
                backend.connectionState === "connected"
                  ? "success"
                  : backend.connectionState === "revalidating"
                    ? "info"
                    : isRevoked
                      ? "error"
                      : backend.connectionState === "expired" ||
                          backend.connectionState === "offline" ||
                          backend.connectionState === "keyring_locked"
                        ? "warning"
                        : "neutral"
              }
            >
              {backend.connectionState === "connected"
                ? "Conectado"
                : backend.connectionState === "revalidating"
                  ? "Sincronizando…"
                  : isRevoked
                    ? "Acesso revogado"
                    : backend.connectionState === "keyring_locked"
                      ? "Cofre bloqueado"
                      : backend.connectionState === "expired"
                        ? "Acesso expirado"
                        : backend.connectionState === "offline"
                          ? "Sem conexão (cache)"
                          : "Salvo"}
            </Tag>
            <span className={styles.diagnosticValue}>{savedProfile.baseUrl}</span>
          </div>
          <p className={styles.vaultDescription}>
            {isRevoked
              ? "Este dispositivo foi revogado no painel web. Remova a credencial local e inicie um novo pareamento se desejar reconectar."
              : backend.whoAmI
                ? `Este computador · ${backend.whoAmI.userName}. ${
                    backend.whoAmI.allowRestore
                      ? "Restauração e envio de saves habilitados."
                      : "Modo somente consulta (restauração desativada no servidor)."
                  }`
                : "Inicie um novo pareamento abaixo para reconectar ou desconecte para trocar de servidor."}
          </p>
          <div className={styles.actionRow}>
            {!isRevoked ? (
              <Button onClick={() => void backend.refresh()}>Verificar agora</Button>
            ) : null}
            {backend.connectionState === "connected" && !backend.webdav ? (
              <Button disabled={davBusy} onClick={() => void handlePairWebDavStep()}>
                {davBusy ? "Pareando arquivos…" : "Parear arquivos WebDAV"}
              </Button>
            ) : null}
            <Button onClick={() => void handleDisconnect()}>
              {isRevoked ? "Remover credencial local" : "Desconectar"}
            </Button>
          </div>
        </Panel>

        <div className={styles.topGrid}>
          <Panel className={styles.diagnosticsPanel}>
            <p className={styles.sectionEyebrow}>PASTA DE SAVES (WEBDAV)</p>
            <h2 className={styles.sectionTitle}>Arquivos e sincronização</h2>
            <div className={styles.statusTagRow}>
              <Tag tone={backend.webdav ? "success" : "neutral"} dot={Boolean(backend.webdav)}>
                {backend.webdav ? "Pronto para sincronizar" : "Opcional / separado"}
              </Tag>
            </div>
            <p className={styles.diagnosticStatus}>
              {backend.webdav
                ? `Conectado em ${backend.webdav.baseUrl} (${backend.webdav.username}).`
                : "Pareie as credenciais WebDAV para sincronizar jogos neste computador."}
            </p>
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
            {backend.connectionState === "connected" ? (
              <div className={styles.actionRow}>
                <Button
                  tone="accent"
                  disabled={davBusy}
                  onClick={() => void handlePairWebDavStep()}
                >
                  {davBusy
                    ? "Pareando arquivos…"
                    : backend.webdav
                      ? "Renovar acesso WebDAV"
                      : "Tentar parear arquivos novamente"}
                </Button>
                {backend.webdav ? (
                  <LinkButton to="/pc-sync">Configurar Jogos no PC</LinkButton>
                ) : null}
              </div>
            ) : null}
          </Panel>

          <Panel>
            <p className={styles.sectionEyebrow}>APARELHOS CONECTADOS</p>
            <h2 className={styles.sectionTitle}>
              {connectedDevices.length > 0
                ? pluralize(connectedDevices.length, "dispositivo", "dispositivos")
                : "Renovar ou parear"}
            </h2>
            {connectedDevices.length > 0 ? (
              <div className={styles.deviceList}>
                {connectedDevices.slice(0, 5).map((dev) => (
                  <div key={dev.id} className={styles.deviceRow}>
                    <div>
                      <p className={styles.deviceName}>{dev.name}</p>
                      {dev.notes ? <p className={styles.deviceMeta}>{dev.notes}</p> : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.diagnosticStatus}>
                Reemita o pareamento deste computador caso o token tenha expirado ou sido revogado.
              </p>
            )}
            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor="pair-device-name">
                Nome deste dispositivo
              </label>
              <input
                id="pair-device-name"
                type="text"
                maxLength={50}
                placeholder="Meu Desktop"
                value={deviceName}
                onChange={(event) => setDeviceName(event.target.value)}
                className={styles.urlInput}
                disabled={pairingPhase === "waiting" || pairingPhase === "pairing_webdav"}
              />
            </div>
            <div className={styles.actionRow}>
              <Button
                tone="default"
                onClick={() => void handleStartPairing()}
                disabled={pairingPhase === "waiting" || !serverUrl.trim()}
              >
                {pairingPhase === "waiting" ? "Aguardando aprovação…" : "Iniciar novo pareamento"}
              </Button>
            </div>
            {pairingErr ? (
              <Callout tone="error" onDismiss={() => setPairingErr(null)}>
                {pairingErr}
              </Callout>
            ) : null}
            {pairingMsg ? (
              <Callout tone="success" onDismiss={() => setPairingMsg(null)}>
                {pairingMsg}
              </Callout>
            ) : null}
            {pairingPhase === "waiting" && pairingInfo ? (
              <div role="status" aria-live="polite" className={styles.pairingBox}>
                <strong>Código de aprovação</strong>
                <span className={styles.pairingCode}>{pairingInfo.code}</span>
                <a href={pairingInfo.approvalUrl} target="_blank" rel="noreferrer">
                  Abrir página de aprovação manualmente
                </a>
                <div className={styles.actionRow}>
                  <Button onClick={() => void handleCancelPairing()}>Cancelar</Button>
                </div>
              </div>
            ) : null}
          </Panel>
        </div>

        {manualAdvancedBlock}

        {deepLinkPair ? (
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="deeplink-modal-title"
            style={{
              position: "fixed",
              inset: 0,
              background: "rgba(0,0,0,0.68)",
              display: "grid",
              placeItems: "center",
              zIndex: 1000,
              padding: 24,
            }}
          >
            <div style={{ maxWidth: 520, width: "100%" }}>
            <Panel>
              <div style={{ padding: 10, display: "flex", flexDirection: "column", gap: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h2 id="deeplink-modal-title" className={styles.sectionTitle} style={{ fontSize: 20 }}>
                  Conectar este PC ao MemCard?
                </h2>
                <Tag tone="neutral">Via navegador</Tag>
              </div>
              <p className={styles.vaultDescription}>
                Confirme o servidor abaixo para configurar API e WebDAV automaticamente.
              </p>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, padding: 14, borderRadius: 10, border: "1px solid var(--border-default)", background: "var(--surface-panel-elevated)" }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <span className={styles.deviceMeta}>Servidor</span>
                  <code className={styles.diagnosticValue}>{deepLinkPair.server}</code>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <span className={styles.deviceMeta}>Código de uso único</span>
                  <code className={styles.diagnosticValue}>{deepLinkPair.code.slice(0, 4)}-{deepLinkPair.code.slice(4)}</code>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <span className={styles.deviceMeta}>Armazenamento seguro</span>
                  <code className={styles.diagnosticValue}>br.memcard.desktop</code>
                </div>
              </div>
              <p className={styles.deviceMeta}>
                Nenhum segredo ou token trafegou pela URL <code>memcard://</code>.
              </p>
              {deepLinkErr ? <Callout tone="error">{deepLinkErr}</Callout> : null}
              <div className={styles.actionRow} style={{ justifyContent: "flex-end" }}>
                <Button disabled={deepLinkBusy} onClick={() => setDeepLinkPair(null)}>
                  Cancelar
                </Button>
                <Button tone="accent" disabled={deepLinkBusy} onClick={() => void handleConfirmDeepLink()}>
                  {deepLinkBusy ? "Conectando…" : "Conectar agora"}
                </Button>
              </div>
              </div>
            </Panel>
            </div>
          </div>
        ) : null}
      </div>
    </>
  );
}
