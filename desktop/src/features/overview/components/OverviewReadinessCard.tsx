import { Link } from "react-router-dom";
import { Button, LinkButton } from "../../../components/ui/Button";
import { formatTimeOnly, pluralize } from "../../../services/formatters";
import { TimelineIcon } from "../../games/components/TimelineIcons";
import styles from "../OverviewPage.module.css";

export type OverviewReadinessMode =
  | "ready"
  | "unverified"
  | "attention"
  | "syncing"
  | "offline"
  | "disconnected"
  | "keyring_locked"
  | "revoked"
  | "expired"
  | "first_use";

export type OverviewReadinessCardProps = {
  mode: OverviewReadinessMode;
  monitoredCount: number;
  conflictCount: number;
  localDivergedCount?: number;
  pendingCount: number;
  unverifiedCount: number;
  verifiedAtIso: string | null;
  agentError: string | null;
  syncingLabel?: string | null;
  syncProgressLabel?: string | null;
  syncProgressRatio?: number | null;
  canSyncLocal: boolean;
  onSyncNow: () => void;
  onSyncPending: () => void;
  onRetryConnection: () => void;
};

function StatusCircleIcon({ kind }: { kind: "ok" | "warn" | "error" | "sync" | "offline" | "info" }) {
  if (kind === "ok") {
    return (
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="12" cy="12" r="9.5" stroke="currentColor" strokeWidth="1.8" />
        <path
          d="m8.2 12.3 2.5 2.5 5.1-5.4"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (kind === "warn") {
    return (
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="12" cy="12" r="9.5" stroke="currentColor" strokeWidth="1.8" />
        <path d="M12 7.5v5.5M12 16.2v.1" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      </svg>
    );
  }
  if (kind === "error") {
    return (
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M12 3.2 21.5 20H2.5L12 3.2Z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinejoin="round"
        />
        <path d="M12 9.2v4.8M12 16.8v.1" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      </svg>
    );
  }
  if (kind === "offline") {
    return (
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="m2 2 20 20M8.5 16.4a5 5 0 0 1 7 0M5 12.86a10 10 0 0 1 5.17-2.69M19 12.86a10 10 0 0 0-2.01-1.52M2 8.82a15 15 0 0 1 4.18-2.65M10.66 5c4.01-.36 8.14.9 11.34 3.76M12 20h.01"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (kind === "sync") {
    return (
      <span className={styles.spinning} aria-hidden="true">
        <TimelineIcon name="sync" size={20} />
      </span>
    );
  }
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9.5" stroke="currentColor" strokeWidth="1.8" />
      <path d="M12 11v5M12 8v.1" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

export function OverviewReadinessCard({
  mode,
  monitoredCount,
  conflictCount,
  localDivergedCount = 0,
  pendingCount,
  unverifiedCount,
  verifiedAtIso,
  agentError,
  syncingLabel,
  syncProgressLabel,
  syncProgressRatio = null,
  canSyncLocal,
  onSyncNow,
  onSyncPending,
  onRetryConnection,
}: OverviewReadinessCardProps) {
  const verifiedTime = verifiedAtIso ? formatTimeOnly(verifiedAtIso) : "";
  const verifiedPart = verifiedTime ? `Verificado às ${verifiedTime}` : "Aguardando verificação";
  const monitoredPart = pluralize(
    monitoredCount,
    "jogo monitorado neste PC",
    "jogos monitorados neste PC",
  );

  let cardTone = styles.readinessNeutral;
  let iconKind: "ok" | "warn" | "error" | "sync" | "offline" | "info" = "info";
  let iconTone = styles.readinessIconNeutral;
  let title = "";
  let meta = "";
  let actionNode: React.ReactNode = null;
  let sideLink: React.ReactNode = (
    <Link to="/pc-sync" className={styles.readinessSideLink}>
      Este PC →
    </Link>
  );

  if (mode === "disconnected") {
    cardTone = styles.readinessNeutral;
    iconKind = "info";
    iconTone = styles.readinessIconNeutral;
    title = "Nenhum servidor conectado";
    meta = "Informe o endereço do painel para começar a sincronizar seus saves.";
    actionNode = (
      <LinkButton to="/connect" tone="accent">
        Conectar ao MemCard
      </LinkButton>
    );
  } else if (mode === "keyring_locked") {
    cardTone = styles.readinessWarn;
    iconKind = "warn";
    iconTone = styles.readinessIconWarn;
    title = "Cofre do sistema bloqueado";
    meta = "Desbloqueie o chaveiro (Secret Service) para retomar a conexão com o servidor.";
    actionNode = (
      <Button tone="accent" onClick={onRetryConnection}>
        Tentar agora
      </Button>
    );
  } else if (mode === "revoked") {
    cardTone = styles.readinessError;
    iconKind = "error";
    iconTone = styles.readinessIconError;
    title = "Acesso revogado";
    meta = "Este dispositivo foi revogado no painel web. Remova a credencial local e pareie novamente.";
    actionNode = (
      <LinkButton to="/connect" tone="accent">
        Gerenciar conexão
      </LinkButton>
    );
  } else if (mode === "expired") {
    cardTone = styles.readinessWarn;
    iconKind = "warn";
    iconTone = styles.readinessIconWarn;
    title = "Sessão expirada";
    meta = "Atualize sua conexão para retomar a verificação dos saves.";
    actionNode = (
      <LinkButton to="/connect" tone="accent">
        Renovar conexão
      </LinkButton>
    );
  } else if (mode === "offline") {
    cardTone = styles.readinessWarn;
    iconKind = "offline";
    iconTone = styles.readinessIconWarn;
    title = "Sem conexão com o servidor";
    meta = verifiedTime
      ? `Última verificação às ${verifiedTime} · Exibindo dados em cache — reconectando em segundo plano`
      : "Exibindo dados em cache — reconectando em segundo plano";
    actionNode = (
      <Button tone="accent" onClick={onRetryConnection}>
        <TimelineIcon name="sync" size={14} />
        Tentar agora
      </Button>
    );
  } else if (mode === "syncing") {
    cardTone = styles.readinessSyncing;
    iconKind = "sync";
    iconTone = styles.readinessIconInfo;
    title = syncingLabel || "Sincronizando saves neste PC…";
    meta = syncProgressLabel || `Verificando ${monitoredPart}`;
    actionNode = (
      <Button disabled>
        <span className={styles.spinning} aria-hidden="true">
          <TimelineIcon name="sync" size={14} />
        </span>
        Sincronizando…
      </Button>
    );
  } else if (mode === "first_use") {
    cardTone = styles.readinessNeutral;
    iconKind = "info";
    iconTone = styles.readinessIconNeutral;
    title = "Nenhum jogo monitorado neste PC ainda";
    meta = verifiedTime
      ? `Verificado às ${verifiedTime} · Conecte seus jogos ou importe saves do servidor`
      : "Conecte seus jogos ou importe saves do servidor";
    actionNode = (
      <LinkButton to="/pc-sync" tone="accent">
        Configurar Este PC
      </LinkButton>
    );
    sideLink = (
      <Link to="/games" className={styles.readinessSideLink}>
        Explorar catálogo →
      </Link>
    );
  } else if (mode === "attention") {
    const hasHardDivergence = conflictCount > 0 || localDivergedCount > 0;
    cardTone = hasHardDivergence ? styles.readinessError : styles.readinessWarn;
    iconKind = hasHardDivergence ? "error" : "warn";
    iconTone = hasHardDivergence ? styles.readinessIconError : styles.readinessIconWarn;
    const summaryParts: string[] = [];
    if (conflictCount > 0) {
      summaryParts.push(pluralize(conflictCount, "conflito", "conflitos"));
    }
    if (localDivergedCount > 0) {
      summaryParts.push(pluralize(localDivergedCount, "divergência local", "divergências locais"));
    }
    if (pendingCount > 0) {
      summaryParts.push(pluralize(pendingCount, "pendente", "pendentes"));
    }
    if (summaryParts.length === 1 && unverifiedCount > 0) {
      summaryParts.push(pluralize(unverifiedCount, "sem verificação", "sem verificação"));
    }
    if (summaryParts.length === 0 && unverifiedCount > 0) {
      summaryParts.push(pluralize(unverifiedCount, "jogo sem verificação", "jogos sem verificação"));
    }
    const headline =
      summaryParts.length === 2
        ? `${summaryParts[0]} e ${summaryParts[1]} neste PC`
        : `${summaryParts.join(" · ")} neste PC`;
    title = headline;
    meta =
      conflictCount > 0 || localDivergedCount > 0 || pendingCount > 0
        ? `${verifiedPart} · Nenhum save local é sobrescrito automaticamente`
        : `${verifiedPart} · ${monitoredPart}`;
    actionNode =
      pendingCount > 0 ? (
        <Button tone="accent" onClick={onSyncPending}>
          <TimelineIcon name="sync" size={14} />
          {`Sincronizar pendentes (${pendingCount})`}
        </Button>
      ) : conflictCount > 0 ? (
        <LinkButton to="/conflicts" tone="accent">
          Resolver conflitos
        </LinkButton>
      ) : (
        <Button tone="accent" disabled={!canSyncLocal} onClick={onSyncNow}>
          <TimelineIcon name="sync" size={14} />
          Sincronizar agora
        </Button>
      );
  } else if (mode === "unverified") {
    cardTone = styles.readinessWarn;
    iconKind = "warn";
    iconTone = styles.readinessIconWarn;
    title = unverifiedCount === 0 ? "Verificação incompleta" : `${pluralize(unverifiedCount, "jogo sem verificação", "jogos sem verificação")} neste PC`;
    meta = `${verifiedPart} · ${monitoredPart}`;
    actionNode = (
      <Button tone="accent" disabled={!canSyncLocal} onClick={onSyncNow}>
        <TimelineIcon name="sync" size={14} />
        Sincronizar agora
      </Button>
    );
  } else {
    cardTone = styles.readinessReady;
    iconKind = "ok";
    iconTone = styles.readinessIconOk;
    title = "Tudo em dia neste PC";
    meta = `${verifiedPart} · ${monitoredPart}`;
    actionNode = (
      <Button tone="accent" disabled={!canSyncLocal} onClick={onSyncNow}>
        <TimelineIcon name="sync" size={14} />
        Sincronizar agora
      </Button>
    );
  }

  return (
    <section
      className={[styles.readinessCard, cardTone].join(" ")}
      role="region"
      aria-label="Status dos saves neste PC"
    >
      <div className={styles.readinessTop}>
        <div className={styles.readinessLead}>
          <span className={[styles.readinessIcon, iconTone].join(" ")} aria-hidden="true">
            <StatusCircleIcon kind={iconKind} />
          </span>
          <div className={styles.readinessCopy}>
            <h2 className={styles.readinessTitle}>{title}</h2>
            <p className={[styles.readinessMeta, mode === "offline" ? styles.readinessMetaWarn : ""].filter(Boolean).join(" ")}>
              {meta}
            </p>
          </div>
        </div>
        <div className={styles.readinessActions}>
          {actionNode}
          {sideLink}
        </div>
      </div>

      {mode === "syncing" ? (
        <div className={styles.readinessProgressTrack} aria-hidden="true">
          <div
            className={styles.readinessProgressFill}
            style={{
              width:
                typeof syncProgressRatio === "number"
                  ? `${Math.max(8, Math.min(100, Math.round(syncProgressRatio * 100)))}%`
                  : "38%",
            }}
          />
        </div>
      ) : null}

      {agentError ? (
        <div className={styles.agentErrorStrip} role="alert">
          <span className={styles.agentErrorIcon} aria-hidden="true">
            <TimelineIcon name="alert" size={15} />
          </span>
          <span className={styles.agentErrorText}>
            Erro no agente local: {agentError}
          </span>
          <LinkButton to="/pc-sync" tone="danger">
            Abrir Este PC
          </LinkButton>
        </div>
      ) : null}
    </section>
  );
}
