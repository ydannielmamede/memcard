import { Link } from "react-router-dom";
import { useBackend } from "../app/providers/BackendContext";
import { useUiPrefs } from "../app/providers/UiPrefs";
import { formatShortTimestamp } from "../components/ui/DataStateBanner";
import { Tag, type TagTone } from "../components/ui/Tag";
import { shellIcons, shellIconsLight } from "./navigation";
import { profileLabel, topbarStates, type SessionState } from "./topbarStates";
import styles from "./Topbar.module.css";

function mapLiveStatus(state: string): { label: string; tone: TagTone } {
  switch (state) {
    case "connected":
      return { label: "✓ Conectado", tone: "success" };
    case "connecting":
      return { label: "◌ Conectando", tone: "panel" };
    case "offline":
      return { label: "○ Offline (cache)", tone: "warning" };
    case "expired":
      return { label: "△ Sessão expirada", tone: "warning" };
    default:
      return { label: "○ Desconectado", tone: "panel" };
  }
}

export function Topbar({ session, profileLabelOverride }: { session: SessionState; profileLabelOverride?: string }) {
  const { theme } = useUiPrefs();
  const backend = useBackend();
  const shieldIcon = theme === "light" ? shellIconsLight.statusShield : shellIcons.statusShield;

  if (backend.isTauri) {
    const serverUrl = backend.serverProfile?.baseUrl ?? "Servidor não configurado";
    const status = mapLiveStatus(backend.connectionState);
    const freshness = backend.overview?.fetchedAt
      ? backend.overview.fromCache
        ? `Cache de ${formatShortTimestamp(backend.overview.fetchedAt)}`
        : `Atualizado em ${formatShortTimestamp(backend.overview.fetchedAt)}`
      : backend.serverProfile
        ? "Aguardando sincronização"
        : "Configure em Conectar";
    const roleLabel =
      backend.whoAmI?.userRole === "admin"
        ? "Administrador"
        : backend.whoAmI?.userRole === "write"
          ? "Leitura e escrita"
          : backend.whoAmI
            ? "Somente leitura"
            : backend.serverProfile?.userRole ?? "Local";
    const liveProfile = backend.whoAmI
      ? `${backend.whoAmI.userName}  ·  ${roleLabel}`
      : backend.serverProfile?.userName
        ? `${backend.serverProfile.userName}  ·  ${roleLabel}`
        : "Sem sessão";

    return (
      <header className={styles.topbar}>
        <img src={shieldIcon} width={17} height={17} alt="" />
        <p className={styles.url}>{serverUrl}</p>
        <Link to="/connect" className={styles.statusLink}>
          <Tag tone={status.tone}>{status.label}</Tag>
        </Link>
        <span className={styles.spacer} />
        <p className={styles.freshness}>{freshness}</p>
        <Link to="/settings" className={styles.profile}>
          {profileLabelOverride ?? liveProfile}
        </Link>
      </header>
    );
  }

  const content = topbarStates[session];
  return (
    <header className={styles.topbar}>
      <img src={shieldIcon} width={17} height={17} alt="" />
      <p className={styles.url}>{content.serverUrl}</p>
      {content.statusInteractive === false ? (
        <div className={styles.statusLink}>
          <Tag tone={content.statusTone}>{content.statusLabel}</Tag>
        </div>
      ) : (
        <Link to="/connect" className={styles.statusLink}>
          <Tag tone={content.statusTone}>{content.statusLabel}</Tag>
        </Link>
      )}
      <span className={styles.spacer} />
      <p className={styles.freshness}>{content.freshness}</p>
      <button type="button" className={styles.profile}>
        {profileLabelOverride ?? profileLabel}
      </button>
    </header>
  );
}
