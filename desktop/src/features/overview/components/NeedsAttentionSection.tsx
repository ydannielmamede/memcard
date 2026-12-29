import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, LinkButton } from "../../../components/ui/Button";
import { formatSaveMetaLine, pluralize } from "../../../services/formatters";
import { resolveGamePlatformLabel } from "../../../services/platformLabels";
import type {
  GameSummaryDto,
  GameSyncComparisonDto,
  SwitchGameDto,
} from "../../../services/types";
import { GameCover } from "../../games/components/GameCover";
import { SyncOriginBadge } from "../../games/components/SyncOriginBadge";
import { TimelineIcon } from "../../games/components/TimelineIcons";
import styles from "../OverviewPage.module.css";

const INITIAL_VISIBLE = 4;

export type NeedsAttentionSectionProps = {
  games: GameSummaryDto[];
  comparisons: Record<number, GameSyncComparisonDto>;
  switchGames?: SwitchGameDto[];
  localDeviceName?: string | null;
  busyGameId: number | null;
  onQuickPull: (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => void;
  onQuickPush: (game: GameSummaryDto, cmp: GameSyncComparisonDto | undefined) => void;
};

function getAttentionReason(game: GameSummaryDto, cmp?: GameSyncComparisonDto): string {
  if (game.openConflicts > 0) return "Local e servidor divergiram";
  const state = cmp?.state;
  if (state === "diverged") return "Arquivo local diferente do servidor";
  if (state === "local_ahead") return "Save alterado neste PC";
  if (state === "local_only") return "Save apenas neste PC";
  if (state === "server_ahead") return "Nova versão no servidor";
  if (state === "unverified") {
    if (cmp?.recommendedAction === "configure_path") {
      return "Pasta local não encontrada";
    }
    return "Causa não verificável automaticamente";
  }
  return "";
}

export function NeedsAttentionSection({
  games,
  comparisons,
  switchGames,
  localDeviceName = null,
  busyGameId,
  onQuickPull,
  onQuickPush,
}: NeedsAttentionSectionProps) {
  const [expanded, setExpanded] = useState(false);
  const [confirmPullGameId, setConfirmPullGameId] = useState<number | null>(null);

  if (games.length === 0) return null;

  const visibleGames = expanded ? games : games.slice(0, INITIAL_VISIBLE);
  const hiddenCount = Math.max(0, games.length - INITIAL_VISIBLE);

  return (
    <section className={styles.sectionCard} aria-label="Precisa de atenção">
      <div className={styles.sectionHeader}>
        <h2 className={styles.sectionHeading}>Precisa de atenção</h2>
        <span className={styles.sectionCount}>
          {pluralize(games.length, "item", "itens")}
        </span>
      </div>

      <div className={styles.compactList}>
        {visibleGames.map((game) => {
          const cmp = comparisons[game.id];
          const hasServerConflict = game.openConflicts > 0;
          const state = hasServerConflict ? "diverged" : (cmp?.state ?? "unverified");
          const isBusy = busyGameId === game.id;
          const showPullConfirm = confirmPullGameId === game.id;
          const isLocalDiverged = !hasServerConflict && state === "diverged";
          const canPull = state === "server_ahead";
          const canPush = state === "local_ahead" || state === "local_only";
          const isUnverified = state === "unverified";
          const needsConfigurePath =
            isUnverified && cmp?.recommendedAction === "configure_path";
          const metaLine = formatSaveMetaLine({
            lastModified: game.lastModified,
            size: game.latestSize,
            latestDevice: game.latestDevice,
            localDeviceName,
            reason: getAttentionReason(game, cmp),
          });
          const platformLabel = resolveGamePlatformLabel(game, switchGames);

          return (
            <div key={game.id} className={styles.compactRowWrap}>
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
                    </div>
                    <span className={styles.compactMeta}>{metaLine}</span>
                  </div>
                </Link>

                <div className={styles.compactRight}>
                  <SyncOriginBadge
                    state={state}
                    labelOverride={isLocalDiverged ? "Divergência local" : undefined}
                  />
                  {hasServerConflict ? (
                    <LinkButton to="/conflicts" tone="danger">
                      Resolver
                    </LinkButton>
                  ) : isLocalDiverged ? (
                    <LinkButton to={`/games/${game.id}`} tone="danger">
                      Comparar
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
                  ) : needsConfigurePath ? (
                    <LinkButton to={`/games/${game.id}`}>Configurar pasta…</LinkButton>
                  ) : (
                    <LinkButton to={`/games/${game.id}`}>Ver detalhes</LinkButton>
                  )}
                </div>
              </div>

              {showPullConfirm ? (
                <div
                  className={styles.inlinePullConfirm}
                  role="region"
                  aria-label={`Confirmar download de ${game.name}`}
                >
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

      {hiddenCount > 0 ? (
        <div className={styles.sectionFooter}>
          <Button onClick={() => setExpanded((prev) => !prev)}>
            {expanded ? "Mostrar menos" : `Mostrar mais (${hiddenCount})`}
          </Button>
        </div>
      ) : null}
    </section>
  );
}
