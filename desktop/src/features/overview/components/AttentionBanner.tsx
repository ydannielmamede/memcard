import { Button, LinkButton } from "../../../components/ui/Button";
import { TimelineIcon } from "../../games/components/TimelineIcons";
import styles from "../OverviewPage.module.css";

export type AttentionBannerProps = {
  conflictGames: string[];
  openConflictsCount: number;
  pendingDownloadNames: string[];
  pendingUploadNames: string[];
  webdavMissing: boolean;
  updateVersion: string | null;
  syncingPending: boolean;
  onSyncPending: () => void;
};

function formatNameList(names: string[], limit = 2): string {
  if (names.length === 0) return "";
  if (names.length <= limit) return names.join(", ");
  return `${names.slice(0, limit).join(", ")} e +${names.length - limit}`;
}

export function AttentionBanner({
  conflictGames,
  openConflictsCount,
  pendingDownloadNames,
  pendingUploadNames,
  webdavMissing,
  updateVersion,
  syncingPending,
  onSyncPending,
}: AttentionBannerProps) {
  const totalPending = pendingDownloadNames.length + pendingUploadNames.length;
  const hasConflict = openConflictsCount > 0;
  const hasAnything = hasConflict || totalPending > 0 || webdavMissing || Boolean(updateVersion);
  if (!hasAnything) return null;

  const summaryParts: string[] = [];
  if (hasConflict) {
    const named = formatNameList(conflictGames);
    summaryParts.push(
      openConflictsCount === 1
        ? `1 conflito (local × servidor)${named ? ` em ${named}` : ""}`
        : `${openConflictsCount} conflitos (local × servidor)${named ? ` (${named})` : ""}`,
    );
  }
  if (totalPending > 0) {
    const allNames = [...pendingDownloadNames, ...pendingUploadNames];
    const named = formatNameList(allNames);
    summaryParts.push(
      totalPending === 1
        ? `1 pendente${named ? ` (${named})` : ""}`
        : `${totalPending} pendentes${named ? ` (${named})` : ""}`,
    );
  }
  if (webdavMissing && !hasConflict && totalPending === 0) {
    summaryParts.push("WebDAV ainda não configurado para sincronizar saves locais");
  }
  if (updateVersion && !hasConflict && totalPending === 0 && !webdavMissing) {
    summaryParts.push(`Nova versão do MemCard Desktop disponível (${updateVersion})`);
  }

  const toneClass = hasConflict
    ? styles.attentionConflict
    : totalPending > 0 || webdavMissing
      ? styles.attentionWarn
      : styles.attentionInfo;

  return (
    <section
      className={[styles.attentionBanner, toneClass].join(" ")}
      role="region"
      aria-label="Atenção necessária"
    >
      <div className={styles.attentionIcon} aria-hidden="true">
        <TimelineIcon name={hasConflict ? "alert" : updateVersion && !totalPending && !webdavMissing ? "download" : "sync"} size={18} />
      </div>
      <div className={styles.attentionCopy}>
        <h2 className={styles.attentionTitle}>{summaryParts.join(" · ")}</h2>
        <p className={styles.attentionBody}>
          {hasConflict || totalPending > 0
            ? "Nenhum save local é sobrescrito automaticamente ao abrir o app. Revise ou aplique com 1 clique."
            : webdavMissing
              ? "Conecte as credenciais WebDAV para habilitar o envio e download automático dos seus saves."
              : "Atualize quando quiser em Configurações para receber melhorias e correções."}
        </p>
      </div>
      <div className={styles.attentionActions}>
        {updateVersion && (hasConflict || totalPending > 0 || webdavMissing) ? (
          <LinkButton to="/settings" className={styles.updateChip}>
            ↑ AppImage {updateVersion}
          </LinkButton>
        ) : null}
        {webdavMissing ? (
          <LinkButton to="/connect" tone={hasConflict ? "default" : "accent"}>
            Conectar WebDAV
          </LinkButton>
        ) : null}
        {totalPending > 0 ? (
          <Button
            tone={hasConflict ? "default" : "accent"}
            disabled={syncingPending}
            onClick={onSyncPending}
          >
            {syncingPending ? "Sincronizando…" : `Sincronizar pendentes (${totalPending})`}
          </Button>
        ) : null}
        {hasConflict ? (
          <LinkButton to="/conflicts" tone="danger">
            Resolver conflito
          </LinkButton>
        ) : updateVersion && totalPending === 0 && !webdavMissing ? (
          <LinkButton to="/settings" tone="accent">
            Ver atualização
          </LinkButton>
        ) : null}
      </div>
    </section>
  );
}
