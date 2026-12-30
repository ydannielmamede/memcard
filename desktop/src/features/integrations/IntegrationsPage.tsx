import { Fragment, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { ActionMenu } from "../../components/ui/ActionMenu";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import { pluralize } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { RetroArchScanResultDto } from "../../services/types";
import { ConnectPage } from "../connect/ConnectPage";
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
  const [confirmDisconnectDav, setConfirmDisconnectDav] = useState(false);
  const [showServerSetup, setShowServerSetup] = useState(false);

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
          ? `RetroArch detectado: ${pluralize(res.fileCount, "arquivo", "arquivos")} em modo somente leitura.`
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

  const switchGamesCount = backend.switchAgent?.games.length ?? 0;
  const serverConnected = backend.connectionState === "connected";

  return (
    <>
      <PageHeader
        title="Conexões"
        subtitle="Servidor MemCard, pasta na nuvem e integrações deste computador em um só lugar."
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

        {/* Card unificado: Servidor MemCard + Pasta na nuvem */}
        <Panel className={styles.panel}>
          <div className={styles.row} style={{ padding: 0 }}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <h2 className={styles.panelTitle}>Servidor e pasta na nuvem</h2>
                <StatusBadge
                  tone={serverConnected && backend.webdav ? "success" : serverConnected || backend.webdav ? "warning" : "neutral"}
                  label={
                    serverConnected && backend.webdav
                      ? "Conectado"
                      : serverConnected
                        ? "Pasta na nuvem pendente"
                        : backend.webdav
                          ? "Servidor desconectado"
                          : "Não configurado"
                  }
                />
              </div>
              <p className={styles.panelSubtitle}>
                {backend.webdav
                  ? "Sincronização ativa com o servidor MemCard e a pasta na nuvem."
                  : "Conecte o servidor e a pasta na nuvem para sincronizar saves automaticamente."}
              </p>
            </div>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexShrink: 0 }}>
              <Button
                tone={serverConnected && backend.webdav ? "default" : "accent"}
                disabled={pairingBusy}
                onClick={() => void handlePairWebDav()}
              >
                {pairingBusy
                  ? "Aguardando aprovação…"
                  : serverConnected && backend.webdav
                    ? "Verificar conexão"
                    : "Conectar com painel"}
              </Button>
              <ActionMenu
                ariaLabel="Mais opções de servidor e pasta na nuvem"
                items={[
                  {
                    id: "server-setup",
                    icon: "settings",
                    label: showServerSetup
                      ? "Ocultar configuração do servidor"
                      : "Configurar / trocar servidor…",
                    onSelect: () => setShowServerSetup((prev) => !prev),
                  },
                  ...(backend.webdav
                    ? [
                        {
                          id: "repair",
                          icon: "refresh" as const,
                          label: "Reparear pasta na nuvem",
                          disabled: pairingBusy,
                          onSelect: () => void handlePairWebDav(),
                        },
                        {
                          id: "disconnect",
                          icon: "trash" as const,
                          label: "Desconectar pasta na nuvem…",
                          danger: true,
                          dividerBefore: true,
                          description: "Remove a credencial local",
                          onSelect: () => setConfirmDisconnectDav(true),
                        },
                      ]
                    : []),
                ]}
              />
            </div>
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

          <AdvancedDetails title="Avançado (endereço do servidor e configuração manual)">
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className={styles.formGrid}>
                <label style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5, fontWeight: 600, color: "var(--text-primary)" }}>
                  <span>Endereço WebDAV</span>
                  <input
                    id="webdav-url"
                    type="url"
                    placeholder="https://memcard.home.arpa/dav/"
                    value={davUrl}
                    onChange={(e) => setDavUrl(e.target.value)}
                  />
                </label>
                <label style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5, fontWeight: 600, color: "var(--text-primary)" }}>
                  <span>Usuário</span>
                  <input
                    id="webdav-user"
                    type="text"
                    placeholder="daniel"
                    value={davUser}
                    onChange={(e) => setDavUser(e.target.value)}
                  />
                </label>
                <label style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5, fontWeight: 600, color: "var(--text-primary)" }}>
                  <span>Senha (salva no cofre)</span>
                  <input
                    id="webdav-pass"
                    type="password"
                    placeholder="••••••••••••"
                    value={davPass}
                    onChange={(e) => setDavPass(e.target.value)}
                    autoComplete="off"
                  />
                </label>
              </div>
              <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={davAllowHttp}
                  onChange={(e) => setDavAllowHttp(e.target.checked)}
                />
                Permitir HTTP apenas em rede local confiável
              </label>
              <div>
                <Button disabled={!davUrl.trim()} onClick={() => void handleSaveWebDav()}>
                  Testar e salvar
                </Button>
              </div>
            </div>
          </AdvancedDetails>
        </Panel>

        <ConfirmDialog
          open={confirmDisconnectDav}
          title="Desconectar pasta na nuvem?"
          description="Remove a credencial salva neste computador."
          consequence="Os saves já salvos no servidor e neste PC não serão apagados, mas a sincronização direta ficará pausada."
          confirmLabel="Desconectar"
          tone="danger"
          onCancel={() => setConfirmDisconnectDav(false)}
          onConfirm={() => {
            setConfirmDisconnectDav(false);
            void handleDisconnectWebDav();
          }}
        />

        {!serverConnected || showServerSetup ? (
          <ConnectPage embedded />
        ) : null}

        {/* Lista limpa de integrações com StatusBadge SEMPRE à esquerda junto ao título */}
        <Panel className={styles.panel}>
          <h2 className={styles.panelTitle}>Integrações deste computador</h2>

          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 className={styles.rowTitle}>Windows (Proton)</h3>
                <StatusBadge
                  tone={backend.pcAgent?.installed ? "success" : "warning"}
                  label={backend.pcAgent?.installed ? "Ativo" : "Não configurado"}
                />
              </div>
              <p className={styles.rowDescription}>{backend.pcAgent?.message ?? "Verificando…"}</p>
            </div>
            <LinkButton to="/pc-sync">Abrir Este PC</LinkButton>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 className={styles.rowTitle}>Nativos / Recompilados</h3>
                <StatusBadge
                  tone={switchGamesCount === 0 ? "neutral" : backend.switchAgent?.rcloneRemoteConfigured ? "success" : "warning"}
                  label={
                    switchGamesCount === 0
                      ? "Nenhum jogo"
                      : backend.switchAgent?.rcloneRemoteConfigured
                        ? "Ativo"
                        : "Atenção"
                  }
                />
              </div>
              <p className={styles.rowDescription}>
                {switchGamesCount > 0
                  ? `${pluralize(switchGamesCount, "jogo nativo/recompilado encontrado", "jogos nativos/recompilados encontrados")} neste PC.`
                  : "Nenhum jogo nativo ou recompilado encontrado neste computador ainda."}
              </p>
            </div>
            {switchGamesCount === 0 ? (
              <LinkButton to="/pc-sync?expand=recomps">
                Procurar jogos
              </LinkButton>
            ) : (
              <LinkButton to="/pc-sync?expand=recomps">Abrir Nativos / Recompilados</LinkButton>
            )}
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 className={styles.rowTitle}>RetroArch</h3>
                <StatusBadge
                  tone={backend.appStatus?.retroarchDetected ? "success" : "neutral"}
                  label={backend.appStatus?.retroarchDetected ? "Ativo" : "Não configurado"}
                />
              </div>
              <p className={styles.rowDescription}>
                {raResult?.savesDir ??
                  (backend.appStatus?.retroarchDetected
                    ? "Pasta encontrada (somente leitura)."
                    : "Diretório do RetroArch não encontrado neste computador.")}
              </p>
            </div>
            <Button onClick={() => void handleScanRetroArch()}>
              <ActionIcon name="search" size={14} />
              Escanear
            </Button>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 className={styles.rowTitle}>Steam (Engine nativa)</h3>
                <StatusBadge
                  tone={backend.appStatus?.steamDetected ? "success" : "neutral"}
                  label={backend.appStatus?.steamDetected ? "Ativo" : "Não configurado"}
                />
              </div>
              <p className={styles.rowDescription}>
                {backend.steamEnv?.steamRoots.length
                  ? "Atalhos da Steam e lançadores .desktop prontos para sincronização nativa."
                  : "Instalação da Steam ainda não detectada automaticamente."}
              </p>
            </div>
            <LinkButton to="/pc-sync">Abrir Este PC</LinkButton>
          </div>

          <div className={styles.divider} aria-hidden="true" />
          <div className={styles.row}>
            <div className={styles.rowInfo}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 className={styles.rowTitle}>Celular e outros dispositivos</h3>
                <StatusBadge
                  tone={backend.webdav ? "success" : "neutral"}
                  label={backend.webdav ? "Ativo" : "Opcional"}
                />
              </div>
              <p className={styles.rowDescription}>
                Sincronização via pasta na nuvem disponível para Android, iPhone e emuladores.
              </p>
            </div>
          </div>
        </Panel>

        {/* Testes de pasta agrupados em Diagnóstico */}
        <AdvancedDetails title="Diagnóstico (testes de pastas e sobreposição)">
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
              <Button
                disabled={testingSubpath !== null || !backend.webdav}
                onClick={() => void handleTestSubpath("retroarch")}
              >
                {testingSubpath === "retroarch" ? "Testando…" : "Testar pasta RetroArch"}
              </Button>
              <Button
                disabled={testingSubpath !== null || !backend.webdav}
                onClick={() => void handleTestSubpath("standalone")}
              >
                {testingSubpath === "standalone" ? "Testando…" : "Testar pasta Standalone"}
              </Button>
              <Button onClick={() => void handleCheckOverlaps()}>
                Verificar pastas duplicadas
              </Button>
            </div>
            {overlaps.map((ov, idx) => (
              <Callout key={idx} tone="warning">
                {ov.message}
              </Callout>
            ))}
          </div>
        </AdvancedDetails>
      </div>
    </>
  );
}
