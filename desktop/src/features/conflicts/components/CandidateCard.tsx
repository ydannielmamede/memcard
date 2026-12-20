import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import type { ConflictCandidate } from "../mocks/conflictsData";
import styles from "../ConflictsPage.module.css";

export function CandidateCard({ candidate }: { candidate: ConflictCandidate }) {
  return (
    <Panel className={styles.candidateCard}>
      <p className={styles.candidateEyebrow}>{candidate.eyebrow}</p>
      <h3 className={styles.candidateOrigin}>{candidate.origin}</h3>
      <p className={styles.candidateMeta}>{candidate.meta}</p>
      <div className={styles.divider} />
      <p className={styles.hashLabel}>SHA-256</p>
      <div className={styles.hashValue}>
        <p>{candidate.sha256Lines[0]}</p>
        <p>{candidate.sha256Lines[1]}</p>
      </div>
      <div className={styles.tagRow}>
        <Tag tone="success">{candidate.integrityLabel}</Tag>
      </div>
    </Panel>
  );
}
