import { LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { DEVICES_CARD, STORAGE_CARD } from "../mocks/overviewData";
import { ProgressBar } from "./ProgressBar";
import styles from "../OverviewPage.module.css";

export function DevicesAndStorageRow() {
  return (
    <section className={styles.detailsGrid} aria-label="Dispositivos e armazenamento">
      <Panel className={styles.devicesCard}>
        <h2 className={styles.sectionTitle}>{DEVICES_CARD.title}</h2>
        <ul className={styles.deviceList}>
          {DEVICES_CARD.items.map((device) => (
            <li key={device.id} className={styles.deviceRow}>
              <span className={styles.deviceGlyph} aria-hidden="true">
                {device.glyph}
              </span>
              <span className={styles.deviceName}>{device.name}</span>
              <span className={styles.deviceStatus}>{device.status}</span>
            </li>
          ))}
        </ul>
        <div className={styles.actionRow}>
          <LinkButton to={DEVICES_CARD.actionTo}>{DEVICES_CARD.actionLabel}</LinkButton>
          <Tag tone="neutral">{DEVICES_CARD.scopeLabel}</Tag>
        </div>
      </Panel>

      <Panel className={styles.storageCard}>
        <h2 className={styles.sectionTitle}>{STORAGE_CARD.title}</h2>
        <p className={styles.storageValue}>{STORAGE_CARD.value}</p>
        <ProgressBar percent={STORAGE_CARD.progressPercent} label={STORAGE_CARD.progressLabel} />
        <p className={styles.storageMeta}>{STORAGE_CARD.usageMeta}</p>
        <p className={styles.storageMeta}>{STORAGE_CARD.description}</p>
        <div className={styles.actionRow}>
          <LinkButton to={STORAGE_CARD.actionTo}>{STORAGE_CARD.actionLabel}</LinkButton>
          <Tag tone="neutral">{STORAGE_CARD.scopeLabel}</Tag>
        </div>
      </Panel>
    </section>
  );
}
