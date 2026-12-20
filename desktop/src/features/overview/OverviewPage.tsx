import { PageHeader } from "../../components/ui/PageHeader";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { ConnectionStatesRow } from "./components/ConnectionStatesRow";
import { DevicesAndStorageRow } from "./components/DevicesAndStorageRow";
import { OperationsRow } from "./components/OperationsRow";
import { ScannerAlertBanner } from "./components/ScannerAlertBanner";
import { ServerHeroCard } from "./components/ServerHeroCard";
import {
  OVERVIEW_HEADER,
  getOverviewVariantConfig,
  resolveOverviewVariant,
} from "./mocks/overviewData";
import styles from "./OverviewPage.module.css";

/**
 * Visão geral. Frames Figma: 2:75 (default), 2:1761 (offline), 2:1943 (expired),
 * 2:2633 (compact via UiPrefs), 2:3358 (light via UiPrefs).
 */
export function OverviewPage({ variant }: { variant?: string }) {
  const resolved = resolveOverviewVariant(variant);
  const config = getOverviewVariantConfig(resolved);

  return (
    <>
      <PageHeader
        eyebrow={OVERVIEW_HEADER.eyebrow}
        title={OVERVIEW_HEADER.title}
        subtitle={OVERVIEW_HEADER.subtitle}
      />
      <div className={styles.content}>
        {config.banner ? <ConnectionBanner config={config.banner} /> : null}
        <ServerHeroCard
          statusLabel={config.heroStatusLabel}
          forceCompact={resolved === "compact"}
          forceLight={resolved === "light"}
        />
        <ScannerAlertBanner dialogId={config.scanDialogId} />
        <OperationsRow />
        <DevicesAndStorageRow />
        <ConnectionStatesRow
          offlineLinkActive={config.offlineLinkActive}
          expiredLinkActive={config.expiredLinkActive}
        />
      </div>
    </>
  );
}
