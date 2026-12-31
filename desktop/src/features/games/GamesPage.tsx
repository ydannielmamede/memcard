import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, Link, useLocation } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { GameCardSkeletonGrid } from "../../components/ui/Skeleton";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import {
  isRecompPlatform,
  resolveGamePlatformLabel,
} from "../../services/platformLabels";
import { formatCardSaveFooter, formatDateTime, pluralize } from "../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  GameSummaryDto,
  GameSyncComparisonDto,
  GamesPageDto,
  StorageLibraryDto,
} from "../../services/types";
import { AddGameSheet } from "../game-onboarding/AddGameSheet";
import { UninstallGameSheet } from "../game-onboarding/UninstallGameSheet";
import { findSelectedJksvProfile } from "../switch-sync/jksvProfiles";
import { buildLocalOnlyGames, catalogOrigins, pcOrigin, type LocalOnlyGame, type PcOrigin } from "./localGames";
import { GameCard } from "./components/GameCard";
import { GameCover, pickFallbackPalette, shortCoverLabel } from "./components/GameCover";
import { GamesTable } from "./components/GamesTable";
import { GamesToolbar } from "./components/GamesToolbar";
import { SafeLibraryNotice } from "./components/SafeLibraryNotice";
import { ShortcutSetup } from "./components/ShortcutSetup";
import { isPendingSyncState, SyncOriginBadge } from "./components/SyncOriginBadge";
import {
  filterCatalogGames,
  getCatalogSummary,
  normalizeGamesVariant,
} from "./mocks/catalog";
import styles from "./GamesPage.module.css";

function computeGridCols(containerWidth: number): number {
  if (containerWidth <= 0) return 4;
  return Math.max(1, Math.floor((containerWidth + 16) / (200 + 16)));
}

type UnifiedGameItem =
  | { kind: "local"; local: LocalOnlyGame; origin: PcOrigin | null }
  | { kind: "server"; game: GameSummaryDto; origin: PcOrigin | null };

/**
 * Catálogo de jogos — Figma frame `3:133` (Obsidian + Electric Lime).
 */
export function GamesPage({ variant }: { variant?: string }) {
  const activeVariant = normalizeGamesVariant(variant);
  const location = useLocation();
  const navigate = useNavigate();
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const [deletedBanner, setDeletedBanner] = useState<string | null>(() => {
    const state = location.state as { deletedMessage?: string } | null;
    return state?.deletedMessage ?? null;
  });
  const [addGameOpen, setAddGameOpen] = useState(false);
  const [libraries, setLibraries] = useState<StorageLibraryDto[]>([]);
  const [uninstallTarget, setUninstallTarget] = useState<{
    name: string;
    gameId?: number;
    appId?: string | null;
  } | null>(null);
  const [contextMenu, setContextMenu] = useState<{
    x: number;
    y: number;
    name: string;
    gameId?: number;
    localSlug?: string;
    localPath?: string | null;
    isPc?: boolean;
  } | null>(null);
  const [query, setQuery] = useState("");
  const [originFilter, setOriginFilter] = useState("");
  const [platform, setPlatform] = useState(activeVariant === "platform-pc" ? "PC" : "");
  const [favoritesOnly, setFavoritesOnly] = useState(activeVariant === "favorites");
  const [conflictsOnly, setConflictsOnly] = useState(false);
  const [pendingOnly, setPendingOnly] = useState(false);
  const [viewMode, setViewMode] = useState<"cards" | "table">(
    activeVariant === "table" ? "table" : "cards",
  );
  const [page, setPage] = useState(1);
  const [gridCols, setGridCols] = useState(4);
  const [data, setData] = useState<GamesPageDto | null>(null);
  const [fullServerCatalog, setFullServerCatalog] = useState<GameSummaryDto[] | null>(null);
  const [syncStatusMap, setSyncStatusMap] = useState<Record<number, GameSyncComparisonDto>>({});
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const loadGamesSeqRef = useRef(0);
  const hasLoadedCatalogIndexRef = useRef(false);
  const gridContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = gridContainerRef.current;
    if (!el) return;
    const measure = () => {
      const nextCols = computeGridCols(el.clientWidth);
      setGridCols((prev) => (prev === nextCols ? prev : nextCols));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [backend.isTauri]);

  useEffect(() => {
    setOriginFilter("");
    setPlatform(activeVariant === "platform-pc" ? "PC" : "");
    setFavoritesOnly(activeVariant === "favorites");
    setViewMode(activeVariant === "table" ? "table" : "cards");
    setPage(1);
  }, [activeVariant]);

  const rowsPerPage = Math.max(4, Math.ceil(28 / gridCols));
  const itemsPerPage = viewMode === "table" ? 24 : rowsPerPage * gridCols;

  const isDisplaySplitPlatform = platform === "Switch" || platform === "Recompilados";
  const hasActiveServerFilters = Boolean(query.trim() || platform.trim() || favoritesOnly);
  const needsFullCatalogIndex = Boolean(backend.isTauri && data && hasActiveServerFilters);

  const loadFullServerCatalog = useCallback(async () => {
    if (!backend.isTauri) return;
    try {
      const first = await tauriClient.listGames({ page: 1, perPage: 100 });
      const collected = [...(first.games ?? [])];
      const maxPages = Math.min(Math.max(1, first.numPages ?? 1), 20);
      if (maxPages > 1) {
        const restPages = await Promise.all(
          Array.from({ length: maxPages - 1 }, (_, i) =>
            tauriClient.listGames({ page: i + 2, perPage: 100 }),
          ),
        );
        for (const p of restPages) {
          collected.push(...(p.games ?? []));
        }
      }
      setFullServerCatalog(collected);
      hasLoadedCatalogIndexRef.current = true;
    } catch {
      // Falha não-fatal: mantém o estado atual sem piscar falsos "PC · Local".
    }
  }, [backend.isTauri]);

  const loadGames = useCallback(async () => {
    if (!backend.isTauri) return;
    const seq = ++loadGamesSeqRef.current;
    setLoading(true);
    setErrorMsg(null);
    try {
      const serverPlatformParam =
        platform.trim() && !isDisplaySplitPlatform ? platform.trim() : undefined;
      const first = await tauriClient.listGames({
        query: query.trim() || undefined,
        platform: serverPlatformParam,
        favoritesOnly,
        page: 1,
        perPage: 100,
      });
      const collected = [...(first.games ?? [])];
      const maxPages = Math.min(Math.max(1, first.numPages ?? 1), 20);
      if (maxPages > 1) {
        const restPages = await Promise.all(
          Array.from({ length: maxPages - 1 }, (_, i) =>
            tauriClient.listGames({
              query: query.trim() || undefined,
              platform: serverPlatformParam,
              favoritesOnly,
              page: i + 2,
              perPage: 100,
            }),
          ),
        );
        for (const p of restPages) {
          collected.push(...(p.games ?? []));
        }
      }
      if (seq !== loadGamesSeqRef.current) return;
      const merged: GamesPageDto = {
        ...first,
        games: collected,
        page: 1,
        numPages: 1,
      };
      setData(merged);
      if (!hasActiveServerFilters) {
        setFullServerCatalog(collected);
        hasLoadedCatalogIndexRef.current = true;
      }
      if (!first.fromCache) {
        backend.recordServerContact(first.fetchedAt);
      }
    } catch (err) {
      if (seq !== loadGamesSeqRef.current) return;
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      if (seq === loadGamesSeqRef.current) {
        setLoading(false);
      }
    }
  }, [backend.isTauri, favoritesOnly, hasActiveServerFilters, isDisplaySplitPlatform, platform, query]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const timer = window.setTimeout(() => {
      void loadGames();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [backend.isTauri, loadGames]);

  useEffect(() => {
    if (!needsFullCatalogIndex || hasLoadedCatalogIndexRef.current) return;
    void loadFullServerCatalog();
  }, [needsFullCatalogIndex, loadFullServerCatalog]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const onSilentRefresh = () => {
      void loadGames();
    };
    window.addEventListener("memcard:silent-refresh", onSilentRefresh);
    return () => window.removeEventListener("memcard:silent-refresh", onSilentRefresh);
  }, [backend.isTauri, loadGames]);

  useEffect(() => {
    if (!contextMenu) return;
    const close = () => setContextMenu(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("click", close);
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", close, true);
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", close, true);
    };
  }, [contextMenu]);

  useEffect(() => {
    if (!backend.isTauri || !addGameOpen) return;
    void tauriClient
      .listStorageLibraries()
      .then((libs) => setLibraries(Array.isArray(libs) ? libs : []))
      .catch(() => {});
  }, [addGameOpen, backend.isTauri]);

  const filteredGames = useMemo(
    () => (backend.isTauri ? [] : filterCatalogGames(activeVariant, query)),
    [activeVariant, backend.isTauri, query],
  );

  const summary = useMemo(
    () => (backend.isTauri ? "" : getCatalogSummary(activeVariant, filteredGames.length, query)),
    [activeVariant, backend.isTauri, filteredGames.length, query],
  );

  const catalogIndexGames = useMemo<GameSummaryDto[] | null>(() => {
    if (!backend.isTauri) return null;
    if (!data) return null;
    if (!needsFullCatalogIndex) return data.games;
    return fullServerCatalog;
  }, [backend.isTauri, data, fullServerCatalog, needsFullCatalogIndex]);

  const livePlatforms = useMemo(() => {
    const source = catalogIndexGames ?? data?.games ?? [];
    const base = new Set(
      source
        .map((g) => resolveGamePlatformLabel(g, backend.switchAgent?.games).trim())
        .filter(Boolean),
    );
    if (
      (backend.pcAgent?.games.length ?? 0) > 0 ||
      (backend.switchAgent?.games.length ?? 0) > 0
    ) {
      base.add("PC");
    }
    return Array.from(base).sort();
  }, [backend.pcAgent?.games.length, backend.switchAgent?.games, catalogIndexGames, data]);

  const localOnlyGames = useMemo<LocalOnlyGame[]>(() => {
    if (!backend.isTauri) return [];
    if (needsFullCatalogIndex && fullServerCatalog === null) return [];
    return buildLocalOnlyGames(
      catalogIndexGames ?? data?.games ?? [],
      backend.pcAgent?.games ?? [],
      backend.switchAgent?.games ?? [],
    );
  }, [
    backend.isTauri,
    backend.pcAgent?.games,
    backend.switchAgent?.games,
    catalogIndexGames,
    data?.games,
    fullServerCatalog,
    needsFullCatalogIndex,
  ]);

  const filteredLocalOnlyGames = useMemo(() => {
    if (favoritesOnly || conflictsOnly) return [];
    const q = query.trim().toLowerCase();
    const platFilter = platform.trim().toUpperCase();
    return localOnlyGames.filter((g) => {
      if (platFilter && platFilter !== "PC") return false;
      if (
        q &&
        !g.name.toLowerCase().includes(q) &&
        !g.platform.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [conflictsOnly, favoritesOnly, localOnlyGames, platform, query]);

  const pendingCount = useMemo(() => {
    const base = data?.games ?? [];
    const serverPending = base.filter((g) => {
      if (g.openConflicts > 0) return true;
      return isPendingSyncState(syncStatusMap[g.id]?.state);
    }).length;
    return serverPending + localOnlyGames.length;
  }, [data, localOnlyGames.length, syncStatusMap]);

  const displayedLiveGames = useMemo(() => {
    let base = data?.games ?? [];
    if (isDisplaySplitPlatform) {
      base = base.filter(
        (g) => resolveGamePlatformLabel(g, backend.switchAgent?.games) === platform,
      );
    }
    if (conflictsOnly) base = base.filter((g) => g.openConflicts > 0);
    if (pendingOnly) {
      base = base.filter(
        (g) => g.openConflicts > 0 || isPendingSyncState(syncStatusMap[g.id]?.state),
      );
    }
    return base;
  }, [backend.switchAgent?.games, conflictsOnly, data, isDisplaySplitPlatform, pendingOnly, platform, syncStatusMap]);

  const origins = useMemo(() => {
    const games = backend.pcAgent?.games ?? [];
    const available = new Set(games.map(pcOrigin).filter((value): value is PcOrigin => value !== null));
    return {
      available: [...available].sort(),
      catalog: catalogOrigins(games, data?.games ?? []),
    };
  }, [backend.pcAgent?.games, data?.games]);

  const unifiedItems = useMemo<UnifiedGameItem[]>(() => {
    const locals: UnifiedGameItem[] = filteredLocalOnlyGames.map((local) => ({
      kind: "local",
      local,
      origin: pcOrigin(local.pcGame),
    }));
    const servers: UnifiedGameItem[] = displayedLiveGames.map((game) => ({
      kind: "server",
      game,
      origin: origins.catalog.get(game.id) ?? null,
    }));
    return [...locals, ...servers].filter((item) => !originFilter || item.origin === originFilter);
  }, [displayedLiveGames, filteredLocalOnlyGames, originFilter, origins]);

  const totalPages = Math.max(1, Math.ceil(unifiedItems.length / itemsPerPage));
  const safePage = Math.min(page, totalPages);

  const pageItems = useMemo(
    () => unifiedItems.slice((safePage - 1) * itemsPerPage, safePage * itemsPerPage),
    [itemsPerPage, safePage, unifiedItems],
  );

  const pageServerGames = useMemo<GameSummaryDto[]>(() => {
    if (pendingOnly) return data?.games ?? [];
    const games: GameSummaryDto[] = [];
    for (const item of pageItems) {
      if (item.kind === "server") games.push(item.game);
    }
    return games;
  }, [data?.games, pageItems, pendingOnly]);

  useEffect(() => {
    if (!backend.isTauri || pageServerGames.length === 0) {
      return;
    }
    let active = true;
    const probes = pageServerGames.map((g) => ({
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
    void tauriClient
      .getGamesLocalSyncStatuses(probes)
      .then((results) => {
        if (!active || !Array.isArray(results)) return;
        const next: Record<number, GameSyncComparisonDto> = {};
        for (const item of results) {
          if (item && typeof item.gameId === "number") {
            next[item.gameId] = item;
          }
        }
        setSyncStatusMap((prev) => ({ ...prev, ...next }));
      })
      .catch(() => {
        // Falha não-fatal: catálogo segue exibindo estado do servidor.
      });
    return () => {
      active = false;
    };
  }, [backend.isTauri, pageServerGames]);

  const getSwitchProfileBadge = useCallback(
    (gameName: string, platformName: string): string | null => {
      const sw = backend.switchAgent;
      if (!sw) return null;
      const isRecomp = isRecompPlatform(platformName);
      const matched = sw.games.find(
        (g) =>
          g.name.trim().toLowerCase() === gameName.trim().toLowerCase() ||
          g.jksvFolder.trim().toLowerCase() === gameName.trim().toLowerCase(),
      );
      if (!isRecomp && !matched) return null;
      const folder = matched?.jksvFolder ?? gameName;
      const selected = findSelectedJksvProfile(sw, folder);
      return selected || sw.jksvProfile || null;
    },
    [backend.switchAgent],
  );

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          title="Jogos"
          subtitle={
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span>Consulte saves catalogados sem abrir jogos nem sobrescrever arquivos.</span>
              <SafeLibraryNotice />
            </span>
          }
        />
        <div className={styles.content}>
          <GamesToolbar
            variant={activeVariant}
            query={query}
            onQueryChange={setQuery}
            onOpenDialog={openDialog}
          />

          {activeVariant === "table" ? (
            <GamesTable games={filteredGames} />
          ) : (
            <>
              <p className={styles.summary}>{summary}</p>
              {filteredGames.length === 0 ? (
                <Panel>
                  <h2 className={styles.emptyTitle}>Nenhum jogo encontrado</h2>
                  <p className={styles.emptyBody}>
                    Tente ajustar o termo de busca ou limpar os filtros ativos.
                  </p>
                </Panel>
              ) : (
                <div className={styles.cards}>
                  {filteredGames.map((game) => (
                    <GameCard key={game.slug} game={game} />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Jogos"
        subtitle={
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span>
              {originFilter
                ? `${pluralize(unifiedItems.length, "jogo", "jogos")} · ${originFilter}`
                : data
                ? localOnlyGames.length > 0
                  ? `${pluralize(data.total + localOnlyGames.length, "jogo", "jogos")} (${pluralize(data.total, "no servidor", "no servidor")} · ${pluralize(localOnlyGames.length, "só neste PC", "só neste PC")})`
                  : pluralize(data.total, "jogo catalogado", "jogos catalogados")
                : localOnlyGames.length > 0
                  ? `${pluralize(localOnlyGames.length, "jogo só neste PC", "jogos só neste PC")}`
                  : "Catálogo de saves, capas e versões do servidor MemCard."}
            </span>
            <SafeLibraryNotice />
          </span>
        }
        actions={
          <div className={styles.headerActions}>
            <div className={styles.searchWrapper}>
              <span className={styles.searchIcon} aria-hidden="true">
                <ActionIcon name="search" size={14} />
              </span>
              <input
                type="search"
                aria-label="Buscar jogos"
                placeholder="Buscar jogo ou plataforma"
                value={query}
                onChange={(e) => {
                  setPage(1);
                  setQuery(e.target.value);
                }}
                className={styles.searchInput}
              />
            </div>
            <Button tone="accent" onClick={() => setAddGameOpen(true)}>
              <ActionIcon name="plus" size={15} />
              Adicionar jogo…
            </Button>
          </div>
        }
      />
      <div className={styles.content} ref={gridContainerRef}>
        {deletedBanner ? (
          <Callout tone="success" onDismiss={() => setDeletedBanner(null)}>
            {deletedBanner}
          </Callout>
        ) : null}

        {errorMsg || data?.fromCache ? (
          <DataStateBanner
            loading={loading}
            error={errorMsg}
            fromCache={Boolean(data?.fromCache)}
            fetchedAt={data?.fetchedAt ?? null}
            onRefresh={() => void loadGames()}
          />
        ) : null}

        <ShortcutSetup agent={backend.pcAgent} refresh={backend.refreshPcAgent} />

        <div className={styles.toolbarRow}>
          <div className={styles.pills}>
            <button
              type="button"
              className={`${styles.pill} ${!favoritesOnly && !conflictsOnly && !pendingOnly && !platform && !originFilter ? styles.pillActive : ""}`}
              onClick={() => {
                setPage(1);
                setFavoritesOnly(false);
                setConflictsOnly(false);
                setPendingOnly(false);
                setPlatform("");
                setOriginFilter("");
              }}
            >
              Todos
            </button>
            <button
              type="button"
              className={`${styles.pill} ${pendingOnly ? styles.pillActive : pendingCount > 0 ? styles.pillPending : ""}`}
              onClick={() => setPendingOnly((v) => !v)}
            >
              <ActionIcon name="clock" size={13} />
              <span>{pendingCount > 0 ? `Pendentes · ${pendingCount}` : "Pendentes"}</span>
            </button>
            <button
              type="button"
              className={`${styles.pill} ${favoritesOnly ? styles.pillActive : ""}`}
              onClick={() => {
                setPage(1);
                setFavoritesOnly((v) => !v);
              }}
            >
              <ActionIcon name={favoritesOnly ? "star-filled" : "star"} size={13} />
              <span>Favoritos</span>
            </button>
            {livePlatforms.map((plat) => (
              <button
                key={plat}
                type="button"
                className={`${styles.pill} ${platform === plat ? styles.pillActive : ""}`}
                onClick={() => {
                  setPage(1);
                  setPlatform((cur) => (cur === plat ? "" : plat));
                }}
              >
                {plat}
              </button>
            ))}
            {origins.available.length > 0 || originFilter ? (
              <select
                aria-label="Origem do jogo"
                className={`${styles.pill} ${styles.originFilter} ${originFilter ? styles.pillActive : ""}`}
                value={originFilter}
                onChange={(event) => {
                  setPage(1);
                  setOriginFilter(event.target.value);
                }}
              >
                <option value="">Todas as origens</option>
                {origins.available.map((origin) => <option key={origin}>{origin}</option>)}
              </select>
            ) : null}
            <button
              type="button"
              className={`${styles.pill} ${conflictsOnly ? styles.pillActive : ""}`}
              onClick={() => setConflictsOnly((v) => !v)}
            >
              <ActionIcon name="alert" size={13} />
              <span>Com conflitos</span>
            </button>
          </div>

          <div className={styles.viewSwitch} role="group" aria-label="Modo de exibição">
            <button
              type="button"
              className={`${styles.viewBtn} ${viewMode === "cards" ? styles.viewBtnActive : ""}`}
              aria-pressed={viewMode === "cards"}
              onClick={() => setViewMode("cards")}
            >
              <ActionIcon name="grid" size={14} />
              <span>Grade</span>
            </button>
            <button
              type="button"
              className={`${styles.viewBtn} ${viewMode === "table" ? styles.viewBtnActive : ""}`}
              aria-pressed={viewMode === "table"}
              onClick={() => setViewMode("table")}
            >
              <ActionIcon name="list" size={14} />
              <span>Lista</span>
            </button>
          </div>
        </div>

        {loading && !data && unifiedItems.length === 0 ? (
          <GameCardSkeletonGrid count={itemsPerPage} />
        ) : !loading &&
        !errorMsg &&
        (data || localOnlyGames.length === 0 || originFilter) &&
        unifiedItems.length === 0 ? (
          <Panel>
            <h2 className={styles.emptyTitle}>Nenhum jogo encontrado</h2>
            <p className={styles.emptyBody}>
              Tente ajustar a busca ou limpar os filtros ativos.
            </p>
          </Panel>
        ) : viewMode === "table" ? (
          <div className={styles.listTable} role="table" aria-label="Tabela de jogos">
            <div className={styles.listHeader} role="row">
              <span role="columnheader">JOGO</span>
              <span role="columnheader">PLATAFORMA</span>
              <span role="columnheader">VERSÕES</span>
              <span role="columnheader">MODIFICADO</span>
              <span role="columnheader">ESTADO</span>
            </div>
            {pageItems.map((item) => {
              if (item.kind === "local") {
                const { local } = item;
                const monogram =
                  local.name
                    .split(/\s+/)
                    .filter(Boolean)
                    .slice(0, 2)
                    .map((w) => w[0]?.toUpperCase() ?? "")
                    .join("") || "PC";
                return (
                  <Link
                    key={`local-${local.kind}-${local.slug}`}
                    to={`/games/local/${local.slug}`}
                    role="row"
                    className={styles.listRow}
                  >
                    <span role="cell" style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
                      <span
                        className={styles.liveThumb}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          fontSize: 11,
                          fontWeight: 700,
                          color: "var(--text-primary)",
                          background: "var(--surface-panel-elevated)",
                        }}
                      >
                        {monogram}
                      </span>
                      <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {local.name}
                      </span>
                    </span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 13 }}>
                      {local.kind === "recomp" ? "Recompilados" : "PC"}{item.origin && ` · ${item.origin}`}
                    </span>
                    <span role="cell">0</span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 13 }}>
                      —
                    </span>
                    <span role="cell" style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      <StatusBadge
                        tone={local.accessible ? "info" : "warning"}
                        label={local.accessible ? "Aguardando 1º save" : "Pasta ausente"}
                      />
                    </span>
                  </Link>
                );
              }

              const { game } = item;
              return (
                <Fragment key={game.id}>
                  <Link to={`/games/${game.id}`} role="row" className={styles.listRow}>
                    <span role="cell" style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
                      <span className={styles.liveThumb}>
                        <GameCover
                          gameId={game.id}
                          name={game.name}
                          platform={game.platform}
                          fit="cover"
                          hasMedia={game.hasCover ?? true}
                        />
                      </span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {game.isFavorite ? (
                          <span style={{ color: "var(--text-warning)", display: "inline-flex", flexShrink: 0 }} aria-hidden="true">
                            <ActionIcon name="star-filled" size={12} />
                          </span>
                        ) : null}
                        <span>{game.name}</span>
                      </span>
                    </span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 13 }}>
                      {resolveGamePlatformLabel(game, backend.switchAgent?.games)}{item.origin && ` · ${item.origin}`}
                    </span>
                    <span role="cell">{game.versionCount}</span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 13 }}>
                      {formatDateTime(game.lastModified) || "—"}
                    </span>
                    <span role="cell" style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      {(() => {
                        const cmp = syncStatusMap[game.id];
                        if (cmp) {
                          if (cmp.state === "synced") return null;
                          return <SyncOriginBadge state={cmp.state} />;
                        }
                        if (game.openConflicts > 0) {
                          return (
                            <span className={styles.statusDotRow}>
                              <span className={styles.dotDanger} aria-hidden="true" />
                              <span style={{ fontSize: 13, color: "var(--text-error)" }}>
                                {pluralize(game.openConflicts, "conflito", "conflitos")}
                              </span>
                            </span>
                          );
                        }
                        return null;
                      })()}
                      {(() => {
                        const prof = getSwitchProfileBadge(game.name, game.platform);
                        return prof ? <Tag tone="neutral">{prof}</Tag> : null;
                      })()}
                    </span>
                  </Link>
                </Fragment>
              );
            })}
          </div>
        ) : (
          <div className={styles.liveCards}>
            {pageItems.map((item, idx) => {
              if (item.kind === "local") {
                const { local } = item;
                const palette = pickFallbackPalette(local.name);
                const isMenuOpen = contextMenu?.localSlug === local.slug && contextMenu?.name === local.name;
                return (
                  <div
                    key={`local-${local.kind}-${local.slug}`}
                    className={[
                      styles.liveCard,
                      isMenuOpen ? styles.liveCardMenuOpen : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setContextMenu({
                        x: Math.min(e.clientX, window.innerWidth - 248),
                        y: Math.min(e.clientY, window.innerHeight - 220),
                        name: local.name,
                        localSlug: local.slug,
                        localPath: local.path ?? null,
                        isPc: true,
                      });
                    }}
                  >
                    <Link
                      to={`/games/local/${local.slug}`}
                      title={local.name}
                      aria-label={local.name}
                      className={styles.liveCoverFrame}
                      style={{ background: palette.bg }}
                    >
                      <span
                        aria-hidden="true"
                        style={{
                          position: "absolute",
                          top: "-12%",
                          right: "-12%",
                          width: "78%",
                          aspectRatio: "1 / 1",
                          borderRadius: 9999,
                          background: palette.orb,
                          pointerEvents: "none",
                        }}
                      />
                      <span
                        aria-hidden="true"
                        style={{
                          position: "absolute",
                          left: 14,
                          bottom: 12,
                          right: 14,
                          fontSize: 13,
                          fontWeight: 800,
                          letterSpacing: "0.03em",
                          color: "#f4f5f7",
                          whiteSpace: "nowrap",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                        }}
                      >
                        {shortCoverLabel(local.name)}
                      </span>
                    </Link>
                    <div className={styles.cardTitleRow}>
                      <span
                        className={styles.cardTitle}
                        onClick={() => navigate(`/games/local/${local.slug}`)}
                      >
                        {local.name}
                      </span>
                      <button
                        type="button"
                        className={styles.cardMoreBtn}
                        aria-label={`Mais ações para ${local.name}`}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          const rect = e.currentTarget.getBoundingClientRect();
                          setContextMenu({
                            x: Math.min(Math.max(12, rect.right - 232), window.innerWidth - 248),
                            y: Math.min(rect.bottom + 6, window.innerHeight - 220),
                            name: local.name,
                            localSlug: local.slug,
                            localPath: local.path ?? null,
                            isPc: true,
                          });
                        }}
                      >
                        <ActionIcon name="more-horizontal" size={16} />
                      </button>
                    </div>
                    <div className={styles.cardMetaRow}>
                      <div className={styles.cardMetaLeft}>
                        <span className={styles.platformPill}>
                          {local.kind === "recomp" ? "Recompilados" : "PC"}{item.origin && ` · ${item.origin}`}
                        </span>
                      </div>
                      <span
                        className={local.accessible ? styles.statusPillInfo : styles.statusPillPending}
                      >
                        <ActionIcon name={local.accessible ? "clock" : "alert"} size={12} />
                        <span>{local.accessible ? "Aguardando 1º save" : "Pasta ausente"}</span>
                      </span>
                    </div>
                    <div className={styles.cardFooter}>
                      {local.accessible ? "Apenas neste PC" : "Pasta não encontrada"}
                    </div>
                  </div>
                );
              }

              const { game } = item;
              const hasConflict = game.openConflicts > 0;
              const isPlaying =
                Boolean(backend.pcAgent?.activeGame) &&
                backend.pcAgent!.activeGame!.trim().toLowerCase() === game.name.trim().toLowerCase();
              const prof = getSwitchProfileBadge(game.name, game.platform);
              const cmp = syncStatusMap[game.id];
              const platLabel = resolveGamePlatformLabel(game, backend.switchAgent?.games);
              const isPcEntry =
                platLabel === "PC" ||
                platLabel === "Recompilados" ||
                Boolean(
                  backend.pcAgent?.games.some(
                    (g) => g.name.trim().toLowerCase() === game.name.trim().toLowerCase(),
                  ),
                );
              const isMenuOpen = contextMenu?.gameId === game.id;
              const showConflict = hasConflict || cmp?.state === "diverged";
              const showPending = !showConflict && Boolean(cmp && isPendingSyncState(cmp.state));
              const footerText = formatCardSaveFooter({
                lastModified: game.lastModified,
                latestSize: game.latestSize,
                versionCount: game.versionCount,
              });
              return (
                <div
                  key={game.id}
                  style={{ animationDelay: `${Math.min(idx, 11) * 28}ms` }}
                  className={[
                    styles.liveCard,
                    showConflict ? styles.liveCardConflict : "",
                    isPlaying ? styles.liveCardPlaying : "",
                    isMenuOpen ? styles.liveCardMenuOpen : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    setContextMenu({
                      x: Math.min(e.clientX, window.innerWidth - 248),
                      y: Math.min(e.clientY, window.innerHeight - 220),
                      name: game.name,
                      gameId: game.id,
                      localPath: cmp?.local?.path ?? null,
                      isPc: isPcEntry,
                    });
                  }}
                >
                  <Link
                    to={`/games/${game.id}`}
                    viewTransition
                    title={game.name}
                    aria-label={game.name}
                    className={styles.liveCoverFrame}
                    style={{ viewTransitionName: `game-cover-${game.id}` }}
                  >
                    <GameCover
                      gameId={game.id}
                      name={game.name}
                      platform={game.platform}
                      fit="cover"
                      hasMedia={game.hasCover ?? true}
                    />
                    {isPlaying ? (
                      <span className={styles.playingBadge} aria-label="Jogando agora">
                        <span className={styles.playingDot} aria-hidden="true" />
                        Jogando agora
                      </span>
                    ) : null}
                    {game.isFavorite ? (
                      <span className={styles.favoriteBadge} aria-hidden="true">
                        <ActionIcon name="star-filled" size={12} />
                      </span>
                    ) : null}
                  </Link>
                  <div className={styles.cardTitleRow}>
                    <span
                      className={styles.cardTitle}
                      onClick={() => navigate(`/games/${game.id}`)}
                    >
                      {game.name}
                    </span>
                    <button
                      type="button"
                      className={styles.cardMoreBtn}
                      aria-label={`Mais ações para ${game.name}`}
                      onClick={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        const rect = e.currentTarget.getBoundingClientRect();
                        setContextMenu({
                          x: Math.min(Math.max(12, rect.right - 232), window.innerWidth - 248),
                          y: Math.min(rect.bottom + 6, window.innerHeight - 220),
                          name: game.name,
                          gameId: game.id,
                          localPath: cmp?.local?.path ?? null,
                          isPc: isPcEntry,
                        });
                      }}
                    >
                      <ActionIcon name="more-horizontal" size={16} />
                    </button>
                  </div>
                  <div className={styles.cardMetaRow}>
                    <div className={styles.cardMetaLeft}>
                      <span className={styles.platformPill}>{platLabel}{item.origin && ` · ${item.origin}`}</span>
                      {prof ? <span className={styles.profilePill}>{prof}</span> : null}
                    </div>
                    {showConflict ? (
                      <span className={styles.statusPillConflict}>
                        <ActionIcon name="alert" size={12} />
                        <span>Conflito</span>
                      </span>
                    ) : showPending ? (
                      <span className={styles.statusPillPending}>
                        <ActionIcon name="clock" size={12} />
                        <span>Pendente</span>
                      </span>
                    ) : (
                      <span
                        className={styles.statusCheck}
                        title="Sincronizado"
                        aria-label="Sincronizado"
                      >
                        <ActionIcon name="check" size={15} />
                      </span>
                    )}
                  </div>
                  <div className={styles.cardFooter}>{footerText}</div>
                </div>
              );
            })}
          </div>
        )}

        {totalPages > 1 ? (
          <div style={{ display: "flex", gap: 8, alignItems: "center", justifyContent: "space-between" }}>
            <span className={styles.summary}>
              Página {safePage} de {totalPages}
            </span>
            <div style={{ display: "flex", gap: 8 }}>
              <Button
                disabled={safePage <= 1 || loading}
                onClick={() => {
                  setPage((p) => Math.max(1, p - 1));
                  window.scrollTo?.({ top: 0, behavior: "smooth" });
                }}
              >
                ← Anterior
              </Button>
              <Button
                disabled={safePage >= totalPages || loading}
                onClick={() => {
                  setPage((p) => Math.min(totalPages, p + 1));
                  window.scrollTo?.({ top: 0, behavior: "smooth" });
                }}
              >
                Próxima →
              </Button>
            </div>
          </div>
        ) : null}
      </div>

      {contextMenu ? (
        <div
          className={styles.contextMenu}
          style={{ left: contextMenu.x, top: contextMenu.y }}
          role="menu"
          aria-label={`Ações para ${contextMenu.name}`}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            role="menuitem"
            className={styles.contextMenuItem}
            onClick={() => {
              const name = contextMenu.name;
              setContextMenu(null);
              void tauriClient
                .runPcAgentSync(name)
                .then(() => {
                  toast.success(`Sincronização de "${name}" concluída.`);
                  void loadGames();
                })
                .catch((err) => toast.error(normalizeCommandError(err).message));
            }}
          >
            <ActionIcon name="sync" size={15} />
            <span>Sincronizar agora</span>
          </button>
          {contextMenu.localPath ? (
            <button
              type="button"
              role="menuitem"
              className={styles.contextMenuItem}
              onClick={() => {
                const p = contextMenu.localPath!;
                setContextMenu(null);
                void tauriClient.openLocalSaveDir(p).catch((err) => {
                  toast.error(normalizeCommandError(err).message);
                });
              }}
            >
              <ActionIcon name="folder" size={15} />
              <span>Abrir pasta do jogo</span>
            </button>
          ) : null}
          {contextMenu.isPc && contextMenu.gameId ? (
            <button
              type="button"
              role="menuitem"
              className={styles.contextMenuItem}
              onClick={() => {
                const id = contextMenu.gameId!;
                setContextMenu(null);
                navigate(`/games/${id}?tab=pc`);
              }}
            >
              <ActionIcon name="settings" size={15} />
              <span>Gerenciar prefixo Proton…</span>
            </button>
          ) : null}
          {contextMenu.isPc ? (
            <>
              <div className={styles.contextMenuDivider} role="separator" />
              <button
                type="button"
                role="menuitem"
                className={`${styles.contextMenuItem} ${styles.contextMenuDanger}`}
                onClick={() => {
                  const name = contextMenu.name;
                  const gameId = contextMenu.gameId;
                  setContextMenu(null);
                  setUninstallTarget({ name, gameId });
                }}
              >
                <ActionIcon name="trash" size={15} />
                <span>Desinstalar deste PC…</span>
              </button>
            </>
          ) : null}
        </div>
      ) : null}

      {addGameOpen ? (
        <AddGameSheet
          steamRunning={Boolean(backend.pcAgent?.steamRunning)}
          libraries={libraries}
          protonTools={[]}
          createDesktopIconsOnDesktop={true}
          onClose={() => setAddGameOpen(false)}
          onCompleted={(res) => {
            setAddGameOpen(false);
            toast.success(`"${res.gameName}" adicionado!`);
            void loadGames();
            void backend.refreshPcAgent();
          }}
        />
      ) : null}

      <UninstallGameSheet
        open={uninstallTarget !== null}
        gameName={uninstallTarget?.name ?? ""}
        appId={uninstallTarget?.appId ?? null}
        onClose={() => setUninstallTarget(null)}
        onOpenPcSync={() => {
          setUninstallTarget(null);
          navigate("/pc-sync");
        }}
        onDeleteFromServer={
          uninstallTarget?.gameId
            ? () => {
                const id = uninstallTarget.gameId!;
                setUninstallTarget(null);
                navigate(`/games/${id}?tab=options`);
              }
            : undefined
        }
        onUninstalled={(res) => {
          setUninstallTarget(null);
          toast.success(
            res.warnings.length > 0
              ? `"${res.gameName}" limpo com aviso: ${res.warnings.join(" · ")}`
              : `"${res.gameName}" removido deste PC (saves preservados no servidor).`,
          );
          void backend.refreshPcAgent();
          void loadGames();
        }}
      />
    </>
  );
}
