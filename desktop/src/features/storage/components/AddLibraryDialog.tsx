import { useEffect, useId, useRef, useState } from "react";
import { useFocusTrap } from "../../../hooks/useFocusTrap";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { Tag } from "../../../components/ui/Tag";
import { normalizeCommandError } from "../../../services/tauriClient";
import { usePresence } from "../../../styles/motion";
import type {
  StorageLibraryCreateInputDto,
  StorageLibrarySubdirsDto,
  SystemDiskDto,
} from "../../../services/types";
import { diskKindLabel } from "./DiskLibraryCard";
import styles from "../StoragePage.module.css";

function formatGb(bytes: number): string {
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function effectiveDiskPath(disk: SystemDiskDto): string | null {
  if (disk.writable) return disk.mountPoint;
  if (disk.suggestedPath && disk.suggestedPath.trim().length > 0) {
    return disk.suggestedPath.trim();
  }
  return null;
}

type AddLibraryDialogProps = {
  open: boolean;
  disks: SystemDiskDto[];
  loadingDisks: boolean;
  submitting: boolean;
  onClose: () => void;
  onSubmit: (input: StorageLibraryCreateInputDto) => Promise<void>;
  onPickFolder?: () => Promise<string | null>;
};

export function AddLibraryDialog({
  open,
  disks,
  loadingDisks,
  submitting,
  onClose,
  onSubmit,
  onPickFolder,
}: AddLibraryDialogProps) {
  const [selectedMount, setSelectedMount] = useState<string>("");
  const [customPath, setCustomPath] = useState<string>("");
  const [useCustom, setUseCustom] = useState(false);
  const [label, setLabel] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [subdirs, setSubdirs] = useState<StorageLibrarySubdirsDto>({
    pcGames: true,
    recomps: true,
    prefixes: true,
    roms: false,
    staging: false,
  });
  const [allowIncompatiblePrefixes, setAllowIncompatiblePrefixes] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const presence = usePresence(open, 160);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useFocusTrap(dialogRef, {
    active: open,
    onEscape: onClose,
    disableEscape: submitting,
    autoFocus: true,
  });

  useEffect(() => {
    if (!open) return;
    setFormError(null);
    setAllowIncompatiblePrefixes(false);
    if (disks.length > 0 && !selectedMount && !useCustom) {
      const firstWritable = disks.find((d) => effectiveDiskPath(d) !== null);
      if (firstWritable) {
        setSelectedMount(firstWritable.mountPoint);
        setLabel(firstWritable.label);
        setSubdirs({
          pcGames: true,
          recomps: true,
          prefixes: firstWritable.supportsLinuxPrefixes,
          roms: false,
          staging: false,
        });
      } else {
        setUseCustom(true);
      }
    }
  }, [open, disks, selectedMount, useCustom]);

  if (!presence.mounted) return null;

  const selectedDisk = !useCustom
    ? (disks.find((d) => d.mountPoint === selectedMount) ?? null)
    : null;
  const nonPosixSelected = selectedDisk ? !selectedDisk.supportsLinuxPrefixes : false;
  const prefixBlocked = nonPosixSelected && subdirs.prefixes && !allowIncompatiblePrefixes;
  const targetParent = useCustom
    ? customPath.trim()
    : selectedDisk
      ? (effectiveDiskPath(selectedDisk) ?? "")
      : "";

  const handleSelectDisk = (disk: SystemDiskDto) => {
    setFormError(null);
    if (!disk.writable && !disk.suggestedPath) {
      setUseCustom(true);
      setSelectedMount("");
      setLabel(disk.label);
      setAllowIncompatiblePrefixes(false);
      if (onPickFolder) {
        void onPickFolder()
          .then((picked) => {
            if (picked) setCustomPath(picked);
          })
          .catch((err) => {
            setFormError(normalizeCommandError(err).message);
          });
      }
      return;
    }
    setUseCustom(false);
    setSelectedMount(disk.mountPoint);
    setLabel(disk.label);
    setAllowIncompatiblePrefixes(false);
    setSubdirs((prev) => ({
      ...prev,
      prefixes: disk.supportsLinuxPrefixes ? prev.prefixes : false,
    }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!targetParent) {
      setFormError("Selecione um disco gravável ou informe uma pasta personalizada válida.");
      return;
    }
    if (prefixBlocked) {
      setFormError("Confirme o aviso de filesystem incompatível ou desmarque Prefixos.");
      return;
    }
    try {
      await onSubmit({
        parentPath: targetParent,
        label: label.trim() || undefined,
        isDefault: isDefault || undefined,
        subdirs,
        allowIncompatiblePrefixes: nonPosixSelected && subdirs.prefixes ? allowIncompatiblePrefixes : undefined,
      });
      onClose();
    } catch (err) {
      setFormError(normalizeCommandError(err).message);
    }
  };

  return (
    <div
      className={[styles.modalBackdrop, presence.state === "exiting" ? styles.modalBackdropExit : ""]
        .filter(Boolean)
        .join(" ")}
      role="presentation"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className={[styles.modalDialog, presence.state === "exiting" ? styles.modalDialogExit : ""]
          .filter(Boolean)
          .join(" ")}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onAnimationEnd={presence.onAnimationEnd}
        onClick={(e) => e.stopPropagation()}
      >
        <div className={styles.modalHeader}>
          <h2 id={titleId} className={styles.sectionTitle}>
            Adicionar disco ou pasta como biblioteca
          </h2>
          <Button className={styles.compactAction} onClick={onClose}>
            Fechar
          </Button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className={styles.modalForm}>
          {loadingDisks ? (
            <p className={styles.sectionSubtitle}>Detectando discos montados…</p>
          ) : disks.length === 0 ? (
            <p className={styles.sectionSubtitle}>
              Nenhum disco adicional detectado automaticamente. Escolha uma pasta personalizada.
            </p>
          ) : (
            <div className={styles.diskList} role="radiogroup" aria-label="Discos detectados">
              {disks.map((disk) => {
                const active = !useCustom && selectedMount === disk.mountPoint;
                const resolvedToHome = !disk.writable && Boolean(disk.suggestedPath);
                const requiresSubfolder = !disk.writable && !disk.suggestedPath;
                return (
                  <button
                    key={disk.mountPoint}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    className={`${styles.diskOption} ${active ? styles.diskOptionActive : ""}`}
                    onClick={() => handleSelectDisk(disk)}
                  >
                    <div className={styles.diskOptionTop}>
                      <strong>{disk.mountPoint}</strong>
                      <div className={styles.chipRow}>
                        <Tag tone="info">{diskKindLabel(disk.diskKind)}</Tag>
                        <Tag tone="neutral">{disk.filesystem}</Tag>
                        {resolvedToHome ? (
                          <Tag tone="success">Pasta pessoal resolvida</Tag>
                        ) : null}
                        {requiresSubfolder ? (
                          <Tag tone="warning">Requer subpasta</Tag>
                        ) : null}
                        {disk.existingLibraryPath ? (
                          <Tag tone="success">Biblioteca encontrada · adotar</Tag>
                        ) : null}
                        {disk.lowSpaceWarning ? <Tag tone="warning">Pouco espaço</Tag> : null}
                      </div>
                    </div>
                    <span className={styles.sectionSubtitle}>
                      {formatGb(disk.freeBytes)} livres de {formatGb(disk.totalBytes)} (
                      {disk.usedPct.toFixed(1)}% usado)
                      {requiresSubfolder
                        ? " · Raiz somente leitura — selecioná-lo abre o seletor de pasta personalizada."
                        : ""}
                      {!disk.supportsLinuxPrefixes ? " · Sem suporte POSIX para prefixos" : ""}
                    </span>
                    {resolvedToHome && disk.suggestedPath ? (
                      <span className={styles.resolvedPreview}>
                        ✓ Será criada em: <code>{disk.suggestedPath}/MemCardLibrary</code>
                      </span>
                    ) : null}
                    {disk.steamLibraryPaths.length > 0 ? (
                      <span className={styles.sectionSubtitle}>
                        SteamLibrary (somente leitura): {disk.steamLibraryPaths.join(", ")}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          )}

          <div className={styles.customPathBlock}>
            <label className={styles.checkboxLabel}>
              <input
                type="checkbox"
                checked={useCustom}
                onChange={(e) => setUseCustom(e.target.checked)}
              />
              <span>Usar pasta personalizada</span>
            </label>
            {useCustom ? (
              <div className={styles.customPathRow}>
                <input
                  type="text"
                  className={styles.textInput}
                  placeholder="/mnt/jogos"
                  aria-label="Pasta personalizada"
                  value={customPath}
                  onChange={(e) => setCustomPath(e.target.value)}
                />
                {onPickFolder ? (
                  <Button
                    className={styles.compactAction}
                    onClick={() =>
                      void onPickFolder()
                        .then((picked) => {
                          if (picked) setCustomPath(picked);
                        })
                        .catch((err) => {
                          setFormError(normalizeCommandError(err).message);
                        })
                    }
                  >
                    Escolher pasta…
                  </Button>
                ) : null}
              </div>
            ) : null}
          </div>

          {selectedDisk?.existingLibraryPath ? (
            <Callout tone="success">
              Já existe uma <code>MemCardLibrary</code> neste disco ({selectedDisk.existingLibraryPath}
              ). Ela será adotada preservando o <code>library_id</code> existente.
            </Callout>
          ) : null}

          {selectedDisk?.lowSpaceWarning ? (
            <Callout tone="warning">
              Atenção: este disco está quase cheio ({selectedDisk.usedPct.toFixed(1)}% usado).
              Considere usar outro disco com mais espaço livre.
            </Callout>
          ) : null}

          <div className={styles.fieldGroup}>
            <label className={styles.fieldLabel} htmlFor="library-label-input">
              Rótulo
            </label>
            <input
              id="library-label-input"
              type="text"
              className={styles.textInput}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="Ex.: HD 500GB"
            />
          </div>

          <fieldset className={styles.subdirsFieldset}>
            <legend className={styles.fieldLabel}>Subpastas em MemCardLibrary/</legend>
            <div className={styles.checkboxGrid}>
              <label className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={subdirs.pcGames}
                  onChange={(e) => setSubdirs((p) => ({ ...p, pcGames: e.target.checked }))}
                />
                <span>pc-games/ e heroic/ (jogos de PC)</span>
              </label>
              <label className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={subdirs.recomps}
                  onChange={(e) => setSubdirs((p) => ({ ...p, recomps: e.target.checked }))}
                />
                <span>recomps/ (Nativos / Recompilados — sem Proton)</span>
              </label>
              <label className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={subdirs.prefixes}
                  onChange={(e) => setSubdirs((p) => ({ ...p, prefixes: e.target.checked }))}
                />
                <span>prefixes/ (Prefixos Wine/Proton — só Windows)</span>
              </label>
              <label className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={subdirs.roms}
                  onChange={(e) => setSubdirs((p) => ({ ...p, roms: e.target.checked }))}
                />
                <span>roms/ (Emuladores)</span>
              </label>
              <label className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={subdirs.staging}
                  onChange={(e) => setSubdirs((p) => ({ ...p, staging: e.target.checked }))}
                />
                <span>staging/ (Área temporária PC sync)</span>
              </label>
            </div>
          </fieldset>

          {nonPosixSelected ? (
            <Callout tone="warning">
              Este disco usa <strong>{selectedDisk?.filesystem}</strong>, que não suporta symlinks e
              permissões POSIX necessários para Proton/Wine. Recomendamos manter{" "}
              <code>prefixes/</code> em uma partição ext4/btrfs/xfs.
              {subdirs.prefixes ? (
                <label className={styles.checkboxLabel} style={{ marginTop: 6 }}>
                  <input
                    type="checkbox"
                    checked={allowIncompatiblePrefixes}
                    onChange={(e) => setAllowIncompatiblePrefixes(e.target.checked)}
                  />
                  <span>Confirmo que desejo habilitar prefixos mesmo em {selectedDisk?.filesystem}.</span>
                </label>
              ) : null}
            </Callout>
          ) : null}

          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            <span>Definir como biblioteca padrão</span>
          </label>

          {formError ? <Callout tone="error">{formError}</Callout> : null}

          <div className={styles.inlineActions}>
            <Button type="submit" tone="accent" disabled={submitting || !targetParent || prefixBlocked}>
              {selectedDisk?.existingLibraryPath ? "Adotar biblioteca" : "Criar biblioteca"}
            </Button>
            <Button onClick={onClose}>Cancelar</Button>
          </div>
        </form>
      </div>
    </div>
  );
}
