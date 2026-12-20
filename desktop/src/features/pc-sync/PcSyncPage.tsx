import { PageHeader } from "../../components/ui/PageHeader";
import { AgentCard } from "./components/AgentCard";
import { AutomationCard } from "./components/AutomationCard";
import { ConfiguredGamesCard } from "./components/ConfiguredGamesCard";
import { PC_SYNC_HEADER } from "./mocks/pcSyncData";
import styles from "./PcSyncPage.module.css";

/** PC e sincronização — Figma frame 2:391 (`/pc-sync`). */
export function PcSyncPage(_props: { variant?: string }) {
  return (
    <>
      <PageHeader
        eyebrow={PC_SYNC_HEADER.eyebrow}
        title={PC_SYNC_HEADER.title}
        subtitle={PC_SYNC_HEADER.subtitle}
      />
      <div className={styles.content}>
        <AgentCard />
        <ConfiguredGamesCard />
        <AutomationCard />
      </div>
    </>
  );
}
