import { Link } from "react-router-dom";
import { LinkButton } from "../../../components/ui/Button";
import { formatSaveMetaLine, formatTimeOnly } from "../../../services/formatters";
import { resolveGamePlatformLabel } from "../../../services/platformLabels";
import type {
  GameSummaryDto,
  GameSyncComparisonDto,
  SwitchGameDto,
} from "../../../services/types";
import { GameCover } from "../../games/components/GameCover";
import { SyncOriginBadge } from "../../games/components/SyncOriginBadge";
import styles from "../OverviewPage.module.css";

export type RecentGamesActivityListProps = {
  games: GameSummaryDto[];
  comparisons: Record<number, GameSyncComparisonDto>;
  switchGames?: SwitchGameDto[];
  localDeviceName?: string | null;
  loading: boolean;
  totalGamesCount: number;
  activeGameName?: string | null;
  isOfflineCache?: boolean;
  cacheTimeIso?: string | null;
  emptyTotal?: boolean;
};

export function RecentGamesActivityList({
  games,
  comparisons,
  switchGames,
  localDeviceName = null,
  loading,
  totalGamesCount,
  activeGameName = null,
  isOfflineCache = false,
  cacheTimeIso = null,
  emptyTotal = false,
}: RecentGamesActivityListProps) {
  const activeKey = (activeGameName ?? "").trim().toLowerCase();
  const cacheHhmm = isOfflineCache && cacheTimeIso ? formatTimeOnly(cacheTimeIso) : "";

  if (emptyTotal && !loading && games.length === 0) {
    return (
      <section className={styles.emptyCard} aria-label="Atividade recente">
        <svg
          width="30"
          height="30"
          viewBox="0 0 24 24"
          fill="none"
          className={styles.emptyIcon}
          aria-hidden="true"
        >
          <rect x="3" y="4" width="18" height="16" rx="3" stroke="currentColor" strokeWidth="1.6" />
          <path d="M3 10h18M9 15h6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
        <h2 className={styles.emptyTitle}>Nenhum save recente por aqui</h2>
        <p className={styles.emptyBody}>
          Adicione seus jogos em Este PC ou sincronize saves já guardados no servidor para acompanhar tudo nesta tela.
        </p>
        <LinkButton to="/pc-sync">Adicionar jogo em Este PC</LinkButton>
      </section>
    );
  }

  return (
    <section
      className={[styles.sectionCard, isOfflineCache ? styles.sectionCardMuted : ""]
        .filter(Boolean)
        .join(" ")}
      aria-label="Atividade recente"
    >
      <div className={styles.sectionHeader}>
        <h2 className={styles.sectionHeading}>Atividade recente</h2>
        <Link to="/games" className={styles.sectionMoreLink}>
          {cacheHhmm
            ? `Cache de ${cacheHhmm} · Ver catálogo (${totalGamesCount.toLocaleString("pt-BR")}) →`
            : `Ver catálogo (${totalGamesCount.toLocaleString("pt-BR")}) →`}
        </Link>
      </div>

      {loading && games.length === 0 ? (
        <p className={styles.recentEmpty}>Carregando jogos recentes…</p>
      ) : games.length === 0 ? (
        <p className={styles.recentEmpty}>
          Todos os jogos recentes estão listados em &ldquo;Precisa de atenção&rdquo; acima.
        </p>
      ) : (
        <div className={styles.compactList}>
          {games.map((game) => {
            const cmp = comparisons[game.id];
            const state = game.openConflicts > 0 ? "diverged" : (cmp?.state ?? "server_only");
            const isPlaying = Boolean(activeKey) && game.name.trim().toLowerCase() === activeKey;
            const platformLabel = resolveGamePlatformLabel(game, switchGames);
            const metaLine = formatSaveMetaLine({
              lastModified: game.lastModified,
              size: game.latestSize,
              latestDevice: game.latestDevice,
              localDeviceName,
            });

            return (
              <div
                key={game.id}
                className={[styles.compactRowWrap, isPlaying ? styles.recentRowPlaying : ""]
                  .filter(Boolean)
                  .join(" ")}
              >
                <div className={styles.compactRow}>
                  <Link to={`/games/${game.id}`} viewTransition className={styles.compactGameLink}>
                    <div className={styles.compactCover}>
                      <GameCover
                        gameId={game.id}
                        name={game.name}
                        platform={game.platform}
                        kind="cover"
                        fit="cover"
                        hasMedia={Boolean(game.hasCover)}
                      />
                    </div>
                    <div className={styles.compactInfo}>
                      <div className={styles.compactNameLine}>
                        <span className={styles.compactGameName}>{game.name}</span>
                        <span className={styles.compactPlatform}>{platformLabel}</span>
                        {isPlaying ? (
                          <span className={styles.recentPlayingBadge} aria-label="Jogando agora">
                            <span className={styles.recentPlayingDot} aria-hidden="true" />
                            Jogando agora
                          </span>
                        ) : null}
                      </div>
                      <span className={styles.compactMeta}>{metaLine}</span>
                    </div>
                  </Link>

                  <div className={styles.compactRight}>
                    <SyncOriginBadge state={state} />
                    <Link
                      to={`/games/${game.id}`}
                      className={styles.recentArrowLink}
                      aria-label={`Abrir detalhes de ${game.name}`}
                    >
                      →
                    </Link>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
