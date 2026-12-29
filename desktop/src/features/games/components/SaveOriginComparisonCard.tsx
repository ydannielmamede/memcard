import { Button } from "../../../components/ui/Button";
import { StatusBadge, type StatusTone } from "../../../components/ui/StatusBadge";
import { ToggleSwitch } from "../../../components/ui/ToggleSwitch";
import { formatDateTime, pluralize } from "../../../services/formatters";
import type { GameSyncComparisonDto } from "../../../services/types";
import styles from "./SaveOriginComparisonCard.module.css";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

function confidenceDescription(confidence: string, lastSyncedAt?: string | null): string {
  const syncSuffix = lastSyncedAt ? ` · última sincronização em ${formatDateTime(lastSyncedAt)}` : "";
  switch (confidence) {
    case "exact_hash":
      return `Comparado pela integridade do arquivo${syncSuffix}`;
    case "state_and_mtime":
      return `Comparado pela data do arquivo${syncSuffix}`;
    case "agent_only":
      return `Sem leitura direta dos arquivos neste PC${syncSuffix}`;
    default:
      return `Comparado com os dados disponíveis no servidor${syncSuffix}`;
  }
}

function headlineAndBadge(comparison: GameSyncComparisonDto): {
  headline: string;
  tone: StatusTone;
  badgeLabel: string;
} {
  switch (comparison.state) {
    case "synced":
      return {
        headline: "Seus saves estão em dia — nenhuma ação necessária.",
        tone: "success",
        badgeLabel: "Sincronizado",
      };
    case "local_ahead":
      return {
        headline: "Há um save mais novo neste PC — envie para o servidor.",
        tone: "warning",
        badgeLabel: "Novo no local",
      };
    case "local_only":
      return {
        headline: "Save encontrado apenas neste PC — envie para proteger na nuvem.",
        tone: "warning",
        badgeLabel: "Só no local",
      };
    case "server_ahead":
      return {
        headline: "Há uma versão mais recente no servidor — baixe para este PC.",
        tone: "info",
        badgeLabel: "Novo no servidor",
      };
    case "server_only":
      return {
        headline: "Save disponível apenas no servidor — baixe para jogar neste PC.",
        tone: "info",
        badgeLabel: "Só no servidor",
      };
    case "diverged":
      if ((comparison.server?.openConflicts ?? 0) > 0) {
        return {
          headline: "Este PC e o servidor mudaram — compare as versões antes de decidir.",
          tone: "danger",
          badgeLabel: "Conflito",
        };
      }
      return {
        headline: "O arquivo neste PC difere do servidor — escolha qual versão manter.",
        tone: "danger",
        badgeLabel: "Divergência local",
      };
    case "unverified":
      return {
        headline: "Não foi possível verificar os arquivos locais deste jogo.",
        tone: "neutral",
        badgeLabel: "Sem verificação local",
      };
    default:
      return {
        headline: "Nenhum save registrado para este jogo ainda.",
        tone: "neutral",
        badgeLabel: "Sem save",
      };
  }
}

export type SaveOriginAutoSyncProps = {
  supported: boolean;
  enabled: boolean;
  busy?: boolean;
  disabled?: boolean;
  pendingSteamClose?: boolean;
  pendingDisable?: boolean;
  error?: string | null;
  description?: string;
  onToggle: (next: boolean) => void;
  onCloseSteamAndApply?: () => void;
};

export type SaveOriginComparisonCardProps = {
  comparison: GameSyncComparisonDto | null;
  loading?: boolean;
  busy?: boolean;
  canPush?: boolean;
  canPull?: boolean;
  hideRecommendedActionButton?: boolean;
  autoSync?: SaveOriginAutoSyncProps;
  onPush?: () => void;
  onPull?: () => void;
  onResolveConflict?: () => void;
  onUploadManual?: () => void;
  onDownloadLatest?: () => void;
};

export function SaveOriginComparisonCard({
  comparison,
  loading = false,
  busy = false,
  canPush = false,
  canPull = false,
  hideRecommendedActionButton = false,
  autoSync,
  onPush,
  onPull,
  onResolveConflict,
  onUploadManual,
  onDownloadLatest,
}: SaveOriginComparisonCardProps) {
  if (loading && !comparison) {
    return (
      <section className={styles.card} aria-label="Comparação entre local e servidor">
        <div className={styles.header}>
          <span className={styles.title}>Verificando arquivos locais…</span>
        </div>
      </section>
    );
  }
  if (!comparison) return null;

  const stateClass =
    comparison.state === "synced"
      ? styles.cardSynced
      : comparison.state === "local_ahead" || comparison.state === "local_only"
        ? styles.cardLocalAhead
        : comparison.state === "server_ahead"
          ? styles.cardServerAhead
          : comparison.state === "diverged"
            ? styles.cardDiverged
            : "";

  const local = comparison.local;
  const server = comparison.server;
  const { headline, tone, badgeLabel } = headlineAndBadge(comparison);
  const localTime = formatDateTime(local?.modifiedAt);
  const lastSyncTime = formatDateTime(local?.lastSyncedAt);

  return (
    <section
      className={[styles.card, stateClass].filter(Boolean).join(" ")}
      aria-label="Comparação entre local e servidor"
    >
      <div className={styles.header}>
        <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0 }}>
          <div className={styles.titleGroup}>
            <h2 className={styles.title}>{headline}</h2>
            <StatusBadge tone={tone} label={badgeLabel} />
          </div>
          <span className={styles.reason}>
            {confidenceDescription(comparison.confidence, local?.lastSyncedAt)}
          </span>
        </div>

        {!hideRecommendedActionButton ? (
          <div>
            {comparison.state === "diverged" && (comparison.server?.openConflicts ?? 0) === 0 ? (
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {canPush && onPush ? (
                  <Button disabled={busy} onClick={onPush}>
                    Enviar deste PC
                  </Button>
                ) : onUploadManual ? (
                  <Button disabled={busy} onClick={onUploadManual}>
                    Enviar deste PC…
                  </Button>
                ) : null}
                {canPull && onPull ? (
                  <Button disabled={busy} onClick={onPull}>
                    Baixar do servidor
                  </Button>
                ) : onDownloadLatest ? (
                  <Button disabled={busy} onClick={onDownloadLatest}>
                    Baixar do servidor
                  </Button>
                ) : null}
              </div>
            ) : comparison.recommendedAction === "push" && onPush ? (
              <Button tone="accent" disabled={busy || !canPush} onClick={onPush}>
                Enviar para o servidor
              </Button>
            ) : comparison.recommendedAction === "pull" && onPull ? (
              <Button
                tone={comparison.state === "server_ahead" ? "accent" : "default"}
                disabled={busy || !canPull}
                onClick={onPull}
              >
                Baixar para o local
              </Button>
            ) : comparison.recommendedAction === "resolve_conflict" &&
              (comparison.server?.openConflicts ?? 0) > 0 &&
              onResolveConflict ? (
              <Button tone="danger" disabled={busy} onClick={onResolveConflict}>
                Comparar e resolver
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className={styles.grid}>
        <div className={styles.side}>
          <div className={styles.sideHeader}>
            <span className={styles.sideTitle}>Este PC</span>
            <span
              className={[
                styles.sideTag,
                comparison.state === "local_ahead" || comparison.state === "local_only"
                  ? styles.sideTagWarn
                  : local?.exists
                    ? styles.sideTagOk
                    : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              {local?.exists
                ? local.source === "retroarch"
                  ? "RetroArch"
                  : local.source === "switch_agent"
                    ? "Nativo / Recomp"
                    : "Agente local"
                : comparison.state === "unverified"
                  ? "Pasta gerenciada pelo agente"
                  : "Não encontrado"}
            </span>
          </div>
          {local ? (
            <>
              <span className={styles.mono} title={local.path ?? undefined}>
                {local.path ?? "Pasta gerenciada dinamicamente pelo agente"}
              </span>
              <span className={styles.stats}>
                {local.exists && localTime
                  ? `${localTime} · ${formatBytes(local.totalBytes)} · ${pluralize(local.fileCount, "arquivo", "arquivos")}`
                  : local.exists
                    ? `${formatBytes(local.totalBytes)} · ${pluralize(local.fileCount, "arquivo", "arquivos")}`
                    : lastSyncTime
                      ? `Última sincronização em ${lastSyncTime}`
                      : "Save ainda não baixado neste PC"}
              </span>
              <span className={styles.reason}>{comparison.reason}</span>
            </>
          ) : (
            <>
              <span className={styles.mono}>Nenhuma pasta local vinculada</span>
              <span className={styles.stats}>Este jogo ainda não está rastreado neste PC</span>
              <span className={styles.reason}>{comparison.reason}</span>
            </>
          )}
        </div>

        <div className={styles.side}>
          <div className={styles.sideHeader}>
            <span className={styles.sideTitle}>Servidor</span>
            <span
              className={[
                styles.sideTag,
                comparison.state === "server_ahead"
                  ? styles.sideTagInfo
                  : server
                    ? styles.sideTagOk
                    : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              {server ? "Última versão" : "Sem versão"}
            </span>
          </div>
          {server ? (
            <>
              <span className={styles.mono} title={server.filename ?? undefined}>
                {server.filename ?? "Versão salva no servidor"}
              </span>
              <span className={styles.stats}>
                {formatDateTime(server.modifiedAt) || "data indisponível"} ·{" "}
                {server.device ?? "dispositivo desconhecido"} · {formatBytes(server.size)}
              </span>
              <span className={styles.reason}>
                {server.openConflicts > 0
                  ? `${pluralize(server.openConflicts, "conflito aberto", "conflitos abertos")} no servidor.`
                  : server.sha256
                    ? "Integridade do arquivo verificada automaticamente."
                    : "Versão atual guardada no servidor."}
              </span>
            </>
          ) : (
            <>
              <span className={styles.mono}>Sem arquivos enviados</span>
              <span className={styles.stats}>
                Envie o save deste PC para criar a primeira versão
              </span>
            </>
          )}
        </div>
      </div>
      {autoSync?.supported ? (
        <>
          <div className={styles.autoSyncDivider} aria-hidden="true" />
          <div className={styles.autoSyncRow}>
            <div className={styles.autoSyncCopy}>
              <div className={styles.autoSyncHeadline}>
                <span className={styles.autoSyncTitle}>Auto sync</span>
                {autoSync.pendingSteamClose ? (
                  <StatusBadge tone="warning" label="Pendente fechar Steam" />
                ) : autoSync.pendingDisable ? (
                  <StatusBadge tone="neutral" label="Desativando" />
                ) : autoSync.error ? (
                  <StatusBadge tone="danger" label="Erro" title={autoSync.error} />
                ) : null}
              </div>
              <span className={styles.reason}>
                {autoSync.error
                  ? autoSync.error
                  : autoSync.pendingSteamClose
                    ? "A automação será gravada assim que a Steam encerrar."
                    : autoSync.description ??
                      "Sincroniza automaticamente ao abrir e fechar o jogo pela Steam ou atalho .desktop."}
              </span>
            </div>
            <div className={styles.autoSyncActions}>
              {autoSync.pendingSteamClose && autoSync.onCloseSteamAndApply ? (
                <Button
                  tone="warning"
                  disabled={autoSync.busy || autoSync.disabled}
                  onClick={autoSync.onCloseSteamAndApply}
                >
                  Fechar Steam e aplicar
                </Button>
              ) : null}
              <ToggleSwitch
                variant="pill"
                label={autoSync.enabled ? "Ligado" : "Desligado"}
                ariaLabel={
                  autoSync.enabled
                    ? "Desativar auto sync deste jogo"
                    : "Ativar auto sync deste jogo ao abrir e fechar"
                }
                checked={autoSync.enabled}
                disabled={autoSync.busy || autoSync.disabled}
                onChange={autoSync.onToggle}
              />
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
