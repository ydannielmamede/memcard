import { useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { ConnectionStatesRow } from "./components/ConnectionStatesRow";
import { DevicesAndStorageRow } from "./components/DevicesAndStorageRow";
import { OperationsRow } from "./components/OperationsRow";
import { ScannerAlertBanner } from "./components/ScannerAlertBanner";
import { ServerHeroCard } from "./components/ServerHeroCard";
import {
  OVERVIEW_HEADER,
  getOverviewVariantConfig,
  resolveOverviewVariant,
} from "./mocks/overviewData";
import styles from "./OverviewPage.module.css";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

/**
 * Visão geral. Frames Figma: 2:75 (default), 2:1761 (offline), 2:1943 (expired),
 * 2:2633 (compact via UiPrefs), 2:3358 (light via UiPrefs).
 */
export function OverviewPage({ variant }: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const [refreshing, setRefreshing] = useState(false);
  const [scanMsg, setScanMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  if (!backend.isTauri) {
    const resolved = resolveOverviewVariant(variant);
    const config = getOverviewVariantConfig(resolved);
    return (
      <>
        <PageHeader
          eyebrow={OVERVIEW_HEADER.eyebrow}
          title={OVERVIEW_HEADER.title}
          subtitle={OVERVIEW_HEADER.subtitle}
        />
        <div className={styles.content}>
          {config.banner ? <ConnectionBanner config={config.banner} /> : null}
          <ServerHeroCard
            statusLabel={config.heroStatusLabel}
            forceCompact={resolved === "compact"}
            forceLight={resolved === "light"}
          />
          <ScannerAlertBanner dialogId={config.scanDialogId} />
          <OperationsRow />
          <DevicesAndStorageRow />
          <ConnectionStatesRow
            offlineLinkActive={config.offlineLinkActive}
            expiredLinkActive={config.expiredLinkActive}
          />
        </div>
      </>
    );
  }

  const ov = backend.overview;

  const handleRefresh = async () => {
    setRefreshing(true);
    setActionErr(null);
    await backend.refreshOverview(true);
    setRefreshing(false);
  };

  const handleTriggerScan = async () => {
    setActionErr(null);
    setScanMsg(null);
    try {
      const op = await tauriClient.triggerScan({ full: false, notify: true });
      const msg = op.message ?? "Atualização de saves iniciada no servidor.";
      setScanMsg(msg);
      toast.success(msg);
      await backend.refreshOverview(true);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow={OVERVIEW_HEADER.eyebrow}
        title={OVERVIEW_HEADER.title}
        subtitle={
          backend.serverProfile
            ? `Dados em tempo real de ${backend.serverProfile.baseUrl}.`
            : "Conecte um servidor MemCard para visualizar jogos, conflitos e tarefas."
        }
      />
      <div className={styles.content}>
        {backend.connectionState === "disconnected" ? (
          <Callout
            tone="info"
            title="Nenhum servidor conectado"
            actions={
              <LinkButton to="/connect" tone="accent">
                Conectar ao MemCard
              </LinkButton>
            }
          >
            Informe o endereço e a chave de acesso para começar a sincronizar seus saves.
          </Callout>
        ) : (
          <DataStateBanner
            loading={refreshing || !backend.ready}
            error={actionErr ?? backend.lastError?.message ?? null}
            fromCache={Boolean(ov?.fromCache)}
            fetchedAt={ov?.fetchedAt ?? null}
            onRefresh={() => void handleRefresh()}
          />
        )}

        {backend.connectionState === "expired" ? (
          <Callout
            tone="warning"
            title="Acesso expirado ou revogado"
            actions={
              <LinkButton to="/connect" tone="accent">
                Renovar conexão
              </LinkButton>
            }
          >
            Atualize sua chave de acesso na tela Conectar para retomar a sincronização.
          </Callout>
        ) : null}

        {scanMsg ? (
          <Callout tone="success" title="Atualização iniciada" onDismiss={() => setScanMsg(null)}>
            {scanMsg}
          </Callout>
        ) : null}

        {ov ? (
          <>
            <Panel>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
                <div>
                  <h2>{ov.serverUrl ?? backend.serverProfile?.baseUrl ?? "Servidor MemCard"}</h2>
                  <p>
                    API {ov.apiVersion ?? "—"} · Banco {ov.dbOk ? "OK" : "Degradado"} · Scanner{" "}
                    {ov.scannerAlive ? "ativo" : "inativo"}
                    {ov.scannerVersion ? ` (v${ov.scannerVersion})` : ""}
                    {ov.webdavHealth ? ` · WebDAV: ${ov.webdavHealth}` : ""}
                    {ov.lastBackupStatus ? ` · Backup: ${ov.lastBackupStatus}` : ""}
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <Tag tone={ov.fromCache ? "warning" : ov.dbOk ? "success" : "warning"}>
                    {ov.fromCache ? "Cache offline" : ov.dbOk ? "✓ Online" : "Degradado"}
                  </Tag>
                  <Button tone="accent" onClick={() => void handleTriggerScan()}>
                    Atualizar saves
                  </Button>
                </div>
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
                  gap: 12,
                  marginTop: 16,
                }}
              >
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Jogos</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{ov.gamesCount}</div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Versões</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{ov.versionsCount}</div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Conflitos abertos</div>
                  <div
                    style={{
                      fontSize: 22,
                      fontWeight: 700,
                      color: ov.openConflicts > 0 ? "var(--text-warning)" : "var(--text-success)",
                    }}
                  >
                    {ov.openConflicts}
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Jobs pendentes</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{ov.pendingJobs}</div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Agentes online</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>
                    {ov.agentsOnline}/{ov.agentsTotal}
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Saves</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{formatBytes(ov.savesBytes)}</div>
                </div>
                <div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Espaço livre</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{formatBytes(ov.diskFreeBytes)}</div>
                </div>
              </div>
              <p style={{ marginTop: 12, fontSize: 12, color: "var(--text-muted)" }}>
                Windows (Proton): {backend.pcAgent?.lastSyncAt ?? "sem sync recente"}
                {backend.pcAgent?.lastError ? ` · erro: ${backend.pcAgent.lastError}` : ""}
                {backend.pcAgent?.pendingCount ? ` · pendentes: ${backend.pcAgent.pendingCount}` : ""}
                {" · "}Nativos / Recompilados: {backend.switchAgent?.games.length ?? 0} jogo(s)
              </p>
            </Panel>

            <Panel>
              <h3>Atalhos</h3>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
                <LinkButton to="/games">Ver jogos</LinkButton>
                <LinkButton to="/conflicts">Abrir conflitos ({ov.openConflicts})</LinkButton>
                <LinkButton to="/pc-sync">Sincronização de PC</LinkButton>
                <LinkButton to="/storage">Armazenamento e tarefas</LinkButton>
                <LinkButton to="/settings">Configurações e segurança</LinkButton>
              </div>
            </Panel>
          </>
        ) : null}
      </div>
    </>
  );
}
