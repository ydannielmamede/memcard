import { memo } from "react";
import { Link } from "react-router-dom";
import { useBackend } from "../app/providers/BackendContext";
import { formatShortTimestamp } from "../components/ui/DataStateBanner";
import { Tag, type TagTone } from "../components/ui/Tag";
import { profileLabel, topbarStates, type SessionState } from "./topbarStates";
import styles from "./Topbar.module.css";

function mapLiveStatus(state: string): { label: string; tone: TagTone; dot: boolean } {
  switch (state) {
    case "connected":
      return { label: "Conectado", tone: "success", dot: true };
    case "connecting":
      return { label: "Conectando", tone: "panel", dot: true };
    case "offline":
      return { label: "Offline (cache)", tone: "warning", dot: true };
    case "expired":
      return { label: "Sessão expirada", tone: "warning", dot: true };
    case "revoked":
      return { label: "Acesso revogado", tone: "error", dot: true };
    default:
      return { label: "Desconectado", tone: "panel", dot: true };
  }
}

export const Topbar = memo(function Topbar({
  session,
  profileLabelOverride,
}: {
  session: SessionState;
  profileLabelOverride?: string;
}) {
  const backend = useBackend();

  if (backend.isTauri) {
    const serverUrl = backend.serverProfile?.baseUrl ?? "Servidor não configurado";
    const status = mapLiveStatus(backend.connectionState);
    const freshness = backend.overview?.fetchedAt
      ? backend.overview.fromCache
        ? `Cache de ${formatShortTimestamp(backend.overview.fetchedAt)}`
        : `Dados atualizados em ${formatShortTimestamp(backend.overview.fetchedAt)}`
      : backend.serverProfile
        ? "Aguardando sincronização"
        : "Dados ainda não atualizados";
    const showProfilePill =
      Boolean(profileLabelOverride) || (backend.whoAmI && backend.isReadOnlySession);
    const liveProfile =
      profileLabelOverride ??
      (backend.whoAmI ? `${backend.whoAmI.userName} · Somente leitura` : undefined);

    return (
      <header className={styles.topbar}>
        <p className={styles.url}>{serverUrl}</p>
        <span className={styles.spacer} />
        <p className={styles.freshness}>{freshness}</p>
        {showProfilePill && liveProfile ? (
          <Link to="/settings" className={styles.profile}>
            {liveProfile}
          </Link>
        ) : null}
        <Link to="/connect" className={styles.statusLink}>
          <Tag tone={status.tone} dot={status.dot}>
            {status.label}
          </Tag>
        </Link>
      </header>
    );
  }

  const content = topbarStates[session];
  const displayLabel = content.statusLabel.replace(/^[✓○◌△●]\s*/, "");
  return (
    <header className={styles.topbar}>
      <p className={styles.url}>{content.serverUrl}</p>
      <span className={styles.spacer} />
      <p className={styles.freshness}>{content.freshness}</p>
      {profileLabelOverride ? (
        <Link to="/settings" className={styles.profile}>
          {profileLabelOverride}
        </Link>
      ) : null}
      {content.statusInteractive === false ? (
        <div className={styles.statusLink} aria-label={profileLabel}>
          <Tag tone={content.statusTone} dot>
            {displayLabel}
          </Tag>
        </div>
      ) : (
        <Link to="/connect" className={styles.statusLink}>
          <Tag tone={content.statusTone} dot>
            {displayLabel}
          </Tag>
        </Link>
      )}
    </header>
  );
});
