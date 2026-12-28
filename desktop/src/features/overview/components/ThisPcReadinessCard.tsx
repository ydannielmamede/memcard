import { Link } from "react-router-dom";
import { Button } from "../../../components/ui/Button";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { formatDateTime, latestIsoTimestamp, pluralize } from "../../../services/formatters";
import type { PcAgentStatusDto, SwitchAgentStatusDto } from "../../../services/types";
import { TimelineIcon } from "../../games/components/TimelineIcons";
import styles from "../OverviewPage.module.css";

export type ThisPcReadinessCardProps = {
  pcAgent: PcAgentStatusDto | null;
  switchAgent: SwitchAgentStatusDto | null;
  pendingCount: number;
  conflictCount: number;
  usePrimaryStyle: boolean;
  syncing: boolean;
  onSyncNow: () => void;
};

export function ThisPcReadinessCard({
  pcAgent,
  switchAgent,
  pendingCount,
  conflictCount,
  usePrimaryStyle,
  syncing,
  onSyncNow,
}: ThisPcReadinessCardProps) {
  const pcCount = pcAgent?.games.length ?? 0;
  const switchCount = switchAgent?.games.length ?? 0;
  const wrappedTotal = (pcAgent?.wrappedCount ?? 0) + (switchAgent?.wrappedCount ?? 0);
  const latestSyncIso = latestIsoTimestamp(
    pcAgent?.lastSyncAt,
    ...(switchAgent?.games.map((g) => g.lastSyncAt) ?? []),
  );
  const lastSync = latestSyncIso ? formatDateTime(latestSyncIso) : null;

  const isActive = Boolean(pcAgent?.installed && (wrappedTotal > 0 || pcAgent.watchServiceActive));
  const pillTone =
    pendingCount > 0 || conflictCount > 0 ? "warning" : isActive ? "success" : "neutral";
  const pillLabel =
    pendingCount > 0
      ? pluralize(pendingCount, "pendente", "pendentes")
      : conflictCount > 0
        ? pluralize(conflictCount, "conflito", "conflitos")
        : isActive
          ? "Ativo"
          : "Inativo";

  const canSyncPc = Boolean(pcAgent?.installed && pcAgent.configExists !== false);
  const canSyncSwitch = Boolean(
    switchAgent?.installed && switchAgent.configExists && switchAgent.rcloneRemoteConfigured,
  );

  return (
    <section className={styles.pcCard} aria-label="Auto Sync · Local">
      <div className={styles.pcHeader}>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <h2 className={styles.pcTitle}>Sincronização local</h2>
          <StatusBadge tone={pillTone} label={pillLabel} />
        </div>
      </div>
      <div className={styles.pcLines}>
        <p>{pluralize(pcCount, "jogo Windows monitorado", "jogos Windows monitorados")}</p>
        <p>{pluralize(switchCount, "jogo nativo/recompilado monitorado", "jogos nativos/recompilados monitorados")}</p>
        <p>{lastSync ? `Última sincronização em ${lastSync}` : "Sem sincronização local recente"}</p>
      </div>
      <div className={styles.pcActions}>
        <Button
          tone={usePrimaryStyle ? "accent" : "default"}
          disabled={syncing || (!canSyncPc && !canSyncSwitch)}
          onClick={onSyncNow}
        >
          <TimelineIcon name="sync" size={14} />
          {syncing ? "Sincronizando…" : "Sincronizar agora"}
        </Button>
        <Link to="/pc-sync" className={styles.pcManageLink}>
          Jogos no PC →
        </Link>
      </div>
    </section>
  );
}
