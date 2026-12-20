import { Fragment, useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { Button } from "../../components/ui/Button";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { StoragePruneResultDto, StorageSnapshotDto } from "../../services/types";
import { RetentionPanel } from "./components/RetentionPanel";
import { SpaceTypesPanel } from "./components/SpaceTypesPanel";
import { TaskQueuePanel } from "./components/TaskQueuePanel";
import styles from "./StoragePage.module.css";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

/**
 * Armazenamento e tarefas. Frame Figma: 2:628.
 */
export function StoragePage(_props: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const [data, setData] = useState<StorageSnapshotDto | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [pruneResult, setPruneResult] = useState<StoragePruneResultDto | null>(null);
  const [confirmText, setConfirmText] = useState("");
  const [showApply, setShowApply] = useState(false);

  const loadStorage = useCallback(async () => {
    if (!backend.isTauri) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.getStorage();
      setData(res);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) void loadStorage();
  }, [backend.isTauri, loadStorage]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="DADOS DO SERVIDOR"
          title="Armazenamento e tarefas"
          subtitle="Acompanhe a fila e simule políticas de retenção antes de aplicá-las."
        />
        <div className={styles.content}>
          <TaskQueuePanel />
          <RetentionPanel onOpenDialog={openDialog} />
          <SpaceTypesPanel />
        </div>
      </>
    );
  }

  const canWrite = !backend.isReadOnlySession;

  const handlePrune = async (dryRun: boolean) => {
    setErrorMsg(null);
    try {
      const res = await tauriClient.pruneStorage(dryRun, dryRun ? undefined : confirmText.trim());
      setPruneResult(res);
      if (!dryRun) {
        setShowApply(false);
        setConfirmText("");
        await loadStorage();
      }
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="DADOS DO SERVIDOR"
        title="Armazenamento e tarefas"
        subtitle="Uso real, fila do worker e simulação/aplicação de retenção no servidor."
      />
      <div className={styles.content}>
        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(data?.fromCache)}
          fetchedAt={data?.fetchedAt ?? null}
          onRefresh={() => void loadStorage()}
        />

        {data ? (
          <>
            <Panel>
              <div className={styles.sectionHeader}>
                <h2 className={styles.sectionTitle}>Fila de tarefas</h2>
                <p className={styles.sectionSubtitle}>
                  Scanner worker: {data.scannerAlive ? "ativo" : "inativo"} · {data.jobs.length}{" "}
                  tarefa(s) recente(s)
                </p>
              </div>
              {data.jobs.length === 0 ? (
                <p className={styles.sectionSubtitle}>Nenhuma tarefa registrada recentemente.</p>
              ) : (
                <div className={styles.table} role="table" aria-label="Fila de tarefas">
                  <div className={styles.tableHeader} role="row">
                    <span className={styles.cell} role="columnheader">TAREFA</span>
                    <span className={styles.cell} role="columnheader">ESTADO</span>
                    <span className={styles.cell} role="columnheader">DETALHE</span>
                  </div>
                  {data.jobs.map((job) => (
                    <Fragment key={job.id}>
                      <div className={styles.divider} aria-hidden="true" />
                      <div className={styles.tableRow} role="row">
                        <span className={styles.cell} role="cell">{job.label}</span>
                        <span className={styles.cell} role="cell">
                          {job.status}
                          {job.progressPct !== null ? ` (${job.progressPct}%)` : ""}
                        </span>
                        <span className={styles.cell} role="cell">
                          {job.errorMessage || job.resultSummary || job.progressMessage || "—"}
                        </span>
                      </div>
                    </Fragment>
                  ))}
                </div>
              )}
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Retenção e limpeza</h2>
              <p className={styles.sectionSubtitle}>
                Simule antes de aplicar; versões fixadas e conflitos abertos nunca são removidos.
              </p>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 12 }}>
                <Button disabled={!canWrite} onClick={() => void handlePrune(true)}>
                  Simular retenção (dry-run)
                </Button>
                <Button
                  tone="accent"
                  disabled={!canWrite}
                  onClick={() => setShowApply((v) => !v)}
                >
                  Aplicar retenção…
                </Button>
              </div>
              {showApply ? (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
                  <input
                    type="text"
                    placeholder="CONFIRMAR"
                    value={confirmText}
                    onChange={(e) => setConfirmText(e.target.value)}
                    style={{
                      padding: "6px 10px",
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "var(--bg)",
                      color: "var(--text)",
                    }}
                  />
                  <Button
                    tone="accent"
                    disabled={confirmText.trim().toUpperCase() !== "CONFIRMAR"}
                    onClick={() => void handlePrune(false)}
                  >
                    Confirmar limpeza
                  </Button>
                </div>
              ) : null}
              {pruneResult ? (
                <p role="status" style={{ marginTop: 10, fontSize: 13 }}>
                  <Tag tone={pruneResult.dryRun ? "neutral" : "success"}>
                    {pruneResult.dryRun ? "Simulação" : "Aplicado"}
                  </Tag>{" "}
                  {pruneResult.versionsPruned} versão(ões) · {pruneResult.snapshotsRemoved}{" "}
                  snapshot(s) · {formatBytes(pruneResult.bytesReclaimed)} liberados.
                </p>
              ) : null}
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Uso por categoria</h2>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                  gap: 12,
                  marginTop: 12,
                }}
              >
                <div>
                  <div className={styles.sectionSubtitle}>Saves ativos</div>
                  <strong>
                    {formatBytes(data.saves.bytes)} ({data.saves.files} arq.)
                  </strong>
                </div>
                <div>
                  <div className={styles.sectionSubtitle}>Snapshots</div>
                  <strong>
                    {formatBytes(data.snapshots.bytes)} ({data.snapshots.files} arq.)
                  </strong>
                </div>
                <div>
                  <div className={styles.sectionSubtitle}>Mídia</div>
                  <strong>
                    {formatBytes(data.media.bytes)} ({data.media.files} arq.)
                  </strong>
                </div>
                <div>
                  <div className={styles.sectionSubtitle}>Banco SQLite</div>
                  <strong>{formatBytes(data.dbBytes)}</strong>
                </div>
              </div>
            </Panel>
          </>
        ) : null}
      </div>
    </>
  );
}
