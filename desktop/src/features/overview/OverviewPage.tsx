import { useState } from "react";
import { useBackend, useOperationProgress } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner, formatShortTimestamp } from "../../components/ui/DataStateBanner";
import { MetricCard } from "../../components/ui/MetricCard";
import { PageHeader } from "../../components/ui/PageHeader";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { ConnectionStatesRow } from "./components/ConnectionStatesRow";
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
  return `${(mb / 1024).toFixed(1)} GB`;
}

function formatCount(value: number): string {
  return value.toLocaleString("pt-BR");
}

const MOCK_RECENT_ACTIVITY = [
  { id: "a1", title: "Hades II", desc: "Recompilados enviou uma nova versão", time: "há 8 min" },
  { id: "a2", title: "Stardew Valley", desc: "PC sincronizou", time: "há 1 h" },
  { id: "a3", title: "Metroid Dread", desc: "Nativos / Recompilados enviou uma nova versão", time: "ontem" },
] as const;

/** Visão geral — Figma frame `3:2` (Obsidian + Electric Lime). */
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
          title={OVERVIEW_HEADER.title}
          actions={
            <Button onClick={() => openDialog(config.scanDialogId)}>
              Verificar agora
            </Button>
          }
        />
        <div className={styles.content}>
          {config.banner ? <ConnectionBanner config={config.banner} /> : null}

          <div className={styles.kpiGrid}>
            <MetricCard label="Jogos" value="128" />
            <MetricCard label="Versões guardadas" value="1.904" />
            <MetricCard label="Conflitos" value="2" tone="danger" />
            <MetricCard label="Armazenamento" value="62 GB" />
          </div>

          <section className={styles.conflictBanner} role="region" aria-label="Conflitos abertos">
            <div className={styles.conflictBannerCopy}>
              <h2 className={styles.conflictBannerTitle}>2 jogos precisam da sua decisão</h2>
              <p className={styles.conflictBannerBody}>
                Celeste e Hyper Light Drifter têm saves diferentes em dois aparelhos.
              </p>
            </div>
            <LinkButton to="/conflicts" tone="accent">
              Resolver
            </LinkButton>
          </section>

          <section className={styles.activitySection}>
            <h2 className={styles.sectionTitle}>Atividade recente</h2>
            <div className={styles.activityList}>
              {MOCK_RECENT_ACTIVITY.map((item) => (
                <div key={item.id} className={styles.activityRow}>
                  <span className={styles.activityTitle}>{item.title}</span>
                  <span className={styles.activityDesc}>{item.desc}</span>
                  <span className={styles.activityTime}>{item.time}</span>
                </div>
              ))}
            </div>
          </section>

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

  const { operations } = useOperationProgress();
  const recentItems = operations.slice(0, 6);

  return (
    <>
      <PageHeader
        title={OVERVIEW_HEADER.title}
        actions={
          ov ? (
            <Button tone="default" onClick={() => void handleTriggerScan()}>
              Atualizar saves
            </Button>
          ) : undefined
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
            Informe o endereço do painel para começar a sincronizar seus saves.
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
            Atualize sua conexão na tela Conectar para retomar a sincronização.
          </Callout>
        ) : null}

        {scanMsg ? (
          <Callout tone="success" title="Atualização iniciada" onDismiss={() => setScanMsg(null)}>
            {scanMsg}
          </Callout>
        ) : null}

        {ov ? (
          <>
            <div className={styles.kpiGrid}>
              <MetricCard label="Jogos" value={formatCount(ov.gamesCount)} />
              <MetricCard label="Versões guardadas" value={formatCount(ov.versionsCount)} />
              <MetricCard
                label="Conflitos"
                value={formatCount(ov.openConflicts)}
                tone={ov.openConflicts > 0 ? "danger" : "success"}
              />
              <MetricCard label="Armazenamento" value={formatBytes(ov.savesBytes)} />
            </div>

            {ov.openConflicts > 0 ? (
              <section className={styles.conflictBanner} role="region" aria-label="Conflitos abertos">
                <div className={styles.conflictBannerCopy}>
                  <h2 className={styles.conflictBannerTitle}>
                    {ov.openConflicts === 1
                      ? "1 jogo precisa da sua decisão"
                      : `${ov.openConflicts} jogos precisam da sua decisão`}
                  </h2>
                  <p className={styles.conflictBannerBody}>
                    Compare as versões salvas e escolha qual deve permanecer ativa.
                  </p>
                </div>
                <LinkButton to="/conflicts" tone="accent">
                  Resolver
                </LinkButton>
              </section>
            ) : null}

            <section className={styles.activitySection}>
              <h2 className={styles.sectionTitle}>Atividade recente</h2>
              <div className={styles.activityList}>
                {recentItems.length > 0 ? (
                  recentItems.map((op) => (
                    <div key={op.operationId} className={styles.activityRow}>
                      <span className={styles.activityTitle}>{op.kind.replace(/_/g, " ")}</span>
                      <span className={styles.activityDesc}>{op.message ?? op.stage}</span>
                      <span className={styles.activityTime}>
                        {formatShortTimestamp(op.finishedAt ?? op.createdAt)}
                      </span>
                    </div>
                  ))
                ) : (
                  <>
                    <div className={styles.activityRow}>
                      <span className={styles.activityTitle}>Windows (Proton)</span>
                      <span className={styles.activityDesc}>
                        {backend.pcAgent?.lastSyncAt
                          ? `Última sincronização em ${formatShortTimestamp(backend.pcAgent.lastSyncAt)}`
                          : "Sem sincronização recente"}
                        {backend.pcAgent?.pendingCount ? ` · ${backend.pcAgent.pendingCount} pendente(s)` : ""}
                      </span>
                      <span className={styles.activityTime}>
                        {backend.pcAgent?.lastError ? "com alerta" : "ok"}
                      </span>
                    </div>
                    <div className={styles.activityRow}>
                      <span className={styles.activityTitle}>Nativos / Recompilados</span>
                      <span className={styles.activityDesc}>
                        {backend.switchAgent?.games.length ?? 0} jogo(s) detectado(s) neste PC
                      </span>
                      <span className={styles.activityTime}>local</span>
                    </div>
                  </>
                )}
              </div>
            </section>

            <div className={styles.metaBar}>
              <Tag tone={ov.fromCache ? "warning" : ov.dbOk ? "success" : "warning"} dot>
                {ov.fromCache ? "Cache offline" : ov.dbOk ? "Banco OK" : "Degradado"}
              </Tag>
              <span>API {ov.apiVersion ?? "—"}</span>
              <span>·</span>
              <span>Scanner {ov.scannerAlive ? "ativo" : "inativo"}</span>
              <span>·</span>
              <span>Agentes {ov.agentsOnline}/{ov.agentsTotal}</span>
              <span>·</span>
              <span>Jobs {ov.pendingJobs}</span>
              <span>·</span>
              <span>Livre: {formatBytes(ov.diskFreeBytes)}</span>
              {ov.webdavHealth ? (
                <>
                  <span>·</span>
                  <span>WebDAV: {ov.webdavHealth}</span>
                </>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
    </>
  );
}
