import { Fragment, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { RetroArchScanResultDto } from "../../services/types";
import {
  INTEGRATIONS_PANEL_SUBTITLE,
  INTEGRATIONS_PANEL_TITLE,
  INTEGRATIONS_ROWS,
} from "./mocks/integrationsData";
import styles from "./IntegrationsPage.module.css";

/**
 * Outras integrações. Frame Figma: 2:549.
 */
export function IntegrationsPage(_props: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const [raResult, setRaResult] = useState<RetroArchScanResultDto | null>(null);
  const [davUrl, setDavUrl] = useState(backend.webdav?.baseUrl ?? "");
  const [davUser, setDavUser] = useState(backend.webdav?.username ?? "");
  const [davPass, setDavPass] = useState("");
  const [pairingCode, setPairingCode] = useState<string | null>(null);
  const [pairingApprovalUrl, setPairingApprovalUrl] = useState<string | null>(null);
  const [pairingBusy, setPairingBusy] = useState(false);
  const [davAllowHttp, setDavAllowHttp] = useState(
    backend.webdav?.allowInsecureLocalHttp ?? backend.settings.allowInsecureLocalHttp,
  );
  const [msg, setMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="SINCRONIZAÇÃO"
          title="Conexões"
          subtitle="Gerencie suas conexões opcionais com dispositivos e serviços."
        />
        <Panel className={styles.panel}>
          <h2 className={styles.panelTitle}>{INTEGRATIONS_PANEL_TITLE}</h2>
          <p className={styles.panelSubtitle}>{INTEGRATIONS_PANEL_SUBTITLE}</p>
          {INTEGRATIONS_ROWS.map((row) => {
            const { action } = row;
            return (
              <Fragment key={row.id}>
                <div className={styles.divider} aria-hidden="true" />
                <div className={styles.row}>
                  <div className={styles.rowInfo}>
                    <h3 className={styles.rowTitle}>{row.name}</h3>
                    <p className={styles.rowDescription}>{row.description}</p>
                  </div>
                  <Tag tone="success">{row.statusLabel}</Tag>
                  {action.kind === "link" ? (
                    <LinkButton to={action.to} className={styles.selectionAction}>
                      {row.actionLabel}
                    </LinkButton>
                  ) : (
                    <Button
                      className={styles.selectionAction}
                      onClick={() => openDialog(action.id)}
                    >
                      {row.actionLabel}
                    </Button>
                  )}
                  <Tag tone="neutral">{row.scopeLabel}</Tag>
                </div>
              </Fragment>
            );
          })}
        </Panel>
      </>
    );
  }

  const handleScanRetroArch = async () => {
    setErrMsg(null);
    setMsg(null);
    try {
      const res = await tauriClient.scanRetroArchLocal();
      setRaResult(res);
      setMsg(
        res.found
          ? `RetroArch detectado: ${res.fileCount} arquivo(s) em modo somente leitura.`
          : "Diretório de saves do RetroArch não encontrado.",
      );
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  const handleSaveWebDav = async () => {
    setErrMsg(null);
    setMsg(null);
    try {
      if (backend.settings.allowInsecureLocalHttp !== davAllowHttp) {
        await backend.updateSettings({ ...backend.settings, allowInsecureLocalHttp: davAllowHttp });
      }
      const res = await tauriClient.saveAndTestWebDav(
        davUrl.trim(),
        davUser.trim(),
        davPass,
        davAllowHttp,
      );
      setDavPass("");
      setMsg(res.message);
      await backend.refresh();
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  const handlePairWebDav = async () => {
    setErrMsg(null);
    setMsg(null);
    setPairingBusy(true);
    try {
      if (backend.connectionState === "connected") {
        const res = await tauriClient.pairWebDavFromPanel();
        setMsg(res.ok ? "Credencial WebDAV pareada e salva no chaveiro do sistema." : res.message);
        await backend.refresh();
        return;
      }
      const pairing = await tauriClient.startWebDavPairing("MemCard Desktop");
      setPairingCode(pairing.code);
      setPairingApprovalUrl(pairing.approvalUrl);
      setMsg("Aprove o pareamento no painel. Esta tela verifica a aprovação automaticamente.");
      const secret = pairing.pollingSecret;
      for (let attempt = 0; attempt < 150; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
        const result = await tauriClient.pollWebDavPairing(secret);
        if (result) {
          setPairingCode(null);
          setPairingApprovalUrl(null);
          setMsg("Painel conectado. Credencial WebDAV salva no chaveiro do sistema.");
          await backend.refresh();
          return;
        }
      }
      setErrMsg("Pareamento expirou. Inicie novamente para gerar outro código.");
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    } finally {
      setPairingBusy(false);
    }
  };

  const handleDisconnectWebDav = async () => {
    setErrMsg(null);
    setMsg(null);
    try {
      await tauriClient.disconnectWebDav();
      setMsg("WebDAV desconectado e credencial removida.");
      await backend.refresh();
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="SINCRONIZAÇÃO"
        title="Conexões"
        subtitle="Veja o status das integrações neste PC e ajuste a pasta de arquivos do servidor."
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {errMsg ? (
          <Panel>
            <p role="alert" style={{ color: "var(--danger, #f87171)" }}>{errMsg}</p>
          </Panel>
        ) : null}
        {msg ? (
          <Panel>
            <p role="status" style={{ color: "var(--success, #4ade80)" }}>{msg}</p>
          </Panel>
        ) : null}

        <Panel className={styles.panel}>
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>RetroArch (somente leitura)</h3>
              <p className={styles.rowDescription}>
                {raResult?.savesDir ?? (backend.appStatus?.retroarchDetected ? "Pasta detectada" : "Não detectado")}
              </p>
            </div>
            <Tag tone={backend.appStatus?.retroarchDetected ? "success" : "neutral"}>
              {backend.appStatus?.retroarchDetected ? "Detectado" : "Ausente"}
            </Tag>
            <Button onClick={() => void handleScanRetroArch()}>Escanear saves</Button>
            <Tag tone="neutral">No PC local</Tag>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Nintendo Switch</h3>
              <p className={styles.rowDescription}>
                {backend.switchAgent?.installed
                  ? `${backend.switchAgent.games.length} recomp(s) encontrados neste PC`
                  : "Sincronize saves e troque de perfil entre Switch e Recomps nativos no PC."}
              </p>
            </div>
            <Tag
              tone={
                backend.switchAgent?.rcloneRemoteConfigured
                  ? "success"
                  : backend.switchAgent?.installed
                    ? "warning"
                    : "neutral"
              }
            >
              {backend.switchAgent?.rcloneRemoteConfigured
                ? "Conectado"
                : backend.switchAgent?.installed
                  ? "Configurar"
                  : "Pendente"}
            </Tag>
            <LinkButton to="/pc-sync?tab=recomps" className={styles.selectionAction}>
              Abrir Switch Recomps
            </LinkButton>
            <Tag tone="neutral">No PC local</Tag>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Biblioteca Steam</h3>
              <p className={styles.rowDescription}>
                {backend.srm?.srmUserDataDirs.length
                  ? "Gerenciador de atalhos encontrado neste PC."
                  : "Gerenciador de atalhos não encontrado automaticamente."}
              </p>
            </div>
            <Tag tone={backend.srm?.srmRunning ? "warning" : backend.appStatus?.srmDetected ? "success" : "neutral"}>
              {backend.srm?.srmRunning ? "Aberto" : backend.appStatus?.srmDetected ? "Encontrado" : "Ausente"}
            </Tag>
            <LinkButton to="/steam-srm">Abrir</LinkButton>
            <Tag tone="neutral">No PC local</Tag>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Jogos de PC</h3>
              <p className={styles.rowDescription}>{backend.pcAgent?.message ?? "Verificando…"}</p>
            </div>
            <Tag tone={backend.pcAgent?.installed ? "success" : "warning"}>
              {backend.pcAgent?.installed ? "Pronto" : "Ausente"}
            </Tag>
            <LinkButton to="/pc-sync">Abrir</LinkButton>
            <Tag tone="neutral">Híbrido</Tag>
          </div>
        </Panel>

        <Panel>
          <h2 className={styles.panelTitle}>Pasta de saves (WebDAV)</h2>
          <p className={styles.panelSubtitle}>
            {backend.webdav
              ? `Conectado em ${backend.webdav.baseUrl}`
              : "Ainda não configurado — também pode ser feito direto na tela Conectar."}
          </p>
          <div style={{ display: "grid", gap: 10, maxWidth: 520, marginTop: 12 }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Button tone="accent" disabled={pairingBusy} onClick={() => void handlePairWebDav()}>
                {pairingBusy ? "Aguardando aprovação…" : "Conectar com painel"}
              </Button>
              {pairingApprovalUrl && !pairingBusy ? (
                <Button onClick={() => void handlePairWebDav()}>Gerar novo código</Button>
              ) : null}
            </div>
            {pairingCode ? (
              <div role="status" style={{ padding: 12, border: "1px solid var(--border)", borderRadius: 8 }}>
                <strong>Código de pareamento: {pairingCode}</strong>
                {pairingApprovalUrl ? (
                  <p><a href={pairingApprovalUrl} target="_blank" rel="noreferrer">Abrir aprovação no painel</a></p>
                ) : null}
                <p className={styles.panelSubtitle}>Confirme no painel para conectar sem digitar comandos. Código expira em até 5 minutos.</p>
              </div>
            ) : null}
            <input
              type="url"
              placeholder="https://memcard.home.arpa/dav/"
              value={davUrl}
              onChange={(e) => setDavUrl(e.target.value)}
              style={{
                padding: "8px 10px",
                borderRadius: 6,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <input
              type="text"
              placeholder="Usuário WebDAV"
              value={davUser}
              onChange={(e) => setDavUser(e.target.value)}
              style={{
                padding: "8px 10px",
                borderRadius: 6,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <input
              type="password"
              placeholder="Senha WebDAV (salva no keyring)"
              value={davPass}
              onChange={(e) => setDavPass(e.target.value)}
              autoComplete="off"
              style={{
                padding: "8px 10px",
                borderRadius: 6,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
              <input
                type="checkbox"
                checked={davAllowHttp}
                onChange={(e) => setDavAllowHttp(e.target.checked)}
              />
              Permitir HTTP apenas em rede local
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <Button tone="accent" disabled={!davUrl.trim()} onClick={() => void handleSaveWebDav()}>
                Testar e salvar WebDAV
              </Button>
              {backend.webdav ? (
                <Button onClick={() => void handleDisconnectWebDav()}>Desconectar WebDAV</Button>
              ) : null}
            </div>
          </div>
        </Panel>

        <Panel>
          <h2 className={styles.panelTitle}>Integrações candidatas (não suportadas nesta versão)</h2>
          <p className={styles.panelSubtitle}>
            SteamGridDB automático (requer chave própria), cloud saves nativos de Epic/GOG/Heroic/Lutris
            e sincronização Android direta permanecem apenas documentados como candidatos.
          </p>
        </Panel>
      </div>
    </>
  );
}
