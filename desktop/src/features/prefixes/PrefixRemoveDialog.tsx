import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { pluralize } from "../../services/formatters";
import type { PrefixEntryDto } from "../../services/types";
import styles from "./PrefixRemoveDialog.module.css";

type PrefixRemoveDialogProps = {
  prefix: PrefixEntryDto;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: (action: "quarantine" | "delete", acknowledgeSaves: boolean) => Promise<void> | void;
};

export function PrefixRemoveDialog({
  prefix,
  busy = false,
  onCancel,
  onConfirm,
}: PrefixRemoveDialogProps) {
  const [action, setAction] = useState<"quarantine" | "delete">("quarantine");
  const [acknowledged, setAcknowledged] = useState(false);

  const hasSaves = prefix.saveFileCount > 0;
  const canConfirm = !busy && (!hasSaves || acknowledged);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  return (
    <div
      className={styles.overlay}
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="prefix-remove-title"
      >
        <div className={styles.header}>
          <h2 id="prefix-remove-title" className={styles.title}>
            Remover prefixo — {prefix.name}
          </h2>
          <p className={styles.subtitle}>
            Escolha como deseja limpar este prefixo. A quarentena reversível é o modo recomendado.
          </p>
        </div>

        <code className={styles.pathCode}>{prefix.path}</code>

        <div className={styles.options} role="radiogroup" aria-label="Modo de remoção">
          <label
            className={[
              styles.radioCard,
              action === "quarantine" ? styles.radioCardActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <input
              type="radio"
              name="prefix-remove-action"
              checked={action === "quarantine"}
              onChange={() => setAction("quarantine")}
            />
            <span className={styles.radioText}>
              <span className={styles.radioTitle}>Mover para quarentena (reversível)</span>
              <span className={styles.radioDesc}>
                Move a pasta para .memcard-quarantine no mesmo disco para restauração manual futura.
              </span>
            </span>
          </label>
          <label
            className={[
              styles.radioCard,
              action === "delete" ? styles.radioCardActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <input
              type="radio"
              name="prefix-remove-action"
              checked={action === "delete"}
              onChange={() => setAction("delete")}
            />
            <span className={styles.radioText}>
              <span className={styles.radioTitle}>Excluir permanentemente</span>
              <span className={styles.radioDesc}>
                Libera o espaço em disco imediatamente após backup dos saves detectados.
              </span>
            </span>
          </label>
        </div>

        {hasSaves ? (
          <Callout
            tone="warning"
            title={pluralize(
              prefix.saveFileCount,
              "arquivo de usuário/save detectado",
              "arquivos de usuário/save detectados",
            )}
          >
            Um backup automático será criado na pasta de segurança antes da ação.
          </Callout>
        ) : null}

        {hasSaves ? (
          <label className={styles.ackLabel}>
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
            />
            <span>
              Confirmo que revisei os {pluralize(prefix.saveFileCount, "arquivo", "arquivos")} e quero continuar.
            </span>
          </label>
        ) : null}

        <div className={styles.footer}>
          <Button disabled={busy} onClick={onCancel}>
            Cancelar
          </Button>
          <Button
            tone="danger"
            disabled={!canConfirm}
            onClick={() => void onConfirm(action, acknowledged)}
          >
            {action === "quarantine" ? "Mover para quarentena" : "Excluir prefixo"}
          </Button>
        </div>
      </div>
    </div>
  );
}
