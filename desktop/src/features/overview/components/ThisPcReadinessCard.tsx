import { Link } from "react-router-dom";
import { Button } from "../../../components/ui/Button";
import { formatShortTimestamp } from "../../../components/ui/DataStateBanner";
import { Tag } from "../../../components/ui/Tag";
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
  const lastSync = pcAgent?.lastSyncAt ? formatShortTimestamp(pcAgent.lastSyncAt) : null;

  const isActive = Boolean(pcAgent?.installed && (wrappedTotal > 0 || pcAgent.watchServiceActive));
  const pillTone =
    pendingCount > 0 || conflictCount > 0 ? "warning" : isActive ? "success" : "neutral";
  const pillLabel =
    pendingCount > 0
      ? `${pendingCount} pendente${pendingCount === 1 ? "" : "s"}`
      : conflictCount > 0
        ? `${conflictCount} conflito${conflictCount === 1 ? "" : "s"}`
        : isActive
          ? "Ativo"
          : "Inativo";

  return (
    <section className={styles.pcCard} aria-label="Auto Sync · Local">
      <div className={styles.pcHeader}>
        <h2 className={styles.pcTitle}>Auto Sync · Local</h2>
        <Tag tone={pillTone} dot>
          {pillLabel}
        </Tag>
      </div>
      <div className={styles.pcLines}>
        <p>{pcCount} jogo(s) Windows (Proton) monitorados</p>
        <p>{switchCount} jogo(s) Nativos / Recompilados monitorados</p>
        <p>{lastSync ? `Última sinc. local: ${lastSync}` : "Sem sincronização local recente"}</p>
      </div>
      <div className={styles.pcActions}>
        <Button
          tone={usePrimaryStyle ? "accent" : "default"}
          disabled={syncing || (!pcAgent?.installed && !switchAgent?.installed)}
          onClick={onSyncNow}
        >
          <TimelineIcon name="sync" size={14} />
          {syncing ? "Sincronizando…" : "Sincronizar agora"}
        </Button>
        <Link to="/pc-sync" className={styles.pcManageLink}>
          Jogos locais →
        </Link>
      </div>
    </section>
  );
}
