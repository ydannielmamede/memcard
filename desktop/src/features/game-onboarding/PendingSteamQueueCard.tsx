import { useState } from "react";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Collapsible } from "../../components/ui/Collapsible";
import { Tag } from "../../components/ui/Tag";
import type { PendingSteamShortcutDto } from "../../services/types";
import styles from "./PendingSteamQueueCard.module.css";

type PendingSteamQueueCardProps = {
  items: PendingSteamShortcutDto[];
  busy?: boolean;
  onApplyNow: (reopenSteam: boolean) => void;
  onRemoveItem?: (id: string) => void;
};

export function PendingSteamQueueCard({
  items,
  busy = false,
  onApplyNow,
  onRemoveItem,
}: PendingSteamQueueCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [reopenSteam, setReopenSteam] = useState(false);

  if (items.length === 0) return null;

  const summaryNames = items
    .slice(0, 3)
    .map((item) => item.gameName)
    .join(", ");
  const extra = items.length > 3 ? ` e mais ${items.length - 3}` : "";

  return (
    <section className={styles.card} aria-label="Fila segura aguardando a Steam fechar">
      <div className={styles.topRow}>
        <div className={styles.copy}>
          <span className={styles.icon} aria-hidden="true">
            <ActionIcon name="alert" size={16} />
          </span>
          <div className={styles.textGroup}>
            <span className={styles.title}>
              {items.length === 1
                ? "1 alteração aguardando a Steam fechar"
                : `${items.length} alterações aguardando a Steam fechar`}
            </span>
            <span className={styles.subtitle}>
              {summaryNames}
              {extra} já estão prontos no MemCard. Feche a Steam para gravar shortcuts.vdf, artes e
              .desktop — ou aplique agora.
            </span>
          </div>
        </div>
        <div className={styles.actions}>
          <Button disabled={busy} onClick={() => setExpanded((prev) => !prev)}>
            {expanded ? "Ocultar fila" : "Ver fila…"}
          </Button>
          <Button disabled={busy} onClick={() => onApplyNow(reopenSteam)}>
            <ActionIcon name="power" size={14} />
            Fechar Steam e aplicar agora
          </Button>
        </div>
      </div>

      <Collapsible open={expanded} unmountWhenClosed>
        <div className={styles.queueList}>
          {items.map((item) => (
            <div key={item.id} className={styles.queueItem}>
              <div className={styles.queueMeta}>
                <strong>{item.gameName}</strong>
                <Tag tone="neutral">
                  {item.gameKind === "native_recomp" ? "Nativo / Recompilado" : "Windows (Proton)"}
                </Tag>
                <span className={styles.mono}>AppID {item.appId}</span>
              </div>
              {onRemoveItem ? (
                <Button disabled={busy} onClick={() => onRemoveItem(item.id)}>
                  Remover
                </Button>
              ) : null}
            </div>
          ))}
          <label className={styles.reopenLabel}>
            <input
              type="checkbox"
              checked={reopenSteam}
              onChange={(e) => setReopenSteam(e.target.checked)}
            />
            <span>Reabrir a Steam automaticamente após aplicar a fila</span>
          </label>
        </div>
      </Collapsible>
    </section>
  );
}
