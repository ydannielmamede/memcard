import activityTraceCompact from "../../../assets/overview/activity-trace-compact.svg";
import activityTraceDark from "../../../assets/overview/activity-trace-dark.svg";
import activityTraceLight from "../../../assets/overview/activity-trace-light.svg";
import { useUiPrefs } from "../../../app/providers/UiPrefs";
import { LinkButton } from "../../../components/ui/Button";
import { Tag } from "../../../components/ui/Tag";
import { SERVER_HERO } from "../mocks/overviewData";
import styles from "../OverviewPage.module.css";

type ServerHeroCardProps = {
  statusLabel: string;
  forceCompact?: boolean;
  forceLight?: boolean;
};

export function ServerHeroCard({ statusLabel, forceCompact = false, forceLight = false }: ServerHeroCardProps) {
  const { theme, compact } = useUiPrefs();
  const isCompact = forceCompact || compact;
  const isLight = forceLight || theme === "light";

  const traceSrc = isCompact ? activityTraceCompact : isLight ? activityTraceLight : activityTraceDark;
  const traceWidth = isCompact ? 128 : 262;
  const traceHeight = isCompact ? 48 : 72;

  return (
    <section className={styles.heroCard} aria-label="Servidor de saves">
      <div className={styles.heroTop}>
        <div className={styles.heroIdentity}>
          <p className={styles.heroEyebrow}>{SERVER_HERO.eyebrow}</p>
          <h2 className={styles.heroTitle}>{SERVER_HERO.title}</h2>
          <p className={styles.heroMeta}>{SERVER_HERO.meta}</p>
        </div>
        <img
          src={traceSrc}
          width={traceWidth}
          height={traceHeight}
          alt=""
          className={styles.heroTrace}
        />
        <Tag tone="success">{statusLabel}</Tag>
      </div>
      <div className={styles.actionRow}>
        <LinkButton to={SERVER_HERO.actionTo}>{SERVER_HERO.actionLabel}</LinkButton>
        <Tag tone="neutral">{SERVER_HERO.scopeLabel}</Tag>
      </div>
    </section>
  );
}
