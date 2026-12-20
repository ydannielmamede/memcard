import { Link } from "react-router-dom";
import { useUiPrefs } from "../app/providers/UiPrefs";
import { Tag } from "../components/ui/Tag";
import { shellIcons, shellIconsLight } from "./navigation";
import { profileLabel, topbarStates, type SessionState } from "./topbarStates";
import styles from "./Topbar.module.css";

export function Topbar({ session, profileLabelOverride }: { session: SessionState; profileLabelOverride?: string }) {
  const { theme } = useUiPrefs();
  const content = topbarStates[session];
  const shieldIcon = theme === "light" ? shellIconsLight.statusShield : shellIcons.statusShield;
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
