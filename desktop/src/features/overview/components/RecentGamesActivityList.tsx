import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, LinkButton } from "../../../components/ui/Button";
import { formatShortTimestamp } from "../../../components/ui/DataStateBanner";
import { formatPlatformLabel } from "../../../services/platformLabels";
import type { GameSummaryDto, GameSyncComparisonDto } from "../../../services/types";
import { GameCover } from "../../games/components/GameCover";
import { SyncOriginBadge } from "../../games/components/SyncOriginBadge";
import { TimelineIcon } from "../../games/components/TimelineIcons";
import styles from "../OverviewPage.module.css";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

function buildOriginMeta(game: GameSummaryDto, cmp?: GameSyncComparisonDto): string {
  const parts: string[] = [];
  if (cmp?.state === "diverged" || game.openConflicts > 0) {
    parts.push("Local × Servidor divergiram");
  } else if (cmp?.state === "server_ahead") {
    parts.push(
      game.latestDevice
        ? `Servidor recebeu nova versão (${game.latestDevice})`
        : "Servidor recebeu nova versão",
    );
  } else if (cmp?.state === "local_ahead") {
    parts.push("Save local alterado");
  } else if (cmp?.state === "server_only") {
    parts.push(game.latestDevice ? `Servidor (${game.latestDevice})` : "Servidor");
  } else if (cmp?.state === "local_only") {
    parts.push("Local");
  } else if (cmp?.state === "synced") {
    parts.push(game.latestDevice ? `Local · ${game.latestDevice}` : "Local");
  } else {
    parts.push(game.latestDevice ? `Servidor (${game.latestDevice})` : "Servidor");
  }

  const ts = game.lastModified ? formatShortTimestamp(game.lastModified) : "";
  if (ts) parts.push(ts);
  const sz = formatBytes(game.latestSize);
  if (sz) parts.push(sz);
  return parts.join(" · ");
}

export type RecentGamesActivityListProps = {
  games: GameSummaryDto[];
  comparisons: Record<number, GameSyncComparisonDto>;
  loading: boolean;
  totalGamesCount: number;
  busyGameId: number | null;
  activeGameName?: string | null;
  onQuickPull: (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => void;
  onQuickPush: (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => void;
};

export function RecentGamesActivityList({
  games,
  comparisons,
  loading,
  totalGamesCount,
  busyGameId,
  activeGameName = null,
  onQuickPull,
  onQuickPush,
}: RecentGamesActivityListProps) {
  const [confirmPullGameId, setConfirmPullGameId] = useState<number | null>(null);
  const activeKey = (activeGameName ?? "").trim().toLowerCase();

  return (
    <section className={styles.recentCard} aria-label="Jogos com atividade recente">
      <div className={styles.recentHeader}>
        <h2 className={styles.recentTitle}>Jogos com atividade recente</h2>
        <Link to="/games" className={styles.recentMoreLink}>
          {`Ver catálogo (${totalGamesCount.toLocaleString("pt-BR")}) →`}
        </Link>
      </div>

      {loading && games.length === 0 ? (
        <p className={styles.recentEmpty}>Carregando jogos recentes…</p>
      ) : games.length === 0 ? (
        <p className={styles.recentEmpty}>
          Nenhum jogo catalogado ainda. Sincronize seus saves ou configure em Jogos no PC.
        </p>
      ) : (
        <div className={styles.recentList}>
          {games.map((game) => {
            const cmp = comparisons[game.id];
            const state = game.openConflicts > 0 ? "diverged" : (cmp?.state ?? "server_only");
            const isBusy = busyGameId === game.id;
            const showPullConfirm = confirmPullGameId === game.id;
            const canPull = state === "server_ahead";
            const canPush = state === "local_ahead" || state === "local_only";
            const isConflict = state === "diverged";
            const isPlaying = Boolean(activeKey) && game.name.trim().toLowerCase() === activeKey;

            return (
              <div
                key={game.id}
                className={[styles.recentRowWrap, isPlaying ? styles.recentRowPlaying : ""]
                  .filter(Boolean)
                  .join(" ")}
              >
                <div className={styles.recentRow}>
                  <Link to={`/games/${game.id}`} viewTransition className={styles.recentGameLink}>
                    <div className={styles.recentCover}>
                      <GameCover
                        gameId={game.id}
                        name={game.name}
                        platform={game.platform}
                        kind="cover"
                        fit="cover"
                        hasMedia={Boolean(game.hasCover)}
                      />
                    </div>
                    <div className={styles.recentInfo}>
                      <div className={styles.recentNameLine}>
                        <span className={styles.recentGameName}>{game.name}</span>
                        <span className={styles.recentPlatform}>
                          {formatPlatformLabel(game.platform)}
                        </span>
                        {isPlaying ? (
                          <span className={styles.recentPlayingBadge} aria-label="Jogando agora">
                            <span className={styles.recentPlayingDot} aria-hidden="true" />
                            Jogando agora
                          </span>
                        ) : null}
                      </div>
                      <span className={styles.recentMeta}>{buildOriginMeta(game, cmp)}</span>
                    </div>
                  </Link>

                  <div className={styles.recentRight}>
                    <SyncOriginBadge state={state} />
                    {isConflict ? (
                      <LinkButton to="/conflicts" tone="danger">
                        Resolver
                      </LinkButton>
                    ) : canPull ? (
                      <Button
                        disabled={isBusy}
                        onClick={() => {
                          if (cmp?.local?.exists) {
                            setConfirmPullGameId(showPullConfirm ? null : game.id);
                          } else {
                            onQuickPull(game, cmp);
                          }
                        }}
                      >
                        <TimelineIcon name="download" size={13} />
                        {isBusy ? "Baixando…" : "Baixar"}
                      </Button>
                    ) : canPush ? (
                      <Button disabled={isBusy} onClick={() => onQuickPush(game, cmp)}>
                        <TimelineIcon name="upload" size={13} />
                        {isBusy ? "Enviando…" : "Enviar"}
                      </Button>
                    ) : (
                      <Link
                        to={`/games/${game.id}`}
                        className={styles.recentArrowLink}
                        aria-label={`Abrir detalhes de ${game.name}`}
                      >
                        →
                      </Link>
                    )}
                  </div>
                </div>

                {showPullConfirm ? (
                  <div className={styles.inlinePullConfirm} role="region" aria-label={`Confirmar download de ${game.name}`}>
                    <span className={styles.inlinePullText}>
                      Substituir o save local de &ldquo;{game.name}&rdquo; pela versão mais recente do servidor? Um backup local é criado antes.
                    </span>
                    <div className={styles.inlinePullActions}>
                      <Button
                        tone="accent"
                        disabled={isBusy}
                        onClick={() => {
                          setConfirmPullGameId(null);
                          onQuickPull(game, cmp);
                        }}
                      >
                        Confirmar download
                      </Button>
                      <Button disabled={isBusy} onClick={() => setConfirmPullGameId(null)}>
                        Cancelar
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
