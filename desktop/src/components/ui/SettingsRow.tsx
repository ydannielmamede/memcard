import type { ReactNode } from "react";
import { ActionIcon, type ActionIconName } from "./ActionIcon";
import styles from "./SettingsRow.module.css";

type SettingsRowProps = {
  icon: ActionIconName;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
};

export function SettingsRow({ icon, title, children, actions }: SettingsRowProps) {
  return (
    <div className={styles.row}>
      <ActionIcon name={icon} size={24} />
      <div className={styles.copy}>
        <h2>{title}</h2>
        {children}
      </div>
      {actions && <div className={styles.actions}>{actions}</div>}
    </div>
  );
}
