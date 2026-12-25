import { Fragment, useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { Tag } from "../../components/ui/Tag";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { StoragePruneResultDto, StorageSnapshotDto } from "../../services/types";
import { LocalLibrariesPanel } from "./components/LocalLibrariesPanel";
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

type StorageTab = "disks" | "tasks";

/** Armazenamento — Figma frames `3:353` (Discos locais) e `11:58` (Tarefas e limpeza). */
export function StoragePage(_props: { variant?: string }) {
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const [activeTab, setActiveTab] = useState<StorageTab>("disks");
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
          eyebrow="SISTEMA"
          title="Armazenamento"
          subtitle="Acompanhe tarefas e libere espaço removendo versões antigas com segurança."
        />
        <div className={styles.content}>
          <LocalLibrariesPanel isTauri={false} />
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
      if (dryRun) {
        toast.info(`Simulação: ${res.versionsPruned} versão(ões) seriam removidas.`);
      } else {
        setShowApply(false);
        setConfirmText("");
        toast.success(`Limpeza concluída: ${formatBytes(res.bytesReclaimed)} liberados!`);
        await loadStorage();
      }
    } catch (err) {
      const normalized = normalizeCommandError(err);
      setErrorMsg(normalized.message);
      toast.error(normalized.message);
      const dialogId = mapErrorCodeToDialogId(normalized.code);
      if (dialogId) openDialog(dialogId);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="SISTEMA"
        title="Armazenamento"
        subtitle="Veja quanto espaço seus saves ocupam, acompanhe tarefas e limpe versões antigas."
      />
      <div className={styles.content}>
        <SegmentedControl<StorageTab>
          ariaLabel="Seções de armazenamento"
          value={activeTab}
          onChange={setActiveTab}
          options={[
            { value: "disks", label: "Discos locais" },
            { value: "tasks", label: "Tarefas e limpeza" },
          ]}
        />

        {activeTab === "disks" ? (
          <LocalLibrariesPanel isTauri />
        ) : (
          <>
            <DataStateBanner
              loading={loading}
              error={errorMsg}
              fromCache={Boolean(data?.fromCache)}
              fetchedAt={data?.fetchedAt ?? null}
              onRefresh={() => void loadStorage()}
            />

            {data ? (
              <>
                <div className={styles.twoColGrid}>
                  <Panel>
                    <h2 className={styles.sectionTitle}>Uso por categoria</h2>
                    <div className={styles.categoryGrid}>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Saves ativos</div>
                        <strong>
                          {formatBytes(data.saves.bytes)} ({data.saves.files} arq.)
                        </strong>
                      </div>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Snapshots</div>
                        <strong>
                          {formatBytes(data.snapshots.bytes)} ({data.snapshots.files} arq.)
                        </strong>
                      </div>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Mídia</div>
                        <strong>
                          {formatBytes(data.media.bytes)} ({data.media.files} arq.)
                        </strong>
                      </div>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Banco SQLite</div>
                        <strong>{formatBytes(data.dbBytes)}</strong>
                      </div>
                    </div>
                  </Panel>

                  <Panel>
                    <h2 className={styles.sectionTitle}>Saúde de backup e integridade</h2>
                    <div className={styles.categoryGrid}>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Último backup externo</div>
                        <div>
                          <Tag
                            dot
                            tone={
                              String(data.backupStatus?.status ?? "") === "ok" ? "success" : "neutral"
                            }
                          >
                            {String(data.backupStatus?.status ?? "não configurado")}
                          </Tag>
                        </div>
                        {data.backupStatus?.finished_at ? (
                          <div className={styles.sectionSubtitle}>
                            {String(data.backupStatus.finished_at)}
                          </div>
                        ) : null}
                      </div>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Verificação de snapshots</div>
                        <div>
                          <Tag
                            dot
                            tone={
                              String(data.snapshotVerifyStatus?.status ?? "") === "ok"
                                ? "success"
                                : "neutral"
                            }
                          >
                            {String(data.snapshotVerifyStatus?.status ?? "pendente")}
                          </Tag>
                        </div>
                        {data.snapshotVerifyStatus?.finished_at ? (
                          <div className={styles.sectionSubtitle}>
                            {String(data.snapshotVerifyStatus.finished_at)}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </Panel>
                </div>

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
                  <h2 className={styles.sectionTitle}>Limpar versões antigas</h2>
                  <p className={styles.sectionSubtitle}>
                    Simule antes de aplicar; versões fixadas e conflitos abertos nunca são removidos.
                  </p>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 6 }}>
                    <Button disabled={!canWrite} onClick={() => void handlePrune(true)}>
                      Simular limpeza
                    </Button>
                    <Button
                      tone="accent"
                      disabled={!canWrite}
                      onClick={() => setShowApply((v) => !v)}
                    >
                      Limpar versões antigas…
                    </Button>
                  </div>
                  {showApply ? (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 6 }}>
                      <input
                        type="text"
                        placeholder="CONFIRMAR"
                        value={confirmText}
                        onChange={(e) => setConfirmText(e.target.value)}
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
                    <div style={{ marginTop: 6 }}>
                      <Callout tone={pruneResult.dryRun ? "info" : "success"}>
                        <Tag tone={pruneResult.dryRun ? "info" : "success"}>
                          {pruneResult.dryRun ? "Simulação" : "Aplicado"}
                        </Tag>{" "}
                        {pruneResult.versionsPruned} versão(ões) · {pruneResult.snapshotsRemoved}{" "}
                        snapshot(s) · {formatBytes(pruneResult.bytesReclaimed)} liberados.
                      </Callout>
                    </div>
                  ) : null}
                </Panel>
              </>
            ) : null}
          </>
        )}
      </div>
    </>
  );
}
