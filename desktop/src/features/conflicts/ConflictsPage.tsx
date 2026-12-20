import { useDialog } from "../../app/providers/Dialogs";
import { LinkButton } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Tag } from "../../components/ui/Tag";
import { CandidateCard } from "./components/CandidateCard";
import { ConflictInbox } from "./components/ConflictInbox";
import { DecisionPanel } from "./components/DecisionPanel";
import {
  ACTIVE_CONFLICT_ALERT,
  ACTIVE_CONFLICT_CANDIDATES,
  BLOCKED_BANNER,
  resolveConflictsVariant,
} from "./mocks/conflictsData";
import styles from "./ConflictsPage.module.css";

/**
 * Conflitos. Frames Figma: 2:312 (default), 2:2125 (restore-blocked).
 */
export function ConflictsPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveConflictsVariant(rawVariant);
  const { openDialog } = useDialog();
  const isBlocked = variant === "restore-blocked";

  return (
    <>
      <PageHeader
        eyebrow="REVISÃO MANUAL"
        title="Conflitos"
        subtitle="Compare as versões e decida o que fazer com cada conflito."
      />
      <div className={styles.content}>
        {isBlocked ? (
          <section className={styles.blockedBanner} role="alert">
            <h2 className={styles.blockedBannerTitle}>{BLOCKED_BANNER.title}</h2>
            <p className={styles.blockedBannerText}>{BLOCKED_BANNER.description}</p>
          </section>
        ) : null}

        <div className={styles.layout}>
          <ConflictInbox onOpenDialog={openDialog} />

          <div className={styles.comparison}>
            <section className={styles.alertPanel}>
              <h2 className={styles.alertTitle}>{ACTIVE_CONFLICT_ALERT.title}</h2>
              <p className={styles.alertText}>{ACTIVE_CONFLICT_ALERT.description}</p>
            </section>

            <div className={styles.candidatesGrid}>
              {ACTIVE_CONFLICT_CANDIDATES.map((candidate) => (
                <CandidateCard key={candidate.id} candidate={candidate} />
              ))}
            </div>

            <DecisionPanel variant={variant} onOpenDialog={openDialog} />

            <div className={styles.toggleRow}>
              <LinkButton to={isBlocked ? "/conflicts" : "/conflicts/restore-blocked"}>
                Ver restauração bloqueada
              </LinkButton>
              <Tag tone="neutral">No servidor</Tag>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
