import { useState } from "react";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { Tag } from "../../../components/ui/Tag";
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
  { key: "pcGames", label: "Windows (Proton)" },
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
  onProvisionPrefix,
}: DiskLibraryCardProps) {
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draftLabel, setDraftLabel] = useState(library.label);
  const [draftSubdirs, setDraftSubdirs] = useState<StorageLibrarySubdirsDto>(library.subdirs);
  const [allowIncompat, setAllowIncompat] = useState(false);
  const [showPrefixForm, setShowPrefixForm] = useState(false);
  const [prefixGameName, setPrefixGameName] = useState("");

  const canProvisionPrefix =
    Boolean(onProvisionPrefix) &&
    library.status === "online" &&
    library.supportsLinuxPrefixes &&
    library.subdirs.prefixes;

  const st = statusMeta(library.status);
  const usedPct = library.usedPct ?? 0;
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
            <Tag tone="info">{diskKindLabel(library.diskKind)}</Tag>
            {library.filesystem ? <Tag tone="neutral">{library.filesystem}</Tag> : null}
            <Tag tone={st.tone}>{st.label}</Tag>
          </div>
          <p className={styles.libraryPath}>{library.rootPath}</p>
          {library.mountPoint ? (
            <p className={styles.sectionSubtitle}>Ponto de montagem: {library.mountPoint}</p>
          ) : null}
        </div>

        <div className={styles.libraryActions}>
          {!library.isDefault ? (
            <Button
              disabled={busy}
              className={styles.compactAction}
              onClick={() => onSetDefault(library.id)}
            >
              Definir padrão
            </Button>
          ) : null}
          <Button
            disabled={busy || library.status === "offline"}
            className={styles.compactAction}
            onClick={() => onScan(library.id)}
          >
            Escanear biblioteca
          </Button>
          <Button
            disabled={busy || library.status === "offline"}
            className={styles.compactAction}
            onClick={() => onOpenDir(library.id)}
          >
            Abrir pasta
          </Button>
          {canProvisionPrefix ? (
            <Button
              disabled={busy}
              className={styles.compactAction}
              onClick={() => {
                setShowPrefixForm((prev) => !prev);
                setPrefixGameName("");
              }}
            >
              {showPrefixForm ? "Fechar prefixo" : "Criar prefixo"}
            </Button>
          ) : null}
          <Button
            disabled={busy}
            className={styles.compactAction}
            onClick={() => {
              setDraftLabel(library.label);
              setDraftSubdirs(library.subdirs);
              setAllowIncompat(false);
              setEditing((prev) => !prev);
            }}
          >
            {editing ? "Cancelar edição" : "Editar"}
          </Button>
          <Button
            tone="danger"
            disabled={busy}
            className={styles.compactAction}
            onClick={() => setConfirmRemove((prev) => !prev)}
          >
            Desvincular
          </Button>
        </div>
      </div>

      {library.totalBytes !== null && library.freeBytes !== null ? (
        <div className={styles.meterSection}>
          <div className={styles.meterMeta}>
            <span>
              {formatDiskBytes(library.freeBytes)} livres de {formatDiskBytes(library.totalBytes)}
            </span>
            <span className={library.lowSpaceWarning ? styles.lowSpaceText : undefined}>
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
                library.lowSpaceWarning ? styles.meterFillWarning : styles.meterFill
              }
              style={{ width: `${Math.min(100, Math.max(0, usedPct))}%` }}
            />
          </div>
        </div>
      ) : null}

      {library.lowSpaceWarning ? (
        <Callout tone="warning">
          Pouco espaço livre neste disco. Evite usar <code>staging/</code> ou instalar jogos
          pesados aqui.
        </Callout>
      ) : null}

      {library.diskKind === "hdd" && library.status === "online" ? (
        <p className={styles.sectionSubtitle}>
          Dica: HDD mecânico é ótimo para arquivo, ROMs e nativos/recompilados leves; priorize jogos
          Windows (Proton) com streaming pesado em SSD.
        </p>
      ) : null}

      <div className={styles.chipRow} aria-label="Subpastas habilitadas">
        {activeChips.length > 0 ? (
          activeChips.map((chip) => (
            <Tag key={chip.key} tone="panel">
              {chip.label}
            </Tag>
          ))
        ) : (
          <span className={styles.sectionSubtitle}>Nenhuma subpasta habilitada.</span>
        )}
      </div>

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
          Scan rápido ({scanResult.durationMs} ms): {scanResult.pcGamesFound.length} Windows (Proton) ·{" "}
          {scanResult.recompsFound.length} nativo(s)/recompilado(s) · {scanResult.prefixesFound.length}{" "}
          prefixo(s) · {scanResult.romFoldersFound.length} pasta(s) ROM.
        </Callout>
      ) : null}

      {prefixResult ? (
        <Callout tone="success">
          Prefixo isolado {prefixResult.created ? "criado" : "existente"}:{" "}
          <code>WINEPREFIX={prefixResult.pfxPath}</code>
        </Callout>
      ) : null}

      {showPrefixForm && onProvisionPrefix ? (
        <form
          className={styles.inlineBox}
          onSubmit={(e) => {
            e.preventDefault();
            const clean = prefixGameName.trim();
            if (!clean) return;
            void Promise.resolve(onProvisionPrefix(library.id, clean)).then(() => {
              setShowPrefixForm(false);
              setPrefixGameName("");
            });
          }}
        >
          <label className={styles.fieldGroup}>
            <span className={styles.fieldLabel}>Nome do jogo Windows (Proton) para o prefixo isolado</span>
            <input
              type="text"
              className={styles.textInput}
              placeholder="Ex.: Hades II"
              value={prefixGameName}
              onChange={(e) => setPrefixGameName(e.target.value)}
            />
          </label>
          <div className={styles.inlineActions}>
            <Button
              type="submit"
              tone="accent"
              className={styles.compactAction}
              disabled={busy || !prefixGameName.trim()}
            >
              Provisionar prefixo
            </Button>
          </div>
        </form>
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

      {confirmRemove ? (
        <div className={styles.inlineBox} role="alert">
          <p className={styles.sectionSubtitle}>
            Desvincular <strong>{library.label}</strong> remove apenas o registro do MemCard e das
            raízes autorizadas. <strong>Nenhum arquivo será apagado do disco.</strong>
          </p>
          <div className={styles.inlineActions}>
            <Button
              tone="danger"
              className={styles.compactAction}
              onClick={() => {
                setConfirmRemove(false);
                onRemove(library.id);
              }}
            >
              Confirmar desvinculação
            </Button>
            <Button className={styles.compactAction} onClick={() => setConfirmRemove(false)}>
              Cancelar
            </Button>
          </div>
        </div>
      ) : null}
    </article>
  );
}
