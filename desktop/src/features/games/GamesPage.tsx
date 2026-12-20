import { useCallback, useEffect, useMemo, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button, LinkButton } from "../../components/ui/Button";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { GamesPageDto } from "../../services/types";
import { GameCard } from "./components/GameCard";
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
 * Em runtime Tauri, consulta `/api/v1/games/` com busca, filtros, paginação e IDs reais.
 */
export function GamesPage({ variant }: { variant?: string }) {
  const activeVariant = normalizeGamesVariant(variant);
  const backend = useBackend();
  const { openDialog } = useDialog();
  const [query, setQuery] = useState("");
  const [platform, setPlatform] = useState(activeVariant === "platform-pc" ? "PC" : "");
  const [favoritesOnly, setFavoritesOnly] = useState(activeVariant === "favorites");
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

  const games = data?.games ?? [];

  return (
    <>
      <PageHeader
        eyebrow="BIBLIOTECA"
        title="Jogos"
        subtitle="Catálogo em tempo real sincronizado com o servidor MemCard."
      />
      <div className={styles.content}>
        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(data?.fromCache)}
          fetchedAt={data?.fetchedAt ?? null}
          onRefresh={() => void loadGames()}
          emptyText={
            !loading && !errorMsg && data && data.games.length === 0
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
                padding: "8px 12px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <input
              type="text"
              aria-label="Filtrar plataforma"
              placeholder="Plataforma (ex.: PC, SNES)"
              value={platform}
              onChange={(e) => {
                setPage(1);
                setPlatform(e.target.value);
              }}
              style={{
                width: 190,
                padding: "8px 12px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13 }}>
              <input
                type="checkbox"
                checked={favoritesOnly}
                onChange={(e) => {
                  setPage(1);
                  setFavoritesOnly(e.target.checked);
                }}
              />
              Somente favoritos
            </label>
          </div>
        </Panel>

        {data ? (
          <p className={styles.summary}>
            Página {data.page} de {Math.max(1, data.numPages)} · {data.total} jogo(s) encontrado(s)
          </p>
        ) : null}

        <div className={styles.cards}>
          {games.map((game) => (
            <Panel key={game.id}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                <div>
                  <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                    {game.isFavorite ? "★ " : ""}
                    {game.name}
                  </h2>
                  <p className={styles.emptyBody}>
                    {game.platform}
                    {game.core ? ` · ${game.core}` : ""} · {game.versionCount} versão(ões)
                  </p>
                </div>
                {game.openConflicts > 0 ? (
                  <Tag tone="warning">{game.openConflicts} conflito(s)</Tag>
                ) : (
                  <Tag tone="neutral">ID #{game.id}</Tag>
                )}
              </div>
              <div style={{ marginTop: 12, display: "flex", gap: 8 }}>
                <LinkButton to={`/games/${game.id}`} tone="accent">
                  Abrir detalhes
                </LinkButton>
              </div>
            </Panel>
          ))}
        </div>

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
