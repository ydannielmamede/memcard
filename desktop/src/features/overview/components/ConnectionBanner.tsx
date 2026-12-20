import { LinkButton } from "../../../components/ui/Button";
import type { ConnectionBannerConfig } from "../mocks/overviewData";
import styles from "../OverviewPage.module.css";

export function ConnectionBanner({ config }: { config: ConnectionBannerConfig }) {
  return (
    <section className={styles.connectionBanner} role="status" aria-live="polite">
      <p className={styles.connectionBannerTitle}>{config.title}</p>
      <p className={styles.connectionBannerBody}>{config.body}</p>
      <LinkButton to={config.actionTo} tone={config.actionTone} className={styles.connectionBannerAction}>
        {config.actionLabel}
      </LinkButton>
    </section>
  );
}
