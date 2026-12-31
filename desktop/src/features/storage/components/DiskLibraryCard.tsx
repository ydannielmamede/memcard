import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ActionMenu } from "../../../components/ui/ActionMenu";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { ConfirmDialog } from "../../../components/ui/ConfirmDialog";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { Tag } from "../../../components/ui/Tag";
import { pluralize } from "../../../services/formatters";
import type {
  DiskKind,
  LibraryStatus,
  StorageLibraryDto,
  StorageLibraryScanResultDto,
  StorageLibrarySubdirsDto,
  StorageLibraryUpdateInputDto,
  StoragePrefixProvisionResultDto,
} from "../../../services/types";
import styles from "../StoragePage.module.css";

function formatDiskBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  const gb = mb / 1024;
  if (gb < 1024) return `${gb.toFixed(1)} GB`;
  return `${(gb / 1024).toFixed(2)} TB`;
}

export function diskKindLabel(kind: DiskKind): string {
  switch (kind) {
    case "ssd":
      return "SSD";
    case "hdd":
      return "HDD";
    case "removable":
      return "Removível";
    default:
      return "Disco";
  }
}

function statusMeta(status: LibraryStatus): {
  label: string;
  tone: "success" | "neutral" | "warning";
} {
  switch (status) {
    case "online":
      return { label: "Online", tone: "success" };
    case "degraded":
      return { label: "Degradada", tone: "warning" };
    default:
      return { label: "Offline", tone: "neutral" };
  }
}

const SUBDIR_LABELS: Array<{ key: keyof StorageLibrarySubdirsDto; label: string }> = [
  { key: "pcGames", label: "PC e Heroic" },
  { key: "recomps", label: "Nativos / Recompilados" },
  { key: "prefixes", label: "Prefixos Proton" },
  { key: "roms", label: "ROMs" },
  { key: "staging", label: "Staging" },
];

type DiskLibraryCardProps = {
  library: StorageLibraryDto;
  busy: boolean;
  scanResult: StorageLibraryScanResultDto | null;
  prefixResult?: StoragePrefixProvisionResultDto | null;
  onSetDefault: (id: string) => void;
  onScan: (id: string) => void;
  onOpenDir: (id: string) => void;
  onUpdate: (input: StorageLibraryUpdateInputDto) => void;
  onRemove: (id: string) => void;
  onProvisionPrefix?: (id: string, gameName: string) => Promise<void> | void;
};

export function DiskLibraryCard({
  library,
  busy,
  scanResult,
  prefixResult,
  onSetDefault,
  onScan,
  onOpenDir,
  onUpdate,
  onRemove,
}: DiskLibraryCardProps) {
  const navigate = useNavigate();
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draftLabel, setDraftLabel] = useState(library.label);
  const [draftSubdirs, setDraftSubdirs] = useState<StorageLibrarySubdirsDto>(library.subdirs);
  const [allowIncompat, setAllowIncompat] = useState(false);

  const canManagePrefixes =
    library.status === "online" &&
    library.supportsLinuxPrefixes &&
    library.subdirs.prefixes;

  const st = statusMeta(library.status);
  const usedPct = library.usedPct ?? 0;
  const isCriticalSpace = usedPct >= 92;
  const isWarningSpace = !isCriticalSpace && (usedPct >= 80 || library.lowSpaceWarning);
  const activeChips = SUBDIR_LABELS.filter((item) => library.subdirs[item.key]);
  const needsPrefixAck =
    editing && draftSubdirs.prefixes && !library.supportsLinuxPrefixes && !allowIncompat;

  const handleSaveEdit = () => {
    const clean = draftLabel.trim();
    if (!clean || needsPrefixAck) return;
    onUpdate({
      id: library.id,
      label: clean,
      subdirs: draftSubdirs,
      allowIncompatiblePrefixes: !library.supportsLinuxPrefixes && draftSubdirs.prefixes ? allowIncompat : undefined,
    });
    setEditing(false);
  };

  return (
    <article className={styles.libraryCard} aria-label={`Biblioteca ${library.label}`}>
      <div className={styles.libraryHeader}>
        <div className={styles.libraryTitleGroup}>
          <div className={styles.libraryTitleRow}>
            <h3 className={styles.libraryTitle}>{library.label}</h3>
            {library.isDefault ? <Tag tone="selection">Padrão</Tag> : null}
            <StatusBadge
              tone={
                isCriticalSpace
                  ? "danger"
                  : isWarningSpace
                    ? "warning"
                    : st.tone === "success"
                      ? "success"
                      : st.tone === "warning"
                        ? "warning"
                        : "neutral"
              }
              label={
                isCriticalSpace
                  ? "Pouco espaço"
                  : isWarningSpace
                    ? "Quase cheio"
                    : library.status === "online"
                      ? "Ativo"
                      : st.label
              }
            />
          </div>
          <p className={styles.libraryPath}>
            {library.rootPath}
            {library.filesystem ? ` (${diskKindLabel(library.diskKind)} · ${library.filesystem})` : ""}
          </p>
          {library.mountPoint ? (
            <p className={styles.sectionSubtitle}>Ponto de montagem: {library.mountPoint}</p>
          ) : null}
        </div>

        <div className={styles.libraryActions}>
          <Button
            disabled={busy || library.status === "offline"}
            className={styles.compactAction}
            onClick={() => onScan(library.id)}
          >
            Escanear
          </Button>
          <Button
            disabled={busy || library.status === "offline"}
            className={styles.compactAction}
            onClick={() => onOpenDir(library.id)}
          >
            Abrir pasta
          </Button>
          <ActionMenu
            ariaLabel={`Mais ações para ${library.label}`}
            items={[
              ...(!library.isDefault
                ? [
                    {
                      id: "default",
                      label: "Definir como padrão",
                      disabled: busy,
                      onSelect: () => onSetDefault(library.id),
                    },
                  ]
                : []),
              ...(canManagePrefixes
                ? [
                    {
                      id: "prefixes",
                      label: "Gerenciar ambientes",
                      onSelect: () =>
                        navigate(`/pc-sync?tab=prefixes&library=${encodeURIComponent(library.id)}`),
                    },
                  ]
                : []),
              {
                id: "edit",
                label: editing ? "Cancelar edição" : "Editar disco",
                disabled: busy,
                onSelect: () => {
                  setDraftLabel(library.label);
                  setDraftSubdirs(library.subdirs);
                  setAllowIncompat(false);
                  setEditing((prev) => !prev);
                },
              },
              {
                id: "remove",
                label: "Desvincular disco…",
                danger: true,
                dividerBefore: true,
                disabled: busy,
                description: "Não apaga arquivos do disco",
                onSelect: () => setConfirmRemove(true),
              },
            ]}
          />
        </div>
      </div>

      {library.totalBytes !== null && library.freeBytes !== null ? (
        <div className={styles.meterSection}>
          <div className={styles.meterMeta}>
            <span>
              {formatDiskBytes(library.freeBytes)} livres de {formatDiskBytes(library.totalBytes)}
            </span>
            <span
              className={
                isCriticalSpace
                  ? styles.criticalSpaceText
                  : isWarningSpace
                    ? styles.lowSpaceText
                    : undefined
              }
            >
              {usedPct.toFixed(1)}% usado
            </span>
          </div>
          <div
            className={styles.meterTrack}
            role="meter"
            aria-label={`Uso de espaço em ${library.label}`}
            aria-valuenow={Math.round(usedPct)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className={
                isCriticalSpace
                  ? styles.meterFillDanger
                  : isWarningSpace
                    ? styles.meterFillWarning
                    : styles.meterFill
              }
              style={{ width: `${Math.min(100, Math.max(0, usedPct))}%` }}
            />
          </div>
        </div>
      ) : null}

      {isCriticalSpace || isWarningSpace ? (
        <Callout tone={isCriticalSpace ? "error" : "warning"}>
          {isCriticalSpace
            ? "Pouco espaço livre neste disco. Libere espaço antes de instalar jogos ou criar backups aqui."
            : "Este disco está ficando cheio. Considere mover jogos grandes para outro disco."}
        </Callout>
      ) : null}

      {library.diskKind === "hdd" && library.status === "online" ? (
        <p className={styles.sectionSubtitle}>
          Dica: HDD mecânico é ótimo para arquivo, ROMs e jogos leves; priorize jogos Windows pesados em SSD.
        </p>
      ) : null}

      <p className={styles.contentLabels} aria-label="Subpastas habilitadas">
        {activeChips.length > 0
          ? `Conteúdo: ${activeChips.map((chip) => chip.label).join("  ·  ")}`
          : "Nenhuma subpasta habilitada."}
      </p>

      {library.isDefault && library.subdirs.pcGames && library.status === "online" ? (
        <p className={styles.libraryPath}>
          Pasta do Heroic <code>{library.rootPath}/heroic/</code>
        </p>
      ) : null}

      {library.issues.length > 0 ? (
        <Callout tone={library.status === "offline" ? "info" : "warning"}>
          <ul className={styles.issuesList}>
            {library.issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </Callout>
      ) : null}

      {scanResult ? (
        <Callout tone="info">
          Scan rápido ({scanResult.durationMs} ms): {pluralize(scanResult.pcGamesFound.length, "jogo Windows", "jogos Windows")} ·{" "}
          {pluralize(scanResult.heroicGamesFound.length, "pasta do Heroic", "pastas do Heroic")} ·{" "}
          {pluralize(scanResult.recompsFound.length, "nativo/recompilado", "nativos/recompilados")} ·{" "}
          {pluralize(scanResult.prefixesFound.length, "ambiente", "ambientes")} ·{" "}
          {pluralize(scanResult.romFoldersFound.length, "pasta de ROM", "pastas de ROM")}.
        </Callout>
      ) : null}

      {prefixResult ? (
        <Callout tone="success">
          Prefixo isolado {prefixResult.created ? "criado" : "existente"}:{" "}
          <code>WINEPREFIX={prefixResult.pfxPath}</code>
        </Callout>
      ) : null}

      {editing ? (
        <div className={styles.inlineBox}>
          <label className={styles.fieldGroup}>
            <span className={styles.fieldLabel}>Rótulo da biblioteca</span>
            <input
              type="text"
              className={styles.textInput}
              value={draftLabel}
              onChange={(e) => setDraftLabel(e.target.value)}
            />
          </label>
          <div className={styles.checkboxGrid}>
            {SUBDIR_LABELS.map((item) => (
              <label key={item.key} className={styles.checkboxLabel}>
                <input
                  type="checkbox"
                  checked={draftSubdirs[item.key]}
                  onChange={(e) =>
                    setDraftSubdirs((prev) => ({ ...prev, [item.key]: e.target.checked }))
                  }
                />
                <span>{item.label}</span>
              </label>
            ))}
          </div>
          {draftSubdirs.prefixes && !library.supportsLinuxPrefixes ? (
            <Callout tone="warning">
              O filesystem {library.filesystem ?? "atual"} não suporta symlinks/permissões POSIX
              necessários para Proton/Wine.
              <label className={styles.checkboxLabel} style={{ marginTop: 6 }}>
                <input
                  type="checkbox"
                  checked={allowIncompat}
                  onChange={(e) => setAllowIncompat(e.target.checked)}
                />
                <span>Entendo o risco e desejo habilitar prefixos mesmo assim.</span>
              </label>
            </Callout>
          ) : null}
          <div className={styles.inlineActions}>
            <Button
              tone="accent"
              className={styles.compactAction}
              disabled={!draftLabel.trim() || needsPrefixAck}
              onClick={handleSaveEdit}
            >
              Salvar alterações
            </Button>
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={confirmRemove}
        title={`Desvincular ${library.label}?`}
        description="Remove apenas o registro deste disco no MemCard e das pastas monitoradas."
        consequence="Nenhum arquivo será apagado do disco."
        confirmLabel="Desvincular disco"
        tone="danger"
        busy={busy}
        onCancel={() => setConfirmRemove(false)}
        onConfirm={() => {
          setConfirmRemove(false);
          onRemove(library.id);
        }}
      />
    </article>
  );
}
