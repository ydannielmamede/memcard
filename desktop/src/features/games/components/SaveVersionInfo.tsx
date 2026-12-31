import { ActionIcon } from "../../../components/ui/ActionIcon";
import { Tag } from "../../../components/ui/Tag";
import { formatBytes } from "../../../services/formatters";
import type { SaveVersionDto } from "../../../services/types";
import { extractJksvProfileFromRelPath } from "../../switch-sync/jksvProfiles";
import { saveDate } from "../saveDate";
import { TimelineIcon } from "./TimelineIcons";
import styles from "../GameDetailPage.module.css";

export function SaveVersionInfo({ version, current }: { version: SaveVersionDto; current: boolean }) {
  const date = saveDate(version.modifiedAt ?? version.detectedAt);
  const device = version.device?.toLowerCase() === "pc" ? "PC" : version.device;
  const profile = extractJksvProfileFromRelPath(version.relativePath);
  const warning = version.integrityStatus && version.integrityStatus !== "ok";

  return (
    <details className={styles.versionInfo}>
      <summary>
        <ActionIcon name="chevron-right" size={16} />
        <span className={styles.versionCopy}>
          <span className={styles.versionHeadline}>
            {date || "Data indisponível"}
            {current && <span className={styles.currentPill}>Atual</span>}
            {version.pinned && (
              <span className={styles.pinnedPill}>
                <TimelineIcon name="pin-filled" size={12} />
                Fixado
              </span>
            )}
            {version.integrityStatus === "corrupt" ? (
              <Tag tone="error">Arquivo corrompido</Tag>
            ) : warning ? (
              <Tag tone="warning">Verifique o arquivo</Tag>
            ) : null}
          </span>
          <span>
            {[profile, device, formatBytes(version.size)].filter(Boolean).join(" · ")}
          </span>
          {version.note && <span className={styles.versionNote}>{version.note}</span>}
        </span>
      </summary>
      <div className={styles.fileDetails}>
        <code>{version.filename}</code>
        {version.sha256 && <span>SHA-256 <code>{version.sha256}</code></span>}
        {warning && <span>{version.integrityDetail || version.integrityStatus}</span>}
      </div>
    </details>
  );
}
