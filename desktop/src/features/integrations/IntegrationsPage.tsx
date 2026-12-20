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
  const [davAllowHttp, setDavAllowHttp] = useState(
    backend.webdav?.allowInsecureLocalHttp ?? backend.settings.allowInsecureLocalHttp,
  );
  const [msg, setMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="INTEGRAÇÕES"
          title="Outras integrações"
          subtitle="Gerencie conexões opcionais com seus dispositivos e serviços."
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
        eyebrow="INTEGRAÇÕES"
        title="Outras integrações"
        subtitle="Status real das integrações locais confirmadas e configuração WebDAV."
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
              <h3 className={styles.rowTitle}>Nintendo Switch / JKSV (switch-pc-sync)</h3>
              <p className={styles.rowDescription}>
                {backend.switchAgent?.installed
                  ? `${backend.switchAgent.games.length} jogo(s) mapeado(s)/descoberto(s) · remote ${backend.switchAgent.remoteName}:`
                  : "Agente PC ↔ JKSV disponível na aba Switch e JKSV."}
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
                ? "Configurado"
                : backend.switchAgent?.installed
                  ? "Configurar"
                  : "Pendente"}
            </Tag>
            <LinkButton to="/switch-sync" className={styles.selectionAction}>
              Gerenciar Switch e JKSV
            </LinkButton>
            <Tag tone="neutral">No PC local</Tag>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Steam e Steam ROM Manager</h3>
              <p className={styles.rowDescription}>
                {backend.srm?.srmUserDataDirs.length
                  ? `${backend.srm.srmUserDataDirs.length} diretório(s) SRM detectado(s)`
                  : "SRM não detectado automaticamente."}
              </p>
            </div>
            <Tag tone={backend.srm?.srmRunning ? "warning" : backend.appStatus?.srmDetected ? "success" : "neutral"}>
              {backend.srm?.srmRunning ? "SRM aberto" : backend.appStatus?.srmDetected ? "Detectado" : "Ausente"}
            </Tag>
            <LinkButton to="/steam-srm">Gerenciar</LinkButton>
            <Tag tone="neutral">No PC local</Tag>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <h3 className={styles.rowTitle}>Agente de PC (Ludusavi + WebDAV)</h3>
              <p className={styles.rowDescription}>{backend.pcAgent?.message ?? "Verificando…"}</p>
            </div>
            <Tag tone={backend.pcAgent?.installed ? "success" : "warning"}>
              {backend.pcAgent?.source === "bundled" ? "Embutido" : backend.pcAgent?.installed ? "Instalado" : "Ausente"}
            </Tag>
            <LinkButton to="/pc-sync">Abrir</LinkButton>
            <Tag tone="neutral">Híbrido</Tag>
          </div>
        </Panel>

        <Panel>
          <h2 className={styles.panelTitle}>WebDAV (opcional para sync de PC)</h2>
          <p className={styles.panelSubtitle}>
            Status: {backend.webdav ? `${backend.webdav.status} (${backend.webdav.baseUrl})` : "não configurado"}
          </p>
          <div style={{ display: "grid", gap: 10, maxWidth: 520, marginTop: 12 }}>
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
