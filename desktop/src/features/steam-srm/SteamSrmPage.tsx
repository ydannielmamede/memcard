import { Fragment } from "react";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SetupStepRow } from "./components/SetupStepRow";
import {
  getSteamSrmSteps,
  STEAM_SRM_HEADER,
  type SteamSrmVariant,
} from "./mocks/steamSrmData";
import styles from "./SteamSrmPage.module.css";

function normalizeVariant(variant?: string): SteamSrmVariant {
  return variant === "srm-closed" ? "srm-closed" : "default";
}

/** Steam e SRM — Figma frames 2:470 (`/steam-srm`) e 2:2270 (`/steam-srm/closed`). */
export function SteamSrmPage({ variant }: { variant?: string }) {
  const resolvedVariant = normalizeVariant(variant);
  const steps = getSteamSrmSteps(resolvedVariant);

  return (
    <>
      <PageHeader
        eyebrow={STEAM_SRM_HEADER.eyebrow}
        title={STEAM_SRM_HEADER.title}
        subtitle={STEAM_SRM_HEADER.subtitle}
      />
      <Panel className={styles.flowPanel}>
        {steps.map((step, index) => (
          <Fragment key={step.number}>
            {index > 0 ? <div className={styles.divider} aria-hidden="true" /> : null}
            <SetupStepRow step={step} />
          </Fragment>
        ))}
      </Panel>
    </>
  );
}
