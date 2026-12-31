import { useCallback, useEffect, useState } from "react";
import { useOptionalToast } from "../../../app/providers/Toast";
import { Button } from "../../../components/ui/Button";
import { Callout } from "../../../components/ui/Callout";
import { Panel } from "../../../components/ui/Panel";
import { pluralize } from "../../../services/formatters";
import { normalizeCommandError, tauriClient } from "../../../services/tauriClient";
import type {
  StorageLibraryCreateInputDto,
  StorageLibraryDto,
  StorageLibraryScanResultDto,
  StorageLibrarySyncResultDto,
  StorageLibraryUpdateInputDto,
  StoragePrefixProvisionResultDto,
  SystemDiskDto,
} from "../../../services/types";
import { MOCK_STORAGE_LIBRARIES, MOCK_SYSTEM_DISKS } from "../mocks/storageData";
import { AddLibraryDialog } from "./AddLibraryDialog";
import { DiskLibraryCard } from "./DiskLibraryCard";
import { LegacyMigrationPanel } from "./LegacyMigrationPanel";
import styles from "../StoragePage.module.css";

type LocalLibrariesPanelProps = {
  isTauri: boolean;
};

export function LocalLibrariesPanel({ isTauri }: LocalLibrariesPanelProps) {
  const toast = useOptionalToast();
  const [libraries, setLibraries] = useState<StorageLibraryDto[]>(() =>
    isTauri ? [] : MOCK_STORAGE_LIBRARIES,
  );
  const [disks, setDisks] = useState<SystemDiskDto[]>(() =>
    isTauri ? [] : MOCK_SYSTEM_DISKS,
  );
  const [loading, setLoading] = useState(false);
  const [loadingDisks, setLoadingDisks] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [syncResult, setSyncResult] = useState<StorageLibrarySyncResultDto | null>(null);
  const [scanByLib, setScanByLib] = useState<Record<string, StorageLibraryScanResultDto>>({});
  const [prefixByLib, setPrefixByLib] = useState<Record<string, StoragePrefixProvisionResultDto>>({});

  const loadLibraries = useCallback(async () => {
    if (!isTauri) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const list = await tauriClient.listStorageLibraries();
      setLibraries(Array.isArray(list) ? list : []);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [isTauri]);

  useEffect(() => {
    if (isTauri) void loadLibraries();
  }, [isTauri, loadLibraries]);

  const handleOpenAddDialog = async () => {
    setDialogOpen(true);
    if (!isTauri) return;
    setLoadingDisks(true);
    try {
      const detected = await tauriClient.listSystemDisks();
      setDisks(Array.isArray(detected) ? detected : []);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoadingDisks(false);
    }
  };

  const handleAddLibrary = async (input: StorageLibraryCreateInputDto) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        await tauriClient.addStorageLibrary(input);
        await loadLibraries();
        toast.success("Biblioteca adicionada e raízes sincronizadas.");
      } else {
        const matched = disks.find((d) => d.mountPoint === input.parentPath);
        const created: StorageLibraryDto = {
          id: `mock-${Date.now()}`,
          label: input.label || matched?.label || "Nova Biblioteca",
          rootPath: `${input.parentPath.replace(/\/+$/, "")}/MemCardLibrary`,
          mountPoint: input.parentPath,
          filesystem: matched?.filesystem ?? "ext4",
          diskKind: matched?.diskKind ?? "unknown",
          status: "online",
          isDefault: Boolean(input.isDefault),
          subdirs: input.subdirs,
          totalBytes: matched?.totalBytes ?? null,
          freeBytes: matched?.freeBytes ?? null,
          usedPct: matched?.usedPct ?? null,
          supportsLinuxPrefixes: matched?.supportsLinuxPrefixes ?? true,
          lowSpaceWarning: matched?.lowSpaceWarning ?? false,
          issues: [],
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          lastScannedAt: null,
        };
        setLibraries((prev) => {
          const base = created.isDefault ? prev.map((l) => ({ ...l, isDefault: false })) : prev;
          return [...base, created];
        });
      }
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateLibrary = async (input: StorageLibraryUpdateInputDto) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        await tauriClient.updateStorageLibrary(input);
        await loadLibraries();
        toast.success("Biblioteca atualizada.");
      } else {
        setLibraries((prev) =>
          prev.map((l) =>
            l.id === input.id ? { ...l, label: input.label, subdirs: input.subdirs } : l,
          ),
        );
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveLibrary = async (id: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        await tauriClient.removeStorageLibrary(id);
        await loadLibraries();
        toast.success("Biblioteca desvinculada. Nenhum arquivo foi apagado do disco.");
      } else {
        setLibraries((prev) => prev.filter((l) => l.id !== id));
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleSetDefault = async (id: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        await tauriClient.setDefaultStorageLibrary(id);
        await loadLibraries();
        toast.success("Biblioteca padrão atualizada.");
      } else {
        setLibraries((prev) => prev.map((l) => ({ ...l, isDefault: l.id === id })));
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleSyncAgents = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        const res = await tauriClient.syncStorageAgentRoots();
        setSyncResult(res);
        toast.success("Raízes sincronizadas com os agentes locais.");
      } else {
        setSyncResult({
          ludusaviUpdated: true,
          ludusaviRootsAdded: 2,
          switchSyncUpdated: true,
          pcSyncStagingUpdated: false,
          warnings: [],
        });
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleScanLibrary = async (id: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        const res = await tauriClient.scanStorageLibrary(id);
        setScanByLib((prev) => ({ ...prev, [id]: res }));
        toast.info("Scan rápido nível-1 concluído.");
      } else {
        setScanByLib((prev) => ({
          ...prev,
          [id]: {
            libraryId: id,
            pcGamesFound: ["Hades II", "Megabonk"],
            heroicGamesFound: ["Example"],
            recompsFound: ["TotK Recomp"],
            prefixesFound: ["hades-ii"],
            romFoldersFound: ["snes"],
            durationMs: 4,
            scannedAt: new Date().toISOString(),
          },
        }));
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleOpenDir = async (id: string) => {
    if (!isTauri) return;
    try {
      await tauriClient.openStorageLibraryDir(id);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    }
  };

  const handleProvisionPrefix = async (id: string, gameName: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (isTauri) {
        const res = await tauriClient.provisionStoragePrefix(id, gameName);
        setPrefixByLib((prev) => ({ ...prev, [id]: res }));
        toast.success(`Prefixo ${res.created ? "criado" : "encontrado"} em ${res.pfxPath}`);
      } else {
        const target = libraries.find((l) => l.id === id);
        const slug = gameName
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "") || "game";
        const base = `${target?.rootPath ?? "/home/MemCardLibrary"}/prefixes/${slug}`;
        setPrefixByLib((prev) => ({
          ...prev,
          [id]: {
            libraryId: id,
            gameName,
            slug,
            prefixPath: base,
            pfxPath: `${base}/pfx`,
            created: true,
            ludusaviUpdated: true,
            warnings: [],
          },
        }));
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const onlineCount = libraries.filter((l) => l.status === "online").length;
  const offlineCount = libraries.filter((l) => l.status === "offline").length;
  const degradedCount = libraries.filter((l) => l.status === "degraded").length;
  const defaultLibrary = libraries.find((l) => l.isDefault) ?? libraries[0] ?? null;

  return (
    <Panel>
      <div className={styles.librariesTopBar}>
        <div className={styles.sectionHeader}>
          <h2 className={styles.sectionTitle}>Bibliotecas Locais (Discos)</h2>
          <p className={styles.sectionSubtitle}>
            {onlineCount} online · {offlineCount} offline
            {degradedCount > 0 ? ` · ${pluralize(degradedCount, "degradada", "degradadas")}` : ""} · Descoberta sob demanda
          </p>
        </div>

        <div className={styles.libraryActions}>
          <Button
            className={styles.compactAction}
            disabled={busy || loading}
            onClick={() => void handleSyncAgents()}
          >
            Sincronizar raízes com agentes
          </Button>
          <Button
            tone="accent"
            className={styles.compactAction}
            disabled={busy}
            onClick={() => void handleOpenAddDialog()}
          >
            + Adicionar disco
          </Button>
        </div>
      </div>

      {errorMsg ? <Callout tone="error">{errorMsg}</Callout> : null}

      {syncResult ? (
        <Callout tone={syncResult.warnings.length > 0 ? "warning" : "success"}>
          Ludusavi: {syncResult.ludusaviUpdated ? pluralize(syncResult.ludusaviRootsAdded, "raiz adicionada", "raízes adicionadas") : "já sincronizado"} ·{" "}
          Nativos / Recompilados: {syncResult.switchSyncUpdated ? "atualizado" : "sem mudanças"} ·{" "}
          Windows (Proton) staging: {syncResult.pcSyncStagingUpdated ? "atualizado" : "sem mudanças"}.
          {syncResult.warnings.length > 0 ? (
            <ul className={styles.issuesList}>
              {syncResult.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : null}
        </Callout>
      ) : null}

      {loading ? (
        <p className={styles.sectionSubtitle}>Carregando bibliotecas locais…</p>
      ) : libraries.length === 0 ? (
        <div className={styles.emptyLibraries}>
          <p className={styles.sectionSubtitle}>
            Nenhuma biblioteca cadastrada. Adicione um disco para criar a estrutura padronizada{" "}
            <code>MemCardLibrary/</code> e evitar varreduras globais.
          </p>
          <Button tone="accent" onClick={() => void handleOpenAddDialog()}>
            + Adicionar primeiro disco
          </Button>
        </div>
      ) : (
        <div className={styles.librariesGrid}>
          {libraries.map((lib) => (
            <DiskLibraryCard
              key={lib.id}
              library={lib}
              busy={busy}
              scanResult={scanByLib[lib.id] ?? null}
              prefixResult={prefixByLib[lib.id] ?? null}
              onSetDefault={(id) => void handleSetDefault(id)}
              onScan={(id) => void handleScanLibrary(id)}
              onOpenDir={(id) => void handleOpenDir(id)}
              onUpdate={(input) => void handleUpdateLibrary(input)}
              onRemove={(id) => void handleRemoveLibrary(id)}
              onProvisionPrefix={(id, gameName) => handleProvisionPrefix(id, gameName)}
            />
          ))}
        </div>
      )}

      <LegacyMigrationPanel isTauri={isTauri} defaultLibrary={defaultLibrary} />

      <AddLibraryDialog
        open={dialogOpen}
        disks={disks}
        loadingDisks={loadingDisks}
        submitting={busy}
        onClose={() => setDialogOpen(false)}
        onSubmit={handleAddLibrary}
        onPickFolder={isTauri ? () => tauriClient.pickLocalDirectory() : undefined}
      />
    </Panel>
  );
}
