import { useCallback, useEffect, useMemo, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { MetricCard } from "../../components/ui/MetricCard";
import { PageHeader } from "../../components/ui/PageHeader";
import { Tag } from "../../components/ui/Tag";
import { pluralize } from "../../services/formatters";
import {
  mapErrorCodeToDialogId,
  normalizeCommandError,
  tauriClient,
} from "../../services/tauriClient";
import type {
  ConflictDto,
  GameSummaryDto,
  GameSyncComparisonDto,
} from "../../services/types";
import { TimelineIcon } from "../games/components/TimelineIcons";
import { AttentionBanner } from "./components/AttentionBanner";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { ConnectionStatesRow } from "./components/ConnectionStatesRow";
import { RecentGamesActivityList } from "./components/RecentGamesActivityList";
import { ThisPcReadinessCard } from "./components/ThisPcReadinessCard";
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

function normalizeGameKey(raw: string): string {
  return raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[:_\-/]+/g, " ")
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

const MOCK_RECENT_ACTIVITY = [
  { id: "a1", title: "Hades II", desc: "Servidor recebeu nova versão · há 8 min", time: "há 8 min" },
  { id: "a2", title: "Stardew Valley", desc: "Local sincronizado · há 1 h", time: "há 1 h" },
  { id: "a3", title: "Metroid Dread", desc: "Local · ontem", time: "ontem" },
] as const;

/** Visão geral — Central de prontidão (Figma frames `76:2`, `76:206`, `79:82`). */
export function OverviewPage({ variant }: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const [refreshing, setRefreshing] = useState(false);
  const [recentGames, setRecentGames] = useState<GameSummaryDto[]>([]);
  const [recentLoading, setRecentLoading] = useState(false);
  const [comparisons, setComparisons] = useState<Record<number, GameSyncComparisonDto>>({});
  const [openConflictsList, setOpenConflictsList] = useState<ConflictDto[]>([]);
  const [updateVersion, setUpdateVersion] = useState<string | null>(null);
  const [busyGameId, setBusyGameId] = useState<number | null>(null);
  const [syncingPending, setSyncingPending] = useState(false);
  const [syncingAll, setSyncingAll] = useState(false);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const loadFeed = useCallback(async () => {
    if (!backend.isTauri || !backend.serverProfile) return;
    if (backend.connectionState === "disconnected" || backend.connectionState === "keyring_locked") {
      return;
    }
    setRecentLoading(true);
    try {
      const [gamesRes, conflictsRes] = await Promise.allSettled([
        tauriClient.listGames({ sort: "recent", page: 1, perPage: 6 }),
        tauriClient.listConflicts("open"),
      ]);

      if (conflictsRes.status === "fulfilled" && conflictsRes.value) {
        setOpenConflictsList(conflictsRes.value.conflicts ?? []);
      }

      if (gamesRes.status === "fulfilled" && gamesRes.value) {
        const list = gamesRes.value.games ?? [];
        setRecentGames(list);
        if (list.length > 0) {
          try {
            const probes = list.map((g) => ({
              gameId: g.id,
              name: g.name,
              platform: g.platform,
              openConflicts: g.openConflicts,
              latestVersionId: g.latestVersionId ?? null,
              latestFilename: g.latestFilename ?? null,
              latestRelativePath: g.latestRelativePath ?? null,
              latestModifiedAt: g.lastModified,
              latestSize: g.latestSize ?? null,
              latestSha256: g.latestSha256 ?? null,
              latestDevice: g.latestDevice ?? null,
            }));
            const results = await tauriClient.getGamesLocalSyncStatuses(probes);
            const map: Record<number, GameSyncComparisonDto> = {};
            for (const item of results ?? []) {
              if (item && typeof item.gameId === "number") {
                map[item.gameId] = item;
              }
            }
            setComparisons(map);
          } catch {
            // Falha não-fatal: mantém estado vindo do servidor.
          }
        } else {
          setComparisons({});
        }
      }
    } finally {
      setRecentLoading(false);
    }
  }, [backend.connectionState, backend.isTauri, backend.serverProfile]);

  useEffect(() => {
    if (!backend.isTauri || !backend.serverProfile) return;
    void loadFeed();
  }, [backend.isTauri, backend.serverProfile, backend.overview?.fetchedAt, loadFeed]);

  useEffect(() => {
    if (!backend.isTauri || !backend.settings.autoCheckUpdates) return;
    let active = true;
    void tauriClient
      .checkAppUpdate()
      .then((res) => {
        if (!active) return;
        setUpdateVersion(res.updateAvailable && res.latestVersion ? res.latestVersion : null);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [backend.isTauri, backend.settings.autoCheckUpdates]);

  const conflictGameNames = useMemo(() => {
    const names = Array.from(
      new Set(openConflictsList.map((c) => c.gameName).filter(Boolean)),
    );
    return names;
  }, [openConflictsList]);

  const { pendingDownloadGames, pendingUploadGames } = useMemo(() => {
    const downloads: GameSummaryDto[] = [];
    const uploads: GameSummaryDto[] = [];
    for (const g of recentGames) {
      if (g.openConflicts > 0) continue;
      const st = comparisons[g.id]?.state;
      if (st === "server_ahead") downloads.push(g);
      else if (st === "local_ahead" || st === "local_only") uploads.push(g);
    }
    return { pendingDownloadGames: downloads, pendingUploadGames: uploads };
  }, [comparisons, recentGames]);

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
            <MetricCard label="Jogos" value="128" to="/games" />
            <MetricCard label="Versões guardadas" value="1.904" to="/games" />
            <MetricCard label="Conflitos" value="2" tone="danger" to="/conflicts" />
            <MetricCard label="Armazenamento" value="62 GB" to="/storage" />
          </div>

          <section className={styles.conflictBanner} role="region" aria-label="Conflitos abertos">
            <div className={styles.conflictBannerCopy}>
              <h2 className={styles.conflictBannerTitle}>2 jogos precisam da sua decisão</h2>
              <p className={styles.conflictBannerBody}>
                Celeste e Hyper Light Drifter têm saves diferentes entre local e servidor.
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
  const openConflictsCount = Math.max(ov?.openConflicts ?? 0, openConflictsList.length);
  const totalPendingCount = pendingDownloadGames.length + pendingUploadGames.length;
  const webdavMissing = Boolean(
    backend.serverProfile &&
      !backend.webdav &&
      ((backend.pcAgent?.games.length ?? 0) > 0 || (backend.switchAgent?.games.length ?? 0) > 0),
  );
  const isCalmReady =
    backend.connectionState === "connected" &&
    openConflictsCount === 0 &&
    totalPendingCount === 0 &&
    !webdavMissing &&
    !updateVersion;

  const findMatchedSwitchGame = (game: GameSummaryDto) => {
    const key = normalizeGameKey(game.name);
    return (
      backend.switchAgent?.games.find(
        (sg) =>
          normalizeGameKey(sg.name) === key || normalizeGameKey(sg.jksvFolder) === key,
      ) ?? null
    );
  };

  const findMatchedPcGame = (game: GameSummaryDto) => {
    const key = normalizeGameKey(game.name);
    return (
      backend.pcAgent?.games.find((pg) => normalizeGameKey(pg.name) === key) ?? null
    );
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    setActionErr(null);
    setFeedbackMsg(null);
    await Promise.all([backend.revalidateServer(), loadFeed()]);
    setRefreshing(false);
  };

  const handleQuickPull = async (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => {
    setBusyGameId(game.id);
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      const sw = cmp?.local?.source === "switch_agent" ? findMatchedSwitchGame(game) : null;
      const pc = findMatchedPcGame(game);
      if (sw && backend.switchAgent?.installed) {
        const op = await tauriClient.forcePullSwitchGame(sw.name);
        const msg = op.message ?? `Save de "${game.name}" baixado para o local.`;
        setFeedbackMsg(msg);
        toast.success(msg);
      } else {
        const op = await tauriClient.forcePullPcGame(pc?.name ?? game.name);
        const msg = op.message ?? `Save de "${game.name}" baixado para o local.`;
        setFeedbackMsg(msg);
        toast.success(msg);
      }
      await Promise.all([backend.refreshPcAgent(), loadFeed()]);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    } finally {
      setBusyGameId(null);
    }
  };

  const handleQuickPush = async (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => {
    setBusyGameId(game.id);
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      const sw = cmp?.local?.source === "switch_agent" ? findMatchedSwitchGame(game) : null;
      const pc = findMatchedPcGame(game);
      if (sw && backend.switchAgent?.installed) {
        const op = await tauriClient.forcePushSwitchGame(sw.name);
        const msg = op.message ?? `Save de "${game.name}" enviado para o servidor.`;
        setFeedbackMsg(msg);
        toast.success(msg);
      } else {
        const op = await tauriClient.runPcAgentSync(pc?.name ?? game.name);
        const msg = op.message ?? `Save de "${game.name}" enviado para o servidor.`;
        setFeedbackMsg(msg);
        toast.success(msg);
      }
      await Promise.all([backend.refreshPcAgent(), backend.refreshOverview(true), loadFeed()]);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    } finally {
      setBusyGameId(null);
    }
  };

  const handleSyncPending = async () => {
    setSyncingPending(true);
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      let okCount = 0;
      for (const game of [...pendingDownloadGames, ...pendingUploadGames]) {
        const cmp = comparisons[game.id];
        const sw = cmp?.local?.source === "switch_agent" ? findMatchedSwitchGame(game) : null;
        const pc = findMatchedPcGame(game);
        if (cmp?.state === "server_ahead") {
          if (sw && backend.switchAgent?.installed) {
            await tauriClient.forcePullSwitchGame(sw.name);
          } else {
            await tauriClient.forcePullPcGame(pc?.name ?? game.name);
          }
        } else {
          if (sw && backend.switchAgent?.installed) {
            await tauriClient.forcePushSwitchGame(sw.name);
          } else {
            await tauriClient.runPcAgentSync(pc?.name ?? game.name);
          }
        }
        okCount += 1;
      }
      const msg = `${pluralize(okCount, "jogo sincronizado", "jogos sincronizados")} com sucesso.`;
      setFeedbackMsg(msg);
      toast.success(msg);
      await Promise.all([backend.refreshPcAgent(), backend.refreshOverview(true), loadFeed()]);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
    } finally {
      setSyncingPending(false);
    }
  };

  const handleSyncLocalAll = async () => {
    const canSyncPc = Boolean(backend.pcAgent?.installed && backend.pcAgent.configExists !== false);
    const canSyncSwitch = Boolean(
      backend.switchAgent?.installed &&
        backend.switchAgent.configExists &&
        backend.switchAgent.rcloneRemoteConfigured,
    );
    if (!canSyncPc && !canSyncSwitch) {
      return;
    }
    setSyncingAll(true);
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      if (canSyncPc) {
        await tauriClient.runPcAgentSync();
      }
      if (canSyncSwitch) {
        await tauriClient.runSwitchAgentSync();
      }
      const msg = "Sincronização local concluída.";
      setFeedbackMsg(msg);
      toast.success(msg);
      await Promise.all([
        backend.refreshPcAgent(),
        backend.refreshSwitchAgent(),
        backend.refreshOverview(true),
        loadFeed(),
      ]);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
    } finally {
      setSyncingAll(false);
    }
  };

  const showPrimaryOnPcCard = isCalmReady;
  const diagSummaryParts = ov
    ? [
        `API ${ov.apiVersion ?? "—"}`,
        ov.dbOk ? "Banco OK" : "Degradado",
        `Scanner ${ov.scannerAlive ? "ativo" : "inativo"}`,
        `Agentes ${ov.agentsOnline}/${ov.agentsTotal}`,
        `Jobs ${ov.pendingJobs}`,
        `Livre: ${formatBytes(ov.diskFreeBytes)}`,
        ...(ov.webdavHealth ? [`WebDAV: ${ov.webdavHealth}`] : []),
      ]
    : [];

  return (
    <>
      <PageHeader
        title={OVERVIEW_HEADER.title}
        subtitle="Prontidão entre saves locais e servidor, com atividade recente da biblioteca."
        actions={
          <div className={styles.headerActions}>
            {isCalmReady ? (
              <span className={styles.calmBadge}>
                <TimelineIcon name="check" size={13} />
                Local e servidor sincronizados
              </span>
            ) : null}
            {backend.serverProfile ? (
              <Button
                tone="default"
                disabled={refreshing}
                onClick={() => void handleRefresh()}
              >
                <span className={refreshing ? styles.spinning : undefined} aria-hidden="true">
                  <TimelineIcon name="sync" size={14} />
                </span>
                {refreshing ? "Atualizando…" : "Atualizar"}
              </Button>
            ) : null}
          </div>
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
        ) : backend.connectionState === "keyring_locked" ? (
          <Callout
            tone="warning"
            title="Cofre do sistema bloqueado"
            actions={
              <Button tone="accent" onClick={() => void backend.revalidateServer()}>
                Tentar agora
              </Button>
            }
          >
            O chaveiro (Secret Service) está bloqueado ou indisponível no momento. Desbloqueie-o para retomar a conexão com o servidor.
          </Callout>
        ) : backend.connectionState === "revoked" ? (
          <Callout
            tone="error"
            title="Acesso revogado"
            actions={
              <LinkButton to="/connect" tone="accent">
                Gerenciar conexão
              </LinkButton>
            }
          >
            Este dispositivo foi revogado no painel web. Remova a credencial local e pareie novamente.
          </Callout>
        ) : backend.connectionState === "expired" ? (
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
        ) : backend.connectionState === "offline" ? (
          <Callout
            tone="warning"
            title="Servidor sem resposta · reconectando em segundo plano"
            actions={
              <Button onClick={() => void backend.revalidateServer()}>
                Tentar agora
              </Button>
            }
          >
            {ov?.fetchedAt
              ? `Exibindo o último snapshot em cache. Nova tentativa automática em segundo plano.`
              : "Verifique a rede local. O app tentará reconectar automaticamente."}
          </Callout>
        ) : null}

        {actionErr ? (
          <Callout tone="error" title="Não foi possível concluir a ação" onDismiss={() => setActionErr(null)}>
            {actionErr}
          </Callout>
        ) : null}

        {feedbackMsg ? (
          <Callout tone="success" onDismiss={() => setFeedbackMsg(null)}>
            {feedbackMsg}
          </Callout>
        ) : null}

        {ov ? (
          <>
            <AttentionBanner
              conflictGames={conflictGameNames}
              openConflictsCount={openConflictsCount}
              pendingDownloadNames={pendingDownloadGames.map((g) => g.name)}
              pendingUploadNames={pendingUploadGames.map((g) => g.name)}
              webdavMissing={webdavMissing}
              updateVersion={updateVersion}
              syncingPending={syncingPending}
              onSyncPending={() => void handleSyncPending()}
            />

            <div className={styles.dashboardGrid}>
              <RecentGamesActivityList
                games={recentGames}
                comparisons={comparisons}
                loading={recentLoading}
                totalGamesCount={ov.gamesCount}
                busyGameId={busyGameId}
                activeGameName={backend.pcAgent?.activeGame ?? null}
                onQuickPull={(g, cmp) => void handleQuickPull(g, cmp)}
                onQuickPush={(g, cmp) => void handleQuickPush(g, cmp)}
              />

              <div className={styles.sideColumn}>
                <ThisPcReadinessCard
                  pcAgent={backend.pcAgent}
                  switchAgent={backend.switchAgent}
                  pendingCount={totalPendingCount}
                  conflictCount={openConflictsCount}
                  usePrimaryStyle={showPrimaryOnPcCard}
                  syncing={syncingAll}
                  onSyncNow={() => void handleSyncLocalAll()}
                />

                <div className={styles.kpiGrid2x2}>
                  <MetricCard label="Jogos" value={formatCount(ov.gamesCount)} to="/games" />
                  <MetricCard
                    label="Versões guardadas"
                    value={formatCount(ov.versionsCount)}
                    to="/games"
                  />
                  <MetricCard
                    label="Conflitos"
                    value={formatCount(openConflictsCount)}
                    tone={openConflictsCount > 0 ? "danger" : "success"}
                    to="/conflicts"
                  />
                  <MetricCard
                    label="Armazenamento"
                    value={formatBytes(ov.savesBytes)}
                    to="/storage"
                  />
                </div>

                <AdvancedDetails title="Diagnóstico do servidor">
                  <div className={styles.diagBody}>
                    <Tag tone={ov.fromCache ? "warning" : ov.dbOk ? "success" : "warning"} dot>
                      {ov.fromCache ? "Cache offline" : ov.dbOk ? "Banco OK" : "Degradado"}
                    </Tag>
                    <p className={styles.diagMono}>{diagSummaryParts.join(" · ")}</p>
                  </div>
                </AdvancedDetails>
              </div>
            </div>
          </>
        ) : null}
      </div>
    </>
  );
}
