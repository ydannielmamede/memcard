import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Tag } from "../../components/ui/Tag";
import { ToggleSwitch } from "../../components/ui/ToggleSwitch";
import { pluralize } from "../../services/formatters";
import type { DesktopLauncherItemDto, PendingSteamShortcutDto } from "../../services/types";
import styles from "./AutoDesktopLaunchersPanel.module.css";

type AutoDesktopLaunchersPanelProps = {
  items: DesktopLauncherItemDto[];
  pendingQueue: PendingSteamShortcutDto[];
  autoSyncEnabled: boolean;
  createOnDesktop: boolean;
  cleanOrphans: boolean;
  lastOrphansRemoved?: number;
  busy?: boolean;
  onToggleDesktop: (next: boolean) => void;
  onToggleCleanOrphans: (next: boolean) => void;
  onSyncNow: () => void;
};

function iconSourceLabel(item: DesktopLauncherItemDto): string {
  switch (item.iconSource) {
    case "grid":
      return "Ícone local (grid)";
    case "librarycache":
      return "Ícone local (librarycache)";
    case "sgdb_cache":
      return "Ícone SGDB (cache)";
    default:
      return item.iconStatus === "local" ? "Ícone local" : "Sem ícone local";
  }
}

export function AutoDesktopLaunchersPanel({
  items,
  pendingQueue,
  autoSyncEnabled,
  createOnDesktop,
  cleanOrphans,
  lastOrphansRemoved = 0,
  busy = false,
  onToggleDesktop,
  onToggleCleanOrphans,
  onSyncNow,
}: AutoDesktopLaunchersPanelProps) {
  const existingIds = new Set(items.map((i) => i.appId));
  const pendingRows: DesktopLauncherItemDto[] = pendingQueue
    .filter((p) => !existingIds.has(p.appId))
    .map((p) => ({
      appId: p.appId,
      launchId: p.launchId,
      name: p.gameName,
      iconStatus: "missing",
      iconPath: null,
      desktopPath: "",
      action: "create",
      iconSource: "missing",
      targetLabel: createOnDesktop ? "Menu + Desktop" : "Menu",
      pendingSteam: true,
    }));

  const mergedRows = [...pendingRows, ...items];
  const activeCount = items.filter((i) => i.action !== "preserve_external").length;

  return (
    <section className={styles.section} aria-label="Atalhos .desktop automáticos">
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <div className={styles.titleRow}>
            <h2 className={styles.title}>Atalhos .desktop automáticos</h2>
            <Tag tone={autoSyncEnabled ? "success" : "neutral"}>
              {autoSyncEnabled ? "✓ Sincronização ativa" : "Sincronização manual"}
            </Tag>
            <span className={styles.metaText}>
              {pluralize(activeCount, "ativo", "ativos")}
              {lastOrphansRemoved > 0
                ? ` · ${pluralize(lastOrphansRemoved, "órfão limpo", "órfãos limpos")}`
                : ""}
            </span>
          </div>
          <p className={styles.subtitle}>
            Jogos vinculados ao Heroic abrem direto por ele. Para jogar pela Steam,
            use a biblioteca, o Big Picture ou a opção “Abrir pela Steam” no menu do atalho.
          </p>
        </div>
        <div className={styles.controls}>
          <label className={styles.toggleLabel}>
            <span>Área de Trabalho</span>
            <ToggleSwitch
              ariaLabel="Criar atalhos na Área de Trabalho"
              checked={createOnDesktop}
              disabled={busy}
              onChange={onToggleDesktop}
            />
          </label>
          <label className={styles.toggleLabel}>
            <span>Limpar órfãos</span>
            <ToggleSwitch
              ariaLabel="Limpar atalhos .desktop órfãos"
              checked={cleanOrphans}
              disabled={busy}
              onChange={onToggleCleanOrphans}
            />
          </label>
          <Button disabled={busy} onClick={onSyncNow}>
            <ActionIcon name="sync" size={14} />
            Sincronizar .desktop
          </Button>
        </div>
      </div>

      <div className={styles.tableWrap}>
        {mergedRows.length === 0 ? (
          <div className={styles.emptyState}>
            Nenhum atalho não-Steam encontrado em shortcuts.vdf ainda.
          </div>
        ) : (
          <div role="table" aria-label="Lista de atalhos .desktop">
            <div className={styles.tableHeader} role="row">
              <span role="columnheader">JOGO</span>
              <span role="columnheader" className={styles.hideSmall}>
                APPID / RUNGAMEID
              </span>
              <span role="columnheader">ÍCONE</span>
              <span role="columnheader" className={styles.hideSmall}>
                DESTINO
              </span>
              <span role="columnheader">STATUS</span>
            </div>
            {mergedRows.map((row) => (
              <div key={`${row.pendingSteam ? "pend-" : ""}${row.appId}`} className={styles.tableRow} role="row">
                <span role="cell">
                  <strong>{row.name}</strong>
                </span>
                <span role="cell" className={`${styles.mono} ${styles.hideSmall}`} title={row.launchId}>
                  {row.appId}
                  {row.launchId ? ` · ${row.launchId}` : ""}
                </span>
                <span role="cell" className={styles.iconCell}>
                  <ActionIcon name="image" size={13} />
                  <span>{iconSourceLabel(row)}</span>
                </span>
                <span role="cell" className={styles.hideSmall}>
                  {row.targetLabel || (createOnDesktop ? "Menu + Desktop" : "Menu")}
                </span>
                <span role="cell">
                  {row.pendingSteam ? (
                    <Tag tone="warning">◷ Aguardando Steam</Tag>
                  ) : row.action === "preserve_external" ? (
                    <Tag tone="neutral">Externo preservado</Tag>
                  ) : (
                    <Tag tone="success">✓ Sincronizado</Tag>
                  )}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
