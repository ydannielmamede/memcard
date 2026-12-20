import { useMemo, useState } from "react";
import { useDialog } from "../../app/providers/Dialogs";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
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
 */
export function GamesPage({ variant }: { variant?: string }) {
  const activeVariant = normalizeGamesVariant(variant);
  const { openDialog } = useDialog();
  const [query, setQuery] = useState("");

  const filteredGames = useMemo(
    () => filterCatalogGames(activeVariant, query),
    [activeVariant, query],
  );

  const summary = useMemo(
    () => getCatalogSummary(activeVariant, filteredGames.length, query),
    [activeVariant, filteredGames.length, query],
  );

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
