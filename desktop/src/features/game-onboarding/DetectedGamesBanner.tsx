import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Tag } from "../../components/ui/Tag";
import { ToggleSwitch } from "../../components/ui/ToggleSwitch";
import { pluralize } from "../../services/formatters";
import type { DetectedLibraryGameDto } from "../../services/types";
import styles from "./DetectedGamesBanner.module.css";

type DetectedGamesBannerProps = {
  games: DetectedLibraryGameDto[];
  mode: "compact" | "section";
  busy?: boolean;
  autoImportEnabled?: boolean;
  onToggleAutoImport?: (enabled: boolean) => void;
  onConfigure: (game: DetectedLibraryGameDto) => void;
  onDismiss: (id: string) => void;
};

export function DetectedGamesBanner({
  games,
  mode,
  busy = false,
  autoImportEnabled = false,
  onToggleAutoImport,
  onConfigure,
  onDismiss,
}: DetectedGamesBannerProps) {
  if (mode === "compact") {
    if (games.length === 0) return null;
    const first = games[0];
    const extraCount = games.length - 1;
    const exeBase = first.candidateExe
      ? first.candidateExe.split("/").pop() ?? first.candidateExe
      : null;
    return (
      <div className={styles.compactBanner} role="region" aria-label="Novo jogo detectado">
        <div className={styles.cardLeft}>
          <span className={styles.iconBadge} aria-hidden="true">
            <ActionIcon name="sparkles" size={16} />
          </span>
          <div className={styles.compactText}>
            <div className={styles.compactTitle}>
              <span>
                Novo jogo encontrado em {first.subdir}: {first.folderName}
              </span>
              <Tag tone="info">Detectado agora</Tag>
              {extraCount > 0 ? (
                <Tag tone="neutral">+{pluralize(extraCount, "outro", "outros")}</Tag>
              ) : null}
            </div>
            <span className={styles.compactSub}>
              {[
                exeBase ? `Executável ${exeBase}` : null,
                first.ludusaviTitle ? `Perfil Ludusavi (${first.ludusaviTitle})` : null,
                first.libraryLabel ? `Biblioteca ${first.libraryLabel}` : null,
              ]
                .filter(Boolean)
                .join(" · ") || "Pronto para configurar automaticamente."}
            </span>
          </div>
        </div>
        <div className={styles.actions}>
          <Button disabled={busy} onClick={() => onDismiss(first.id)}>
            Dispensar
          </Button>
          <Button disabled={busy} onClick={() => onConfigure(first)}>
            Configurar em 1 clique
          </Button>
        </div>
      </div>
    );
  }

  return (
    <section className={styles.section} aria-label="Jogos detectados nas pastas">
      <div className={styles.sectionHeader}>
        <div className={styles.sectionTitleGroup}>
          <div className={styles.titleRow}>
            <h2 className={styles.sectionTitle}>Jogos detectados nas pastas</h2>
            {games.length > 0 ? (
              <Tag tone="info">
                {games.length === 1 ? "1 novo" : `${games.length} novos`}
              </Tag>
            ) : null}
          </div>
          <p className={styles.sectionSubtitle}>
            Inclui as pastas pc-games e recomps da MemCardLibrary. A importação automática também acompanha Epic, GOG e Amazon pelo Heroic.
          </p>
        </div>
        {onToggleAutoImport ? (
          <div className={styles.autoToggleWrap}>
            <span>Importar automaticamente</span>
            <ToggleSwitch
              ariaLabel="Importar automaticamente jogos detectados"
              checked={autoImportEnabled}
              disabled={busy}
              onChange={onToggleAutoImport}
            />
          </div>
        ) : null}
      </div>

      {games.length === 0 ? (
        <div className={styles.emptyState}>
          Nenhum jogo novo aguardando configuração nas pastas monitoradas.
        </div>
      ) : (
        <div className={styles.list}>
          {games.map((game) => {
            const isNative = game.gameKind === "native_recomp";
            return (
              <article key={game.id} className={styles.card}>
                <div className={styles.cardLeft}>
                  <span className={styles.iconBadge} aria-hidden="true">
                    <ActionIcon name={isNative ? "gamepad" : "monitor"} size={16} />
                  </span>
                  <div className={styles.info}>
                    <div className={styles.nameRow}>
                      <span className={styles.gameName}>{game.folderName}</span>
                      <Tag tone="neutral">
                        {isNative ? "Nativo / Recompilado" : "Windows (Proton)"}
                      </Tag>
                      {game.ludusaviTitle ? (
                        <Tag tone="success">✓ Ludusavi: {game.ludusaviTitle}</Tag>
                      ) : null}
                    </div>
                    <span className={styles.pathText} title={game.candidateExe ?? game.folderPath}>
                      {game.candidateExe ?? game.folderPath}
                    </span>
                    <span className={styles.hintText}>
                      {isNative
                        ? "Binário nativo detectado · sem Proton"
                        : game.ignoredAuxCount > 0
                          ? `Melhor candidato · ${pluralize(game.ignoredAuxCount, "auxiliar ignorado", "auxiliares ignorados")}`
                          : `Biblioteca ${game.libraryLabel}`}
                    </span>
                  </div>
                </div>
                <div className={styles.actions}>
                  <Button disabled={busy} onClick={() => onDismiss(game.id)}>
                    Ignorar
                  </Button>
                  <Button disabled={busy} onClick={() => onConfigure(game)}>
                    Configurar em 1 clique
                  </Button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
