import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { MetricCard } from "../../components/ui/MetricCard";
import { PageHeader } from "../../components/ui/PageHeader";
import { Tag } from "../../components/ui/Tag";
import {
  earliestIsoTimestamp,
  formatCleanBytes,
  pluralize,
} from "../../services/formatters";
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
import { normalizeGameKey } from "../games/localGames";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { ConnectionStatesRow } from "./components/ConnectionStatesRow";
import { NeedsAttentionSection } from "./components/NeedsAttentionSection";
import {
  OverviewReadinessCard,
  type OverviewReadinessMode,
} from "./components/OverviewReadinessCard";
import { RecentGamesActivityList } from "./components/RecentGamesActivityList";
import {
  OVERVIEW_HEADER,
  getOverviewVariantConfig,
  resolveOverviewVariant,
} from "./mocks/overviewData";
import styles from "./OverviewPage.module.css";

const AUTO_REFRESH_INTERVAL_MS = 60_000;
const FOCUS_DEBOUNCE_MS = 5_000;
const VISIBILITY_STALE_MS = 15_000;
const RECENT_LIMIT = 6;

const MOCK_RECENT_ACTIVITY = [
  { id: "a1", title: "Hades II", desc: "Servidor recebeu nova versão · há 8 min", time: "há 8 min" },
  { id: "a2", title: "Stardew Valley", desc: "Local sincronizado · há 1 h", time: "há 1 h" },
  { id: "a3", title: "Metroid Dread", desc: "Local · ontem", time: "ontem" },
] as const;

function formatCount(value: number): string {
  return value.toLocaleString("pt-BR");
}

function isMonitoredOnThisPc(game: GameSummaryDto, cmp?: GameSyncComparisonDto): boolean {
  if (game.openConflicts > 0) return true;
  if (!cmp) return false;
  if (cmp.local != null) return true;
  return (
    cmp.state === "synced" ||
    cmp.state === "local_ahead" ||
    cmp.state === "server_ahead" ||
    cmp.state === "diverged" ||
    cmp.state === "local_only" ||
    cmp.state === "unverified"
  );
}

function attentionRank(game: GameSummaryDto, cmp?: GameSyncComparisonDto): number {
  const st = game.openConflicts > 0 ? "diverged" : cmp?.state;
  if (st === "diverged") return 0;
  if (st === "local_ahead" || st === "local_only") return 1;
  if (st === "server_ahead") return 2;
  if (st === "unverified") return 3;
  return 99;
}

/** Visão geral v2 — Apple HIG (Figma página `Visão Geral v2 · Apple HIG`, node `184:5`). */
export function OverviewPage({ variant }: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const [allGames, setAllGames] = useState<GameSummaryDto[]>([]);
  const [recentLoading, setRecentLoading] = useState(false);
  const [comparisons, setComparisons] = useState<Record<number, GameSyncComparisonDto>>({});
  const [openConflictsList, setOpenConflictsList] = useState<ConflictDto[]>([]);
  const [localCheckedAt, setLocalCheckedAt] = useState<string | null>(null);
  const [serverCheckedAt, setServerCheckedAt] = useState<string | null>(null);
  const [busyGameId, setBusyGameId] = useState<number | null>(null);
  const [syncingPending, setSyncingPending] = useState(false);
  const [syncingAll, setSyncingAll] = useState(false);
  const [syncProgressDone, setSyncProgressDone] = useState(0);
  const [syncProgressTotal, setSyncProgressTotal] = useState(0);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const checkInFlightRef = useRef(false);
  const lastCheckMsRef = useRef(0);

  const loadFeed = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!backend.isTauri || !backend.serverProfile) return;
      if (
        backend.connectionState === "disconnected" ||
        backend.connectionState === "keyring_locked"
      ) {
        return;
      }
      if (checkInFlightRef.current) return;
      checkInFlightRef.current = true;
      lastCheckMsRef.current = Date.now();
      if (!opts?.silent && allGames.length === 0) {
        setRecentLoading(true);
      }
      try {
        const [firstGamesRes, conflictsRes] = await Promise.allSettled([
          tauriClient.listGames({ sort: "recent", page: 1, perPage: 100 }),
          tauriClient.listConflicts("open"),
        ]);

        if (conflictsRes.status === "fulfilled" && conflictsRes.value) {
          setOpenConflictsList(conflictsRes.value.conflicts ?? []);
        }

        if (firstGamesRes.status === "fulfilled" && firstGamesRes.value) {
          const first = firstGamesRes.value;
          const collected = [...(first.games ?? [])];
          const maxPages = Math.min(Math.max(1, first.numPages ?? 1), 20);
          if (maxPages > 1) {
            const rest = await Promise.allSettled(
              Array.from({ length: maxPages - 1 }, (_, i) =>
                tauriClient.listGames({ sort: "recent", page: i + 2, perPage: 100 }),
              ),
            );
            for (const r of rest) {
              if (r.status === "fulfilled" && r.value?.games) {
                collected.push(...r.value.games);
              }
            }
          }
          setAllGames(collected);
          if (first.fetchedAt && !first.fromCache) {
            setServerCheckedAt(first.fetchedAt);
          }

          if (collected.length > 0) {
            try {
              const probes = collected.map((g) => ({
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
              setLocalCheckedAt(new Date().toISOString());
            } catch {
              // Falha não-fatal: mantém última comparação válida sem piscar a lista.
            }
          } else {
            setComparisons({});
            setLocalCheckedAt(new Date().toISOString());
          }
        }
      } finally {
        checkInFlightRef.current = false;
        setRecentLoading(false);
      }
    },
    [allGames.length, backend.connectionState, backend.isTauri, backend.serverProfile],
  );

  const silentStatusCheck = useCallback(async () => {
    if (!backend.isTauri || !backend.serverProfile) return;
    if (syncingAll || syncingPending) return;
    await Promise.allSettled([
      backend.refreshOverview(true),
      backend.refreshPcAgent(),
      backend.refreshSwitchAgent(),
      loadFeed({ silent: true }),
    ]);
  }, [
    backend.isTauri,
    backend.refreshOverview,
    backend.refreshPcAgent,
    backend.refreshSwitchAgent,
    backend.serverProfile,
    loadFeed,
    syncingAll,
    syncingPending,
  ]);

  // Carga inicial e reação a mudanças de snapshot/servidor
  useEffect(() => {
    if (!backend.isTauri || !backend.serverProfile) return;
    void loadFeed();
  }, [backend.isTauri, backend.serverProfile, backend.overview?.fetchedAt, loadFeed]);

  // Atualização automática silenciosa (60 s, pausa quando oculta, foco com debounce e F5)
  useEffect(() => {
    if (!backend.isTauri || !backend.serverProfile) return;

    const interval = window.setInterval(() => {
      if (document.visibilityState === "hidden") return;
      void silentStatusCheck();
    }, AUTO_REFRESH_INTERVAL_MS);

    const onFocus = () => {
      if (document.visibilityState === "hidden") return;
      if (Date.now() - lastCheckMsRef.current < FOCUS_DEBOUNCE_MS) return;
      void silentStatusCheck();
    };

    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - lastCheckMsRef.current < VISIBILITY_STALE_MS) return;
      void silentStatusCheck();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "F5") {
        event.preventDefault();
        void silentStatusCheck();
      }
    };

    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [backend.isTauri, backend.serverProfile, silentStatusCheck]);

  // Reage a eventos de auto-sync do agente (somente consulta de status)
  useEffect(() => {
    if (!backend.isTauri || !backend.serverProfile) return;
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void tauriClient
      .subscribeAutosyncEvents(() => {
        if (disposed || document.visibilityState === "hidden") return;
        void loadFeed({ silent: true });
      })
      .then((fn) => {
        if (disposed) fn();
        else unlisten = fn;
      })
      .catch(() => {});
    return () => {
      disposed = true;
      if (unlisten) unlisten();
    };
  }, [backend.isTauri, backend.serverProfile, loadFeed]);

  const {
    monitoredGamesCount,
    attentionGames,
    recentDeduplicatedGames,
    localDivergedGames,
    pendingDownloadGames,
    pendingUploadGames,
    unverifiedGames,
  } = useMemo(() => {
    const localDiverged: GameSummaryDto[] = [];
    const downloads: GameSummaryDto[] = [];
    const uploads: GameSummaryDto[] = [];
    const unverified: GameSummaryDto[] = [];
    const attention: GameSummaryDto[] = [];
    let monitored = 0;

    for (const g of allGames) {
      const cmp = comparisons[g.id];
      const state = g.openConflicts > 0 ? "diverged" : cmp?.state;
      if (isMonitoredOnThisPc(g, cmp)) {
        monitored += 1;
      }
      // server_only ("Só no servidor") NÃO conta como pendência nem entra em "Precisa de atenção".
      if (state === "diverged") {
        if (g.openConflicts === 0) {
          localDiverged.push(g);
        }
        attention.push(g);
      } else if (state === "server_ahead") {
        downloads.push(g);
        attention.push(g);
      } else if (state === "local_ahead" || state === "local_only") {
        uploads.push(g);
        attention.push(g);
      } else if (state === "unverified") {
        unverified.push(g);
        attention.push(g);
      }
    }

    attention.sort((a, b) => attentionRank(a, comparisons[a.id]) - attentionRank(b, comparisons[b.id]));
    const attentionIds = new Set(attention.map((g) => g.id));
    const recent = allGames
      .filter((g) => !attentionIds.has(g.id))
      .slice(0, RECENT_LIMIT);

    return {
      monitoredGamesCount: monitored,
      attentionGames: attention,
      recentDeduplicatedGames: recent,
      localDivergedGames: localDiverged,
      pendingDownloadGames: downloads,
      pendingUploadGames: uploads,
      unverifiedGames: unverified,
    };
  }, [allGames, comparisons]);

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
  const localDivergedCount = localDivergedGames.length;
  const totalPendingCount = pendingDownloadGames.length + pendingUploadGames.length;
  const unverifiedCount = unverifiedGames.length;
  const isOfflineOrCache = backend.connectionState === "offline" || Boolean(ov?.fromCache);

  const canSyncPc = Boolean(backend.pcAgent?.installed && backend.pcAgent.configExists !== false);
  const canSyncSwitch = Boolean(
    backend.switchAgent?.installed &&
      backend.switchAgent.configExists &&
      backend.switchAgent.rcloneRemoteConfigured,
  );
  const agentError =
    backend.pcAgent?.lastError?.trim() ||
    ((backend.pcAgent?.watcherStatus?.syncErrorCount ?? 0) > 0
      ? `${backend.pcAgent!.watcherStatus!.syncErrorCount} erro(s) recente(s) no monitoramento automático.`
      : null);

  // "Verificado às HH:MM": usa sempre o timestamp REAL mais antigo entre as fontes verificadas.
  // NUNCA inclui lastModified do servidor das linhas de jogo!
  const verifiedAtIso = earliestIsoTimestamp(
    serverCheckedAt ?? ov?.fetchedAt ?? backend.lastServerContactAt,
    localCheckedAt,
  );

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
      await Promise.all([backend.refreshPcAgent(), loadFeed({ silent: true })]);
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
      await Promise.all([
        backend.refreshPcAgent(),
        backend.refreshOverview(true),
        loadFeed({ silent: true }),
      ]);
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
    const queue = [...pendingDownloadGames, ...pendingUploadGames];
    setSyncingPending(true);
    setSyncProgressDone(0);
    setSyncProgressTotal(queue.length);
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      let okCount = 0;
      for (const game of queue) {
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
        setSyncProgressDone(okCount);
      }
      const msg = `${pluralize(okCount, "jogo sincronizado", "jogos sincronizados")} com sucesso.`;
      setFeedbackMsg(msg);
      toast.success(msg);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
    } finally {
      await Promise.all([
        backend.refreshPcAgent(),
        backend.refreshOverview(true),
        loadFeed({ silent: true }),
      ]).catch(() => {});
      setSyncingPending(false);
    }
  };

  const handleSyncLocalAll = async () => {
    if (!canSyncPc && !canSyncSwitch) return;
    setSyncingAll(true);
    setSyncProgressDone(0);
    setSyncProgressTotal((canSyncPc ? 1 : 0) + (canSyncSwitch ? 1 : 0));
    setActionErr(null);
    setFeedbackMsg(null);
    try {
      let step = 0;
      if (canSyncPc) {
        await tauriClient.runPcAgentSync();
        step += 1;
        setSyncProgressDone(step);
      }
      if (canSyncSwitch) {
        await tauriClient.runSwitchAgentSync();
        step += 1;
        setSyncProgressDone(step);
      }
      const msg = "Sincronização local concluída.";
      setFeedbackMsg(msg);
      toast.success(msg);
      await Promise.all([
        backend.refreshPcAgent(),
        backend.refreshSwitchAgent(),
        backend.refreshOverview(true),
        loadFeed({ silent: true }),
      ]);
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setActionErr(normalized.message);
      toast.error(normalized.message);
    } finally {
      setSyncingAll(false);
    }
  };

  const handleRetryConnection = async () => {
    setActionErr(null);
    await Promise.allSettled([backend.revalidateServer(), loadFeed({ silent: true })]);
  };

  const isEmptyFirstUse =
    Boolean(ov) &&
    !isOfflineOrCache &&
    backend.connectionState === "connected" &&
    allGames.length === 0 &&
    monitoredGamesCount === 0 &&
    (backend.pcAgent?.games.length ?? 0) === 0 &&
    (backend.switchAgent?.games.length ?? 0) === 0;

  let readinessMode: OverviewReadinessMode = "ready";
  if (backend.connectionState === "disconnected") readinessMode = "disconnected";
  else if (backend.connectionState === "keyring_locked") readinessMode = "keyring_locked";
  else if (backend.connectionState === "revoked") readinessMode = "revoked";
  else if (backend.connectionState === "expired") readinessMode = "expired";
  else if (isOfflineOrCache) readinessMode = "offline";
  else if (syncingAll || syncingPending) readinessMode = "syncing";
  else if (isEmptyFirstUse) readinessMode = "first_use";
  else if (openConflictsCount > 0 || localDivergedCount > 0 || totalPendingCount > 0) readinessMode = "attention";
  else if (unverifiedCount > 0) readinessMode = "unverified";
  else readinessMode = "ready";

  const diagSummaryParts = ov
    ? [
        `API ${ov.apiVersion ?? "—"}`,
        ov.dbOk ? "Banco OK" : "Degradado",
        `Scanner ${ov.scannerAlive ? "ativo" : "inativo"}`,
        `Agentes ${ov.agentsOnline}/${ov.agentsTotal}`,
        `Jobs ${ov.pendingJobs}`,
        `Livre: ${formatCleanBytes(ov.diskFreeBytes) || "—"}`,
        ...(ov.webdavHealth ? [`WebDAV: ${ov.webdavHealth}`] : []),
      ]
    : [];

  return (
    <>
      <PageHeader
        title={OVERVIEW_HEADER.title}
        subtitle="Veja se seus saves estão em dia"
      />
      <div className={styles.content}>
        <OverviewReadinessCard
          mode={readinessMode}
          monitoredCount={monitoredGamesCount}
          conflictCount={openConflictsCount}
          localDivergedCount={localDivergedCount}
          pendingCount={totalPendingCount}
          unverifiedCount={unverifiedCount}
          verifiedAtIso={verifiedAtIso}
          agentError={agentError}
          syncProgressLabel={
            syncProgressTotal > 0
              ? `Sincronizando ${pluralize(monitoredGamesCount, "jogo monitorado", "jogos monitorados")} · ${syncProgressDone} de ${syncProgressTotal} concluídos`
              : undefined
          }
          syncProgressRatio={
            syncProgressTotal > 0 ? syncProgressDone / syncProgressTotal : null
          }
          canSyncLocal={canSyncPc || canSyncSwitch}
          onSyncNow={() => void handleSyncLocalAll()}
          onSyncPending={() => void handleSyncPending()}
          onRetryConnection={() => void handleRetryConnection()}
        />

        {actionErr ? (
          <Callout
            tone="error"
            title="Não foi possível concluir a ação"
            onDismiss={() => setActionErr(null)}
          >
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
            {!isOfflineOrCache ? (
              <NeedsAttentionSection
                games={attentionGames}
                comparisons={comparisons}
                switchGames={backend.switchAgent?.games}
                localDeviceName={backend.pcAgent?.localDeviceName ?? null}
                busyGameId={busyGameId}
                onQuickPull={(g, cmp) => void handleQuickPull(g, cmp)}
                onQuickPush={(g, cmp) => void handleQuickPush(g, cmp)}
              />
            ) : null}

            <RecentGamesActivityList
              games={isOfflineOrCache ? allGames.slice(0, RECENT_LIMIT) : recentDeduplicatedGames}
              comparisons={comparisons}
              switchGames={backend.switchAgent?.games}
              localDeviceName={backend.pcAgent?.localDeviceName ?? null}
              loading={recentLoading}
              totalGamesCount={ov.gamesCount}
              activeGameName={backend.pcAgent?.activeGame ?? null}
              isOfflineCache={isOfflineOrCache}
              cacheTimeIso={ov.fetchedAt ?? verifiedAtIso}
              emptyTotal={isEmptyFirstUse}
            />

            <div className={styles.footerSummaryStrip}>
              <span className={styles.footerMetricText}>
                {`${formatCount(ov.versionsCount)} ${ov.versionsCount === 1 ? "versão guardada" : "versões guardadas"}`}
              </span>
              <span className={styles.footerSep} aria-hidden="true">
                ·
              </span>
              <Link to="/storage" className={styles.footerMetricLink}>
                {`Armazenamento: ${formatCleanBytes(ov.savesBytes) || "0 B"} →`}
              </Link>
            </div>

            <AdvancedDetails title="Diagnóstico do servidor">
              <div className={styles.diagBody}>
                <Tag tone={ov.fromCache ? "warning" : ov.dbOk ? "success" : "warning"} dot>
                  {ov.fromCache ? "Cache offline" : ov.dbOk ? "Banco OK" : "Degradado"}
                </Tag>
                <p className={styles.diagMono}>{diagSummaryParts.join(" · ")}</p>
              </div>
            </AdvancedDetails>
          </>
        ) : null}
      </div>
    </>
  );
}
