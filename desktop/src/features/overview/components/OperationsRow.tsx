import { LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { OPERATIONS_CARDS } from "../mocks/overviewData";
import { ProgressBar } from "./ProgressBar";
import styles from "../OverviewPage.module.css";

export function OperationsRow() {
  return (
    <section className={styles.operationsGrid} aria-label="Operações do servidor">
      {OPERATIONS_CARDS.map((card) => (
        <Panel key={card.id} className={styles.operationCard}>
          <h2 className={styles.metricTitle}>{card.title}</h2>
          <p className={styles.metricValue}>{card.value}</p>
          <p className={styles.metricMeta}>{card.meta}</p>
          {typeof card.progressPercent === "number" && card.progressLabel ? (
            <ProgressBar percent={card.progressPercent} label={card.progressLabel} />
          ) : null}
          <div className={styles.actionRow}>
            <LinkButton to={card.actionTo}>{card.actionLabel}</LinkButton>
            <Tag tone="neutral">{card.scopeLabel}</Tag>
          </div>
        </Panel>
      ))}
    </section>
  );
}
