import { Button } from "../../../components/ui/Button";
import { formatShortTimestamp } from "../../../components/ui/DataStateBanner";
import type { GameSyncComparisonDto } from "../../../services/types";
import { SyncOriginBadge } from "./SyncOriginBadge";
import styles from "./SaveOriginComparisonCard.module.css";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

function confidenceLabel(confidence: string): string {
  switch (confidence) {
    case "exact_hash":
      return "Hash SHA-256";
    case "state_and_mtime":
      return "Última sinc. + data";
    default:
      return "Somente servidor";
  }
}

export type SaveOriginComparisonCardProps = {
  comparison: GameSyncComparisonDto | null;
  loading?: boolean;
  busy?: boolean;
  canPush?: boolean;
  canPull?: boolean;
  onPush?: () => void;
  onPull?: () => void;
  onResolveConflict?: () => void;
};

export function SaveOriginComparisonCard({
  comparison,
  loading = false,
  busy = false,
  canPush = false,
  canPull = false,
  onPush,
  onPull,
  onResolveConflict,
}: SaveOriginComparisonCardProps) {
  if (loading && !comparison) {
    return (
      <section className={styles.card} aria-label="Comparação entre este PC e o servidor">
        <div className={styles.header}>
          <span className={styles.title}>Estado do save · Este PC × Servidor</span>
          <span className={styles.confidence}>Verificando arquivos locais…</span>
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

  return (
    <section
      className={[styles.card, stateClass].filter(Boolean).join(" ")}
      aria-label="Comparação entre este PC e o servidor"
    >
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <h2 className={styles.title}>Estado do save · Este PC × Servidor</h2>
          <SyncOriginBadge state={comparison.state} long />
          <span className={styles.confidence}>{confidenceLabel(comparison.confidence)}</span>
        </div>

        <div>
          {comparison.state === "synced" ? (
            <span className={styles.calmStatus}>Nenhuma ação necessária</span>
          ) : comparison.recommendedAction === "push" && onPush ? (
            <Button tone="accent" disabled={busy || !canPush} onClick={onPush}>
              ↑ Enviar para o servidor
            </Button>
          ) : comparison.recommendedAction === "pull" && onPull ? (
            <Button
              tone={comparison.state === "server_ahead" ? "accent" : "default"}
              disabled={busy || !canPull}
              onClick={onPull}
            >
              ↓ Puxar para este PC
            </Button>
          ) : comparison.recommendedAction === "resolve_conflict" && onResolveConflict ? (
            <Button tone="danger" disabled={busy} onClick={onResolveConflict}>
              Comparar e resolver
            </Button>
          ) : null}
        </div>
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
                    : "Agente PC"
                : "Não encontrado"}
            </span>
          </div>
          {local ? (
            <>
              <span className={styles.mono} title={local.path ?? undefined}>
                {local.path ??
                  (local.sha256 ? `SHA-256 ${local.sha256.slice(0, 12)}` : "Pasta configurada pelo agente")}
              </span>
              <span className={styles.stats}>
                {local.exists
                  ? `${formatShortTimestamp(local.modifiedAt) || "data indisponível"} · ${formatBytes(local.totalBytes)} · ${local.fileCount} arquivo(s)`
                  : "Save local ainda não baixado neste PC"}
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
                {server.sha256 ? `SHA-256 ${server.sha256.slice(0, 12)}` : "SHA-256 —"}
                {server.filename ? ` · ${server.filename}` : ""}
              </span>
              <span className={styles.stats}>
                {formatShortTimestamp(server.modifiedAt) || "data indisponível"} ·{" "}
                {server.device ?? "dispositivo desconhecido"} · {formatBytes(server.size)}
              </span>
              <span className={styles.reason}>
                {server.openConflicts > 0
                  ? `${server.openConflicts} conflito(s) em aberto no servidor.`
                  : "Versão atual guardada no servidor."}
              </span>
            </>
          ) : (
            <>
              <span className={styles.mono}>Sem arquivos enviados</span>
              <span className={styles.stats}>Envie o save deste PC para criar a primeira versão</span>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
