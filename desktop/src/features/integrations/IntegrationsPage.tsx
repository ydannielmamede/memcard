import { Fragment, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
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

/** Conexões — Figma frames `11:2` (card WebDAV no topo) + `3:309` (lista limpa). */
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
  const [overlaps, setOverlaps] = useState<Array<{ message: string; pathA: string; pathB: string }>>([]);
  const [testingSubpath, setTestingSubpath] = useState<string | null>(null);

  const handleCheckOverlaps = async () => {
    try {
      const list = await tauriClient.detectSyncOverlaps();
      setOverlaps(list);
      if (list.length === 0) {
        setMsg("Nenhuma sobreposição de pastas detectada entre clientes.");
      }
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  };

  const handleTestSubpath = async (subpath: string) => {
    setTestingSubpath(subpath);
    setErrMsg(null);
    setMsg(null);
    try {
      const res = await tauriClient.testWebDavSubpath(subpath);
      setMsg(res.ok ? `Conexão /${subpath}/ OK: ${res.message}` : res.message);
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    } finally {
      setTestingSubpath(null);
    }
  };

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
                  <Tag tone={row.statusLabel.includes("Desligado") ? "neutral" : "success"}>
                    {row.statusLabel}
                  </Tag>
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
        subtitle="Gerencie a pasta de saves WebDAV e as integrações detectadas neste computador."
      />
      <div className={styles.content}>
        {errMsg ? (
          <Callout tone="error" onDismiss={() => setErrMsg(null)}>
            {errMsg}
          </Callout>
        ) : null}
        {msg ? (
          <Callout tone="success" onDismiss={() => setMsg(null)}>
            {msg}
          </Callout>
        ) : null}

        {/* Frame 11:2 — Card WebDAV no topo */}
        <Panel className={styles.panel}>
          <div className={styles.row} style={{ padding: 0 }}>
            <div className={styles.rowInfo}>
              <h2 className={styles.panelTitle}>Pasta de saves (WebDAV)</h2>
              <p className={styles.panelSubtitle}>
                {backend.webdav
                  ? `Conectado em ${backend.webdav.baseUrl} (${backend.webdav.username})`
                  : "Ainda não configurado — também pode ser feito direto na tela Conectar."}
              </p>
            </div>
            <Tag tone={backend.webdav ? "success" : "neutral"} dot={Boolean(backend.webdav)}>
              {backend.webdav ? "Conectado" : "Não configurado"}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
            <Button tone="accent" disabled={pairingBusy} onClick={() => void handlePairWebDav()}>
              {pairingBusy ? "Aguardando aprovação…" : "Conectar com painel"}
            </Button>
            {pairingApprovalUrl && !pairingBusy ? (
              <Button onClick={() => void handlePairWebDav()}>Gerar novo código</Button>
            ) : null}
            <Button
              disabled={testingSubpath !== null || !backend.webdav}
              onClick={() => void handleTestSubpath("retroarch")}
            >
              {testingSubpath === "retroarch" ? "Testando…" : "Testar /retroarch/"}
            </Button>
            <Button
              disabled={testingSubpath !== null || !backend.webdav}
              onClick={() => void handleTestSubpath("standalone")}
            >
              {testingSubpath === "standalone" ? "Testando…" : "Testar /standalone/"}
            </Button>
            <Button onClick={() => void handleCheckOverlaps()}>Verificar pastas duplicadas</Button>
            {backend.webdav ? (
              <Button tone="danger" onClick={() => void handleDisconnectWebDav()}>
                Desconectar WebDAV
              </Button>
            ) : null}
          </div>

          {pairingCode ? (
            <div role="status" className={styles.pairingBox}>
              <span>Código de pareamento</span>
              <span className={styles.pairingCode}>{pairingCode}</span>
              {pairingApprovalUrl ? (
                <a href={pairingApprovalUrl} target="_blank" rel="noreferrer">
                  Abrir aprovação no painel
                </a>
              ) : null}
              <p className={styles.panelSubtitle}>
                Confirme no painel para conectar sem digitar comandos. Código expira em até 5 minutos.
              </p>
            </div>
          ) : null}

          {overlaps.map((ov, idx) => (
            <Callout key={idx} tone="warning">
              {ov.message}
            </Callout>
          ))}

          <AdvancedDetails title="Configuração manual WebDAV">
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className={styles.formGrid}>
                <input
                  type="url"
                  placeholder="https://memcard.home.arpa/dav/"
                  value={davUrl}
                  onChange={(e) => setDavUrl(e.target.value)}
                />
                <input
                  type="text"
                  placeholder="Usuário WebDAV"
                  value={davUser}
                  onChange={(e) => setDavUser(e.target.value)}
                />
                <input
                  type="password"
                  placeholder="Senha WebDAV (salva no keyring)"
                  value={davPass}
                  onChange={(e) => setDavPass(e.target.value)}
                  autoComplete="off"
                />
              </div>
              <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={davAllowHttp}
                  onChange={(e) => setDavAllowHttp(e.target.checked)}
                />
                Permitir HTTP apenas em rede local
              </label>
              <div>
                <Button tone="accent" disabled={!davUrl.trim()} onClick={() => void handleSaveWebDav()}>
                  Testar e salvar WebDAV
                </Button>
              </div>
            </div>
          </AdvancedDetails>
        </Panel>

        {/* Frame 3:309 — Lista limpa de integrações */}
        <Panel className={styles.panel}>
          <h2 className={styles.panelTitle}>Integrações deste computador</h2>

          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Windows (Proton)</h3>
              <p className={styles.rowDescription}>{backend.pcAgent?.message ?? "Verificando…"}</p>
            </div>
            <Tag tone={backend.pcAgent?.installed ? "success" : "warning"} dot>
              {backend.pcAgent?.installed ? "Pronto" : "Ausente"}
            </Tag>
            <LinkButton to="/pc-sync">Abrir</LinkButton>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Nativos / Recompilados</h3>
              <p className={styles.rowDescription}>
                {backend.switchAgent?.installed
                  ? `${backend.switchAgent.games.length} jogo(s) nativo(s)/recompilado(s) encontrados neste PC (sem Proton)`
                  : "Sincronize saves e troque de perfil em jogos Linux nativos e recompilados (sem Proton)."}
              </p>
            </div>
            <Tag
              dot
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
            <LinkButton to="/pc-sync?tab=recomps">Abrir Nativos / Recompilados</LinkButton>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>RetroArch (somente leitura)</h3>
              <p className={styles.rowDescription}>
                {raResult?.savesDir ??
                  (backend.appStatus?.retroarchDetected
                    ? "Pasta detectada — use Cloud Sync nativo apontando para /retroarch/."
                    : "Não detectado")}
              </p>
            </div>
            <Tag tone={backend.appStatus?.retroarchDetected ? "success" : "neutral"} dot={Boolean(backend.appStatus?.retroarchDetected)}>
              {backend.appStatus?.retroarchDetected ? "Detectado" : "Ausente"}
            </Tag>
            <Button onClick={() => void handleScanRetroArch()}>Escanear saves</Button>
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
            <Tag
              dot
              tone={
                backend.srm?.srmRunning
                  ? "warning"
                  : backend.appStatus?.srmDetected
                    ? "success"
                    : "neutral"
              }
            >
              {backend.srm?.srmRunning
                ? "Aberto"
                : backend.appStatus?.srmDetected
                  ? "Encontrado"
                  : "Ausente"}
            </Tag>
            <LinkButton to="/steam-srm">Abrir</LinkButton>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Android, iPhone e emuladores standalone</h3>
              <p className={styles.rowDescription}>
                Use um cliente WebDAV compatível apontando para <code>/standalone/</code>,{" "}
                <code>/retroarch/</code> ou <code>/jksv/</code>.
              </p>
            </div>
            <Tag tone={backend.webdav ? "success" : "neutral"} dot={Boolean(backend.webdav)}>
              {backend.webdav ? "WebDAV ativo" : "Opcional"}
            </Tag>
          </div>
        </Panel>
      </div>
    </>
  );
}
