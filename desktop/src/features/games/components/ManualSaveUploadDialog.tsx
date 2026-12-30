import { useEffect, useId, useRef, useState } from "react";
import { useFocusTrap } from "../../../hooks/useFocusTrap";
import { ActionIcon } from "../../../components/ui/ActionIcon";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import { usePresence } from "../../../styles/motion";
import { TimelineIcon } from "./TimelineIcons";
import styles from "./ManualSaveUploadDialog.module.css";

export type ManualSaveUploadDialogProps = {
  open: boolean;
  gameName: string;
  initialTargetPath: string;
  busy: boolean;
  onClose: () => void;
  onSubmit: (targetPath: string, localFilePath: string) => Promise<void>;
};

export function ManualSaveUploadDialog({
  open,
  gameName,
  initialTargetPath,
  busy,
  onClose,
  onSubmit,
}: ManualSaveUploadDialogProps) {
  const [localFilePath, setLocalFilePath] = useState("");
  const [targetPath, setTargetPath] = useState(initialTargetPath);
  const [pickerNotice, setPickerNotice] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const presence = usePresence(open, 160);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    setTargetPath(initialTargetPath);
    setPickerNotice(null);
  }, [open, initialTargetPath]);

  useFocusTrap(dialogRef, {
    active: open,
    onEscape: onClose,
    disableEscape: busy,
    autoFocus: true,
  });

  if (!presence.mounted) return null;

  const handlePickFile = async () => {
    setPicking(true);
    setPickerNotice(null);
    try {
      const picked = await tauriClient.pickLocalSaveFile();
      if (picked) {
        setLocalFilePath(picked);
      }
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setPickerNotice(
        normalized.code === "NOT_FOUND"
          ? "Seletor nativo (zenity ou kdialog) indisponível neste sistema. Digite o caminho autorizado abaixo."
          : normalized.message,
      );
    } finally {
      setPicking(false);
    }
  };

  const handleConfirm = async () => {
    if (!localFilePath.trim() || !targetPath.trim()) return;
    await onSubmit(targetPath.trim(), localFilePath.trim());
    setLocalFilePath("");
  };

  return (
    <div
      className={[styles.backdrop, presence.state === "exiting" ? styles.backdropExit : ""].filter(Boolean).join(" ")}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className={[styles.dialog, presence.state === "exiting" ? styles.dialogExit : ""].filter(Boolean).join(" ")}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onAnimationEnd={presence.onAnimationEnd}
      >
        <div className={styles.header}>
          <div className={styles.titleBlock}>
            <span className={styles.eyebrow}>ENVIO SOB DEMANDA · {gameName}</span>
            <h2 id={titleId} className={styles.title}>
              Enviar save manual
            </h2>
          </div>
          <button
            type="button"
            className={styles.closeBtn}
            aria-label="Fechar"
            disabled={busy}
            onClick={onClose}
          >
            <ActionIcon name="x" size={16} />
          </button>
        </div>

        {pickerNotice ? (
          <Callout tone="warning" onDismiss={() => setPickerNotice(null)}>
            {pickerNotice}
          </Callout>
        ) : null}

        <div className={styles.field}>
          <label htmlFor="manual-upload-local" className={styles.label}>
            Arquivo local
          </label>
          <div className={styles.pickRow}>
            <input
              id="manual-upload-local"
              type="text"
              className={styles.input}
              placeholder="/caminho/para/o/save.zip"
              value={localFilePath}
              disabled={busy}
              onChange={(e) => setLocalFilePath(e.target.value)}
            />
            <Button disabled={busy || picking} onClick={() => void handlePickFile()}>
              {picking ? "Abrindo…" : "Escolher arquivo…"}
            </Button>
          </div>
        </div>

        <div className={styles.field}>
          <label htmlFor="manual-upload-target" className={styles.label}>
            Destino no servidor (pré-preenchido)
          </label>
          <input
            id="manual-upload-target"
            type="text"
            className={styles.input}
            placeholder="pc/jogo/save.zip"
            value={targetPath}
            disabled={busy}
            onChange={(e) => setTargetPath(e.target.value)}
          />
        </div>

        <div className={styles.footer}>
          <Button disabled={busy} onClick={onClose}>
            Cancelar
          </Button>
          <Button
            tone="accent"
            disabled={busy || !localFilePath.trim() || !targetPath.trim()}
            onClick={() => void handleConfirm()}
          >
            <TimelineIcon name="upload" size={14} />
            {busy ? "Enviando…" : "Enviar save"}
          </Button>
        </div>
      </div>
    </div>
  );
}
