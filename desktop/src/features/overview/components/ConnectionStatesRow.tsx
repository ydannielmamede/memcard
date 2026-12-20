import { Link } from "react-router-dom";
import { Tag } from "../../../components/ui/Tag";
import { CONNECTION_STATES_FOOTER } from "../mocks/overviewData";
import styles from "../OverviewPage.module.css";

type ConnectionStatesRowProps = {
  offlineLinkActive: boolean;
  expiredLinkActive: boolean;
};

export function ConnectionStatesRow({ offlineLinkActive, expiredLinkActive }: ConnectionStatesRowProps) {
  return (
    <nav className={styles.statesRow} aria-label={CONNECTION_STATES_FOOTER.label}>
      <span className={styles.statesLabel}>{CONNECTION_STATES_FOOTER.label}</span>
      {offlineLinkActive ? (
        <Link to={CONNECTION_STATES_FOOTER.offlineTo} className={styles.stateLink}>
          <Tag tone="neutral">{CONNECTION_STATES_FOOTER.offlineLabel}</Tag>
        </Link>
      ) : (
        <Tag tone="neutral">{CONNECTION_STATES_FOOTER.offlineLabel}</Tag>
      )}
      {expiredLinkActive ? (
        <Link to={CONNECTION_STATES_FOOTER.expiredTo} className={styles.stateLink}>
          <Tag tone="neutral">{CONNECTION_STATES_FOOTER.expiredLabel}</Tag>
        </Link>
      ) : (
        <Tag tone="neutral">{CONNECTION_STATES_FOOTER.expiredLabel}</Tag>
      )}
    </nav>
  );
}
