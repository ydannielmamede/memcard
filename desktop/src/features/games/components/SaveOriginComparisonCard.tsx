import { ActionIcon } from "../../../components/ui/ActionIcon";
import { Button } from "../../../components/ui/Button";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { ToggleSwitch } from "../../../components/ui/ToggleSwitch";
import { formatBytes, pluralize } from "../../../services/formatters";
import type { GameSyncComparisonDto } from "../../../services/types";
import { saveDate } from "../saveDate";
import styles from "./SaveOriginComparisonCard.module.css";

function confidenceDescription(confidence: string): string {
  switch (confidence) {
    case "exact_hash":
      return "Comparação pelo conteúdo dos arquivos.";
    case "state_and_mtime":
      return "Comparação pela data dos arquivos.";
    case "agent_only":
      return "Sem leitura direta dos arquivos neste PC.";
    default:
      return "Comparação pelos dados do servidor.";
  }
}

const statusByState = {
  synced: { title: "Saves em dia", icon: "check-circle", tone: "success" },
  local_ahead: { title: "O save mais recente está neste PC", icon: "upload", tone: "warning" },
  local_only: { title: "Save disponível só neste PC", icon: "upload", tone: "warning" },
  server_ahead: { title: "O save mais recente está no servidor", icon: "download", tone: "info" },
  server_only: { title: "Save disponível só no servidor", icon: "download", tone: "info" },
  diverged: { title: "Os saves são diferentes. Compare as versões", icon: "alert", tone: "error" },
  unverified: { title: "Não foi possível verificar o save neste PC", icon: "info", tone: "neutral" },
  untracked: { title: "Nenhum save encontrado", icon: "info", tone: "neutral" },
} as const;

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
  core?: string;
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
  core,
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

  const { state, local, server } = comparison;
  const status = statusByState[state] ?? statusByState.untracked;
  const lastSync = saveDate(local?.lastSyncedAt);
  const conflicts = server?.openConflicts ?? 0;
  const needsComparison = state === "diverged" || conflicts > 0;

  return (
    <section className={styles.card} aria-label="Comparação entre local e servidor">
      <details key={comparison.gameId} open={needsComparison}>
        <summary className={styles.summary}>
          <span className={styles[conflicts ? "error" : status.tone]}>
            <ActionIcon name={conflicts ? "alert" : status.icon} size={24} />
          </span>
          <span className={styles.copy}>
            <span className={styles.title}>
              {conflicts ? pluralize(conflicts, "conflito de saves", "conflitos de saves") : status.title}
            </span>
            {lastSync && <span className={styles.reason}>Última sincronização · {lastSync}</span>}
          </span>
          <span className={styles.disclosure}>
            Detalhes <ActionIcon name="chevron-down" size={16} />
          </span>
        </summary>
        <div className={styles.grid}>
          <div className={styles.side}>
            <h3>Este PC</h3>
            {local?.exists ? (
              <span>
                {[
                  saveDate(local.modifiedAt),
                  formatBytes(local.totalBytes),
                  pluralize(local.fileCount, "arquivo", "arquivos"),
                ].filter(Boolean).join(" · ")}
              </span>
            ) : (
              <span>{state === "unverified" ? "Sem verificação local" : "Save não encontrado"}</span>
            )}
            {local?.path && <code>{local.path}</code>}
          </div>
          <div className={styles.side}>
            <h3>Servidor</h3>
            {server ? (
              <>
                <span>
                  {[
                    saveDate(server.modifiedAt),
                    server.device,
                    server.size != null && formatBytes(server.size),
                  ].filter(Boolean).join(" · ")}
                </span>
                {server.filename && <code>{server.filename}</code>}
              </>
            ) : <span>Nenhum save enviado</span>}
          </div>
        </div>
        <p className={styles.reason}>
          {core && <strong>{core} · </strong>}
          {confidenceDescription(comparison.confidence)} {comparison.reason}
        </p>
      </details>

      {!hideRecommendedActionButton ? (
        <div className={styles.recommendation}>
          {state === "diverged" && !conflicts ? (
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
              Baixar para este PC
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
      {autoSync?.supported ? (
        <div className={styles.autoSyncRow}>
          <ActionIcon name="sync" size={24} />
          <div className={styles.copy}>
            <div className={styles.autoSyncHeadline}>
              <span className={styles.autoSyncTitle}>Sincronização automática</span>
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
                  ? "A mudança será aplicada quando a Steam fechar."
                  : autoSync.description ??
                    "Ao abrir e fechar o jogo pela Steam ou pelo atalho."}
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
              ariaLabel="Sincronização automática"
              checked={autoSync.enabled}
              disabled={autoSync.busy || autoSync.disabled}
              onChange={autoSync.onToggle}
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}
