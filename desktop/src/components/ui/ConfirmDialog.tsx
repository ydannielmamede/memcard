import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { usePresence } from "../../styles/motion";
import { Button } from "./Button";
import styles from "./ConfirmDialog.module.css";

export type ConfirmDialogProps = {
  open: boolean;
  title: string;
  description: string;
  consequence?: string;
  confirmLabel: string;
  cancelLabel?: string;
  tone?: "danger" | "warning" | "accent";
  requireKeyword?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * Diálogo modal de confirmação acessível (substitui window.confirm e caixas inline destrutivas).
 * Sempre explica exatamente o que será perdido ou sobrescrito.
 */
export function ConfirmDialog({
  open,
  title,
  description,
  consequence,
  confirmLabel,
  cancelLabel = "Cancelar",
  tone = "danger",
  requireKeyword,
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const [typed, setTyped] = useState("");
  const presence = usePresence(open, 160);

  useEffect(() => {
    if (!open) setTyped("");
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) {
        e.preventDefault();
        onCancel();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [busy, onCancel, open]);

  if (!presence.mounted || typeof document === "undefined") return null;

  const keywordOk =
    !requireKeyword || typed.trim().toUpperCase() === requireKeyword.trim().toUpperCase();

  return createPortal(
    <div
      className={[styles.backdrop, presence.state === "exiting" ? styles.backdropExit : ""].filter(Boolean).join(" ")}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div
        className={[styles.dialog, presence.state === "exiting" ? styles.dialogExit : ""].filter(Boolean).join(" ")}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="memcard-confirm-title"
        aria-describedby="memcard-confirm-desc"
        onAnimationEnd={presence.onAnimationEnd}
      >
        <h2 id="memcard-confirm-title" className={styles.title}>
          {title}
        </h2>
        <p id="memcard-confirm-desc" className={styles.description}>
          {description}
        </p>
        {consequence ? (
          <div
            className={[
              styles.consequence,
              tone === "danger" ? styles.consequenceDanger : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            {consequence}
          </div>
        ) : null}
        {requireKeyword ? (
          <label className={styles.keywordWrap}>
            <span>
              Digite <code>{requireKeyword}</code> para confirmar:
            </span>
            <input
              type="text"
              autoFocus
              className={styles.keywordInput}
              placeholder={requireKeyword}
              value={typed}
              disabled={busy}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && keywordOk && !busy) {
                  e.preventDefault();
                  onConfirm();
                }
              }}
            />
          </label>
        ) : null}
        <div className={styles.footer}>
          <Button disabled={busy} onClick={onCancel}>
            {cancelLabel}
          </Button>
          <Button
            tone={tone === "danger" ? "danger" : tone === "warning" ? "warning" : "accent"}
            disabled={busy || !keywordOk}
            onClick={onConfirm}
          >
            {busy ? "Processando…" : confirmLabel}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
