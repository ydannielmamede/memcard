import { LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { SESSION_ROLE_COPY, type SettingsVariant } from "../mocks/settingsData";
import styles from "../SettingsPage.module.css";

export function SessionRolePanel({ variant }: { variant: SettingsVariant }) {
  const copy = SESSION_ROLE_COPY[variant];

  return (
    <Panel className={styles.sessionPanel}>
      <div className={styles.row}>
        <div className={styles.rowInfo}>
          <h2 className={styles.sectionTitle}>{copy.title}</h2>
          <p className={styles.sectionSubtitle}>{copy.description}</p>
        </div>
        <div className={styles.actionGroup}>
          <LinkButton to={copy.targetRoute} className={styles.compactAction}>
            {copy.actionLabel}
          </LinkButton>
          <Tag tone="neutral">{copy.scopeLabel}</Tag>
        </div>
      </div>
    </Panel>
  );
}
