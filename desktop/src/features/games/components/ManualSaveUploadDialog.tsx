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
  uploadBases?: Record<string, string> | null;
  fromCache: boolean;
  busy: boolean;
  onClose: () => void;
  onSubmit: (targetPath: string, localFilePath: string) => Promise<void>;
};

export function ManualSaveUploadDialog({
  open,
  gameName,
  initialTargetPath,
  uploadBases,
  fromCache,
  busy,
  onClose,
  onSubmit,
}: ManualSaveUploadDialogProps) {
  const [localFilePath, setLocalFilePath] = useState("");
  const [targetPath, setTargetPath] = useState(initialTargetPath);
  const [pickerNotice, setPickerNotice] = useState<string | null>(null);
  const [allowLegacy, setAllowLegacy] = useState(false);
  const [picking, setPicking] = useState(false);
  const presence = usePresence(open, 160);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    setAllowLegacy(false);
    setLocalFilePath("");
    const paths = Object.keys(uploadBases ?? {});
    setTargetPath(!uploadBases || paths.includes(initialTargetPath) ? initialTargetPath : paths.length === 1 ? paths[0] : "");
    setPickerNotice(null);
  }, [open, initialTargetPath, uploadBases]);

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

  const paths = Object.keys(uploadBases ?? {});
  const reviewed = uploadBases
    ? paths.includes(targetPath) && /^[0-9a-f]{64}$/.test(uploadBases[targetPath])
    : allowLegacy && Boolean(targetPath.trim());
  const canSubmit = !busy && !picking && !fromCache && reviewed && Boolean(localFilePath.trim());

  const handleConfirm = async () => {
    if (!canSubmit) return;
    try {
      await onSubmit(targetPath.trim(), localFilePath.trim());
    } catch (err) {
      setPickerNotice(normalizeCommandError(err).message);
    }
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
            Destino no servidor
          </label>
          {uploadBases ? (
            <select
              id="manual-upload-target"
              className={styles.input}
              value={targetPath}
              disabled={busy || paths.length === 0}
              onChange={(e) => setTargetPath(e.target.value)}
            >
              <option value="" disabled>Escolha o save</option>
              {paths.map((path) => <option key={path} value={path}>{path}</option>)}
            </select>
          ) : (
            <input
              id="manual-upload-target"
              type="text"
              className={styles.input}
              value={targetPath}
              disabled={busy}
              onChange={(e) => { setTargetPath(e.target.value); setAllowLegacy(false); }}
            />
          )}
        </div>

        {fromCache ? (
          <Callout tone="warning">Reconecte e atualize o histórico para conferir a versão ativa.</Callout>
        ) : !uploadBases ? (
          <Callout tone="warning">
            Este servidor não verifica se o save mudou durante o envio. Atualize o servidor para proteger a versão ativa.
            <label>
              <input type="checkbox" checked={allowLegacy} onChange={(e) => setAllowLegacy(e.target.checked)} />
              Enviar mesmo sem verificação
            </label>
          </Callout>
        ) : paths.length === 0 ? (
          <Callout tone="warning">Nenhuma cópia ativa confirmada. Atualize os saves no painel antes de enviar.</Callout>
        ) : null}

        <div className={styles.footer}>
          <Button disabled={busy} onClick={onClose}>
            Cancelar
          </Button>
          <Button
            tone="accent"
            disabled={!canSubmit}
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
