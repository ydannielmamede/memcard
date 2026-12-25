import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner, formatShortTimestamp } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GamesPageDto } from "../../services/types";
import { GameCard } from "./components/GameCard";
import { GameCover } from "./components/GameCover";
import { findSelectedJksvProfile } from "../switch-sync/jksvProfiles";
import { formatPlatformLabel, isRecompPlatform } from "../../services/platformLabels";
import { GamesTable } from "./components/GamesTable";
import { GamesToolbar } from "./components/GamesToolbar";
import { SafeLibraryNotice } from "./components/SafeLibraryNotice";
import {
  filterCatalogGames,
  getCatalogSummary,
  normalizeGamesVariant,
} from "./mocks/catalog";
import styles from "./GamesPage.module.css";

/**
 * Catálogo de jogos. Frames Figma: 2:233, 2:865, 2:4372, 2:4504, 2:4635.
 * Em runtime Tauri, consulta `/api/v1/games/` com capas reais, filtros, tabela/grade e paginação.
 */
export function GamesPage({ variant }: { variant?: string }) {
  const activeVariant = normalizeGamesVariant(variant);
  const location = useLocation();
  const backend = useBackend();
  const { openDialog } = useDialog();
  const [deletedBanner, setDeletedBanner] = useState<string | null>(() => {
    const state = location.state as { deletedMessage?: string } | null;
    return state?.deletedMessage ?? null;
  });
  const [query, setQuery] = useState("");
  const [platform, setPlatform] = useState(activeVariant === "platform-pc" ? "PC" : "");
  const [favoritesOnly, setFavoritesOnly] = useState(activeVariant === "favorites");
  const [conflictsOnly, setConflictsOnly] = useState(false);
  const [viewMode, setViewMode] = useState<"cards" | "table">(
    activeVariant === "table" ? "table" : "cards",
  );
  const [page, setPage] = useState(1);
  const [data, setData] = useState<GamesPageDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadGames = useCallback(async () => {
    if (!backend.isTauri) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.listGames({
        query: query.trim() || undefined,
        platform: platform.trim() || undefined,
        favoritesOnly,
        page,
        perPage: 24,
      });
      setData(res);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri, favoritesOnly, page, platform, query]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const timer = window.setTimeout(() => {
      void loadGames();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [backend.isTauri, loadGames]);

  const filteredGames = useMemo(
    () => (backend.isTauri ? [] : filterCatalogGames(activeVariant, query)),
    [activeVariant, backend.isTauri, query],
  );

  const summary = useMemo(
    () => (backend.isTauri ? "" : getCatalogSummary(activeVariant, filteredGames.length, query)),
    [activeVariant, backend.isTauri, filteredGames.length, query],
  );

  const livePlatforms = useMemo(() => {
    if (!data) return [];
    return Array.from(
      new Set(data.games.map((g) => g.platform.trim()).filter(Boolean)),
    ).sort();
  }, [data]);

  const displayedLiveGames = useMemo(() => {
    const base = data?.games ?? [];
    return conflictsOnly ? base.filter((g) => g.openConflicts > 0) : base;
  }, [conflictsOnly, data]);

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
          eyebrow="BIBLIOTECA"
          title="Jogos"
          subtitle="Consulte saves catalogados sem abrir jogos nem sobrescrever arquivos."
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
              <SafeLibraryNotice />
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="BIBLIOTECA"
        title="Jogos"
        subtitle="Catálogo em tempo real com capas, versões e status de conflito do servidor MemCard."
      />
      <div className={styles.content}>
        {deletedBanner ? (
          <Callout tone="success" onDismiss={() => setDeletedBanner(null)}>
            {deletedBanner}
          </Callout>
        ) : null}
        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(data?.fromCache)}
          fetchedAt={data?.fetchedAt ?? null}
          onRefresh={() => void loadGames()}
          emptyText={
            !loading && !errorMsg && data && displayedLiveGames.length === 0
              ? "Nenhum jogo encontrado para os filtros informados."
              : null
          }
        />

        <Panel>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
            <input
              type="search"
              aria-label="Buscar jogos"
              placeholder="Buscar por nome, plataforma ou core…"
              value={query}
              onChange={(e) => {
                setPage(1);
                setQuery(e.target.value);
              }}
              style={{
                flex: "1 1 240px",
                padding: "9px 12px",
                borderRadius: 8,
                border: "1px solid var(--border-default)",
                background: "var(--surface-base, var(--bg))",
                color: "var(--text-primary)",
                fontSize: 13,
              }}
            />
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <Button
                tone={viewMode === "cards" ? "accent" : "default"}
                onClick={() => setViewMode("cards")}
              >
                Grade
              </Button>
              <Button
                tone={viewMode === "table" ? "accent" : "default"}
                onClick={() => setViewMode("table")}
              >
                Tabela
              </Button>
            </div>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10, alignItems: "center" }}>
            <Button
              tone={!favoritesOnly && !conflictsOnly && !platform ? "accent" : "default"}
              onClick={() => {
                setPage(1);
                setFavoritesOnly(false);
                setConflictsOnly(false);
                setPlatform("");
              }}
            >
              Todos
            </Button>
            <Button
              tone={favoritesOnly ? "accent" : "default"}
              onClick={() => {
                setPage(1);
                setFavoritesOnly((v) => !v);
              }}
            >
              ★ Favoritos
            </Button>
            <Button
              tone={conflictsOnly ? "accent" : "default"}
              onClick={() => setConflictsOnly((v) => !v)}
            >
              △ Com conflitos
            </Button>
            {livePlatforms.map((plat) => (
              <Button
                key={plat}
                tone={platform === plat ? "accent" : "default"}
                onClick={() => {
                  setPage(1);
                  setPlatform((cur) => (cur === plat ? "" : plat));
                }}
              >
                {formatPlatformLabel(plat)}
              </Button>
            ))}
          </div>
        </Panel>

        {data ? (
          <p className={styles.summary}>
            Página {data.page} de {Math.max(1, data.numPages)} · {data.total} jogo(s) catalogado(s)
          </p>
        ) : null}

        {viewMode === "table" ? (
          <Panel>
            <div role="table" aria-label="Tabela de jogos" style={{ display: "flex", flexDirection: "column" }}>
              <div
                role="row"
                style={{
                  display: "grid",
                  gridTemplateColumns: "2.2fr 1fr 0.8fr 1.2fr 1fr",
                  gap: 12,
                  padding: "8px 6px",
                  fontSize: 11,
                  fontWeight: 600,
                  color: "var(--text-secondary)",
                  borderBottom: "1px solid var(--border-default)",
                }}
              >
                <span role="columnheader">JOGO</span>
                <span role="columnheader">PLATAFORMA</span>
                <span role="columnheader">VERSÕES</span>
                <span role="columnheader">ÚLTIMA ATIVIDADE</span>
                <span role="columnheader">STATUS</span>
              </div>
              {displayedLiveGames.map((game) => (
                <Fragment key={game.id}>
                  <Link
                    to={`/games/${game.id}`}
                    role="row"
                    style={{
                      display: "grid",
                      gridTemplateColumns: "2.2fr 1fr 0.8fr 1.2fr 1fr",
                      gap: 12,
                      padding: "10px 6px",
                      alignItems: "center",
                      borderBottom: "1px solid var(--border-default)",
                      fontSize: 13,
                      color: "var(--text-primary)",
                    }}
                  >
                    <span role="cell" style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                      <span className={styles.liveThumb}>
                        <GameCover
                          gameId={game.id}
                          name={game.name}
                          platform={game.platform}
                          fit="contain"
                          hasMedia={game.hasCover ?? true}
                        />
                      </span>
                      <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {game.isFavorite ? "★ " : ""}
                        {game.name}
                      </span>
                    </span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 12 }}>
                      {formatPlatformLabel(game.platform)}
                      {game.core ? ` · ${game.core}` : ""}
                    </span>
                    <span role="cell">{game.versionCount}</span>
                    <span role="cell" style={{ color: "var(--text-secondary)", fontSize: 12 }}>
                      {formatShortTimestamp(game.lastModified) || "—"}
                    </span>
                    <span role="cell" style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      {(() => {
                        const prof = getSwitchProfileBadge(game.name, game.platform);
                        return prof ? <Tag tone="neutral">{`Perfil: ${prof}`}</Tag> : null;
                      })()}
                      {game.openConflicts > 0 ? (
                        <Tag tone="warning">{game.openConflicts} conflito(s)</Tag>
                      ) : (
                        <Tag tone="success">Sincronizado</Tag>
                      )}
                    </span>
                  </Link>
                </Fragment>
              ))}
            </div>
          </Panel>
        ) : (
          <div className={styles.liveCards}>
            {displayedLiveGames.map((game) => (
              <Link
                key={game.id}
                to={`/games/${game.id}`}
                className={styles.liveCard}
              >
                <div className={styles.liveCoverFrame}>
                  <GameCover
                    gameId={game.id}
                    name={game.name}
                    platform={game.platform}
                    fit="contain"
                    hasMedia={game.hasCover ?? true}
                  />
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0 }}>
                  <h2
                    style={{
                      fontSize: 15,
                      fontWeight: 600,
                      lineHeight: "20px",
                      color: "var(--text-primary)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {game.isFavorite ? "★ " : ""}
                    {game.name}
                  </h2>
                  <p style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {formatPlatformLabel(game.platform)}
                    {game.core ? ` · ${game.core}` : ""}
                  </p>
                  <p style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                    {game.versionCount} versão(ões)
                    {game.lastModified ? ` · ${formatShortTimestamp(game.lastModified)}` : ""}
                  </p>
                </div>
                <div style={{ display: "flex", gap: 6, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", marginTop: "auto" }}>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    {game.openConflicts > 0 ? (
                      <Tag tone="warning">{game.openConflicts} conflito(s)</Tag>
                    ) : (
                      <Tag tone="success">OK</Tag>
                    )}
                    {(() => {
                      const prof = getSwitchProfileBadge(game.name, game.platform);
                      return prof ? <Tag tone="neutral">{`Perfil: ${prof}`}</Tag> : null;
                    })()}
                  </div>
                  <span style={{ fontSize: 12, fontWeight: 600, color: "var(--accent-primary)" }}>
                    Abrir →
                  </span>
                </div>
              </Link>
            ))}
          </div>
        )}

        {data && data.numPages > 1 ? (
          <div style={{ display: "flex", gap: 8, alignItems: "center", justifyContent: "flex-end" }}>
            <Button
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              ← Anterior
            </Button>
            <Button
              disabled={page >= data.numPages || loading}
              onClick={() => setPage((p) => p + 1)}
            >
              Próxima →
            </Button>
          </div>
        ) : null}

        <SafeLibraryNotice />
      </div>
    </>
  );
}
