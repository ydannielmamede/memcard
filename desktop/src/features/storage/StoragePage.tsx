import { Fragment, useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { Collapsible } from "../../components/ui/Collapsible";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import { formatCleanBytes, formatDateTime, pluralize } from "../../services/formatters";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { BackgroundJobDto, StoragePruneResultDto, StorageSnapshotDto } from "../../services/types";
import { LocalLibrariesPanel } from "./components/LocalLibrariesPanel";
import { RetentionPanel } from "./components/RetentionPanel";
import { SpaceTypesPanel } from "./components/SpaceTypesPanel";
import { TaskQueuePanel } from "./components/TaskQueuePanel";
import styles from "./StoragePage.module.css";

function formatBytes(bytes: number): string {
  return formatCleanBytes(bytes);
}

function isNoOpScanJob(job: BackgroundJobDto): boolean {
  const label = `${job.jobType} ${job.label}`.toLowerCase();
  const status = job.status.toLowerCase();
  const summary = `${job.resultSummary} ${job.progressMessage}`.toLowerCase();
  const isScan = label.includes("scan") || label.includes("varredura");
  const isDone = status === "done" || status === "completed" || status === "ok" || status === "succeeded";
  const hasError = Boolean(job.errorMessage?.trim());
  if (!isScan || !isDone || hasError) return false;
  if (!summary.trim()) return true;
  return (
    summary.includes("sem nov") ||
    summary.includes("nenhum") ||
    summary.includes("0 nov") ||
    summary.includes("0 alter") ||
    summary.includes("unchanged") ||
    summary.includes("no changes")
  );
}

type TaskRowGroup =
  | { kind: "single"; key: string; job: BackgroundJobDto }
  | { kind: "scan_group"; key: string; jobs: BackgroundJobDto[] };

function groupJobs(jobs: BackgroundJobDto[]): TaskRowGroup[] {
  const groups: TaskRowGroup[] = [];
  for (const job of jobs) {
    if (isNoOpScanJob(job)) {
      const last = groups[groups.length - 1];
      if (last && last.kind === "scan_group") {
        last.jobs.push(job);
      } else {
        groups.push({ kind: "scan_group", key: `grp-${job.id}`, jobs: [job] });
      }
    } else {
      groups.push({ kind: "single", key: `job-${job.id}`, job });
    }
  }
  return groups;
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
  const [showApply, setShowApply] = useState(false);
  const [expandedScanGroups, setExpandedScanGroups] = useState<Record<string, boolean>>({});

  const loadStorage = useCallback(async () => {
    if (!backend.isTauri) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.getStorage();
      setData(res);
      if (!res.fromCache) {
        backend.recordServerContact(res.fetchedAt);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) void loadStorage();
  }, [backend.isTauri, loadStorage]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const onSilentRefresh = () => {
      void loadStorage();
    };
    window.addEventListener("memcard:silent-refresh", onSilentRefresh);
    return () => window.removeEventListener("memcard:silent-refresh", onSilentRefresh);
  }, [backend.isTauri, loadStorage]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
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

  const handlePrune = async (dryRun: boolean, confirmation?: string) => {
    setErrorMsg(null);
    try {
      const res = await tauriClient.pruneStorage(
        dryRun,
        dryRun ? undefined : (confirmation ?? "CONFIRMAR"),
      );
      setPruneResult(res);
      if (dryRun) {
        toast.info(`Simulação: ${pluralize(res.versionsPruned, "versão seria removida", "versões seriam removidas")}.`);
      } else {
        setShowApply(false);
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
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
                          <StatusBadge
                            tone={String(data.backupStatus?.status ?? "") === "ok" ? "success" : "neutral"}
                            label={
                              String(data.backupStatus?.status ?? "") === "ok"
                                ? "Ativo"
                                : String(data.backupStatus?.status ?? "Não configurado")
                            }
                          />
                          {String(data.backupStatus?.status ?? "") !== "ok" && backend.serverProfile?.baseUrl ? (
                            <a
                              href={`${backend.serverProfile.baseUrl.replace(/\/+$/, "")}/backup/`}
                              target="_blank"
                              rel="noreferrer"
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                padding: "5px 11px",
                                borderRadius: 8,
                                border: "1px solid var(--border-default)",
                                background: "var(--surface-button)",
                                color: "var(--text-primary)",
                                fontSize: 12.5,
                                fontWeight: 600,
                              }}
                            >
                              Configurar
                            </a>
                          ) : null}
                        </div>
                        {data.backupStatus?.finished_at ? (
                          <div className={styles.sectionSubtitle}>
                            {formatDateTime(String(data.backupStatus.finished_at))}
                          </div>
                        ) : null}
                      </div>
                      <div className={styles.categoryItem}>
                        <div className={styles.sectionSubtitle}>Verificação de snapshots</div>
                        <div style={{ marginTop: 4 }}>
                          <StatusBadge
                            tone={
                              String(data.snapshotVerifyStatus?.status ?? "") === "ok"
                                ? "success"
                                : "neutral"
                            }
                            label={
                              String(data.snapshotVerifyStatus?.status ?? "") === "ok"
                                ? "Ativo"
                                : String(data.snapshotVerifyStatus?.status ?? "Pendente")
                            }
                          />
                        </div>
                        {data.snapshotVerifyStatus?.finished_at ? (
                          <div className={styles.sectionSubtitle}>
                            {formatDateTime(String(data.snapshotVerifyStatus.finished_at))}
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
                      Monitoramento de tarefas: {data.scannerAlive ? "ativo" : "inativo"} ·{" "}
                      {pluralize(data.jobs.length, "tarefa recente", "tarefas recentes")}
                    </p>
                  </div>
                  {data.jobs.length === 0 ? (
                    <p className={styles.sectionSubtitle}>Nenhuma tarefa registrada recentemente.</p>
                  ) : (
                    <div className={styles.table} role="table" aria-label="Fila de tarefas">
                      <div className={styles.tableHeader} role="row" style={{ gridTemplateColumns: "minmax(180px, 1.4fr) minmax(130px, 0.9fr) minmax(120px, 0.8fr) minmax(180px, 1.4fr)" }}>
                        <span className={styles.cell} role="columnheader">TAREFA</span>
                        <span className={styles.cell} role="columnheader">DATA E HORA</span>
                        <span className={styles.cell} role="columnheader">ESTADO</span>
                        <span className={styles.cell} role="columnheader">DETALHE</span>
                      </div>
                      {groupJobs(data.jobs).map((group) => {
                        if (group.kind === "scan_group" && group.jobs.length > 1) {
                          const isOpen = Boolean(expandedScanGroups[group.key]);
                          const latest = group.jobs[0];
                          const ts = formatDateTime(latest.finishedAt ?? latest.startedAt ?? latest.createdAt);
                          return (
                            <Fragment key={group.key}>
                              <div className={styles.divider} aria-hidden="true" />
                              <div
                                className={styles.tableRow}
                                role="row"
                                style={{ gridTemplateColumns: "minmax(180px, 1.4fr) minmax(130px, 0.9fr) minmax(120px, 0.8fr) minmax(180px, 1.4fr)" }}
                              >
                                <span className={styles.cell} role="cell">
                                  <button
                                    type="button"
                                    aria-expanded={isOpen}
                                    onClick={() =>
                                      setExpandedScanGroups((prev) => ({
                                        ...prev,
                                        [group.key]: !prev[group.key],
                                      }))
                                    }
                                    style={{ fontWeight: 500, color: "var(--text-secondary)" }}
                                  >
                                    {isOpen ? "▾" : "▸"} Varredura sem novidades ({group.jobs.length}x)
                                  </button>
                                </span>
                                <span className={styles.cell} role="cell">
                                  {ts ? `Última em ${ts}` : "—"}
                                </span>
                                <span className={styles.cell} role="cell">
                                  <StatusBadge tone="neutral" label="Sem alterações" />
                                </span>
                                <span className={styles.cell} role="cell">
                                  {isOpen ? "Ocultar execuções" : "Expandir execuções agrupadas"}
                                </span>
                              </div>
                              <Collapsible open={isOpen} unmountWhenClosed>
                                {group.jobs.map((job) => (
                                  <div
                                    key={job.id}
                                    className={styles.tableRow}
                                    role="row"
                                    style={{
                                      gridTemplateColumns: "minmax(180px, 1.4fr) minmax(130px, 0.9fr) minmax(120px, 0.8fr) minmax(180px, 1.4fr)",
                                      paddingLeft: 18,
                                      opacity: 0.85,
                                    }}
                                  >
                                    <span className={styles.cell} role="cell">{job.label}</span>
                                    <span className={styles.cell} role="cell">
                                      {formatDateTime(job.finishedAt ?? job.startedAt ?? job.createdAt) || "—"}
                                    </span>
                                    <span className={styles.cell} role="cell">
                                      <StatusBadge tone="neutral" label="Sem alterações" />
                                    </span>
                                    <span className={styles.cell} role="cell">
                                      {job.resultSummary || job.progressMessage || "—"}
                                    </span>
                                  </div>
                                ))}
                              </Collapsible>
                            </Fragment>
                          );
                        }
                        const job = group.kind === "scan_group" ? group.jobs[0] : group.job;
                        const ts = formatDateTime(job.finishedAt ?? job.startedAt ?? job.createdAt);
                        const stLower = job.status.toLowerCase();
                        const stTone = stLower.includes("err") || stLower.includes("fail")
                          ? "danger"
                          : stLower === "done" || stLower === "completed" || stLower === "ok"
                            ? "success"
                            : stLower === "running"
                              ? "info"
                              : "neutral";
                        return (
                          <Fragment key={group.key}>
                            <div className={styles.divider} aria-hidden="true" />
                            <div
                              className={styles.tableRow}
                              role="row"
                              style={{ gridTemplateColumns: "minmax(180px, 1.4fr) minmax(130px, 0.9fr) minmax(120px, 0.8fr) minmax(180px, 1.4fr)" }}
                            >
                              <span className={styles.cell} role="cell">{job.label}</span>
                              <span className={styles.cell} role="cell">{ts || "—"}</span>
                              <span className={styles.cell} role="cell">
                                <StatusBadge
                                  tone={stTone}
                                  label={(() => {
                                    const labelMap: Record<string, string> = {
                                      done: "Concluído",
                                      ok: "Concluído",
                                      success: "Concluído",
                                      completed: "Concluído",
                                      running: "Em andamento",
                                      pending: "Pendente",
                                      queued: "Na fila",
                                      failed: "Falhou",
                                      error: "Falhou",
                                      cancelled: "Cancelado",
                                    };
                                    const text = labelMap[stLower] ?? job.status;
                                    return job.progressPct !== null
                                      ? `${text} (${job.progressPct}%)`
                                      : text;
                                  })()}
                                />
                              </span>
                              <span className={styles.cell} role="cell">
                                {job.errorMessage || job.resultSummary || job.progressMessage || "—"}
                              </span>
                            </div>
                          </Fragment>
                        );
                      })}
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
                      tone="danger"
                      disabled={!canWrite}
                      onClick={() => setShowApply(true)}
                    >
                      Limpar versões antigas…
                    </Button>
                  </div>
                  <ConfirmDialog
                    open={showApply}
                    title="Limpar versões antigas?"
                    description="Remove versões antigas fora da política de retenção para liberar espaço no servidor."
                    consequence="Versões fixadas e conflitos abertos serão preservados. As demais não poderão ser recuperadas."
                    confirmLabel="Limpar versões antigas"
                    tone="danger"
                    requireKeyword="CONFIRMAR"
                    onCancel={() => {
                      setShowApply(false);
                    }}
                    onConfirm={() => {
                      void handlePrune(false, "CONFIRMAR");
                    }}
                  />
                  {pruneResult ? (
                    <div style={{ marginTop: 6 }}>
                      <Callout tone={pruneResult.dryRun ? "info" : "success"}>
                        <Tag tone={pruneResult.dryRun ? "info" : "success"}>
                          {pruneResult.dryRun ? "Simulação" : "Aplicado"}
                        </Tag>{" "}
                        {pluralize(pruneResult.versionsPruned, "versão", "versões")} ·{" "}
                        {pluralize(pruneResult.snapshotsRemoved, "snapshot", "snapshots")} ·{" "}
                        {formatBytes(pruneResult.bytesReclaimed)} liberados.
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
