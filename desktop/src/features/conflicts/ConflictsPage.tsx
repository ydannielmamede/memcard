import { useCallback, useEffect, useRef, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { Tag } from "../../components/ui/Tag";
import { formatCleanBytes, formatDateTime } from "../../services/formatters";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { ConflictDetailDto, ConflictsListDto } from "../../services/types";
import { CandidateCard } from "./components/CandidateCard";
import { LinkedProgress } from "./components/LinkedProgress";
import { ConflictInbox } from "./components/ConflictInbox";
import { DecisionPanel } from "./components/DecisionPanel";
import {
  ACTIVE_CONFLICT_ALERT,
  ACTIVE_CONFLICT_CANDIDATES,
  BLOCKED_BANNER,
  resolveConflictsVariant,
} from "./mocks/conflictsData";
import styles from "./ConflictsPage.module.css";

/**
 * Conflitos. Frames Figma: 2:312 (default), 2:2125 (restore-blocked).
 * Em runtime Tauri, lista conflitos reais do servidor com filtro de status e
 * atualiza o badge da barra lateral após cada resolução.
 */
export function ConflictsPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveConflictsVariant(rawVariant);
  const backend = useBackend();
  const { openDialog } = useDialog();
  const toast = useOptionalToast();
  const isBlocked = variant === "restore-blocked";

  const [statusFilter, setStatusFilter] = useState<"open" | "resolved" | "all">("open");
  const [listData, setListData] = useState<ConflictsListDto | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ConflictDetailDto | null>(null);
  const [chosenVersionId, setChosenVersionId] = useState<number | null>(null);
  const [, setViewMode] = useState<"list" | "compare">("list");
  const [note, setNote] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const [undoConfirmOpen, setUndoConfirmOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadConflicts = useCallback(async () => {
    if (!backend.isTauri) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await tauriClient.listConflicts(statusFilter);
      setListData(res);
      setSelectedId((prev) => {
        if (prev && res.conflicts.some((c) => c.id === prev)) return prev;
        return res.conflicts[0]?.id ?? null;
      });
      if (res.conflicts.length === 0) {
        setDetail(null);
        setChosenVersionId(null);
        setViewMode("list");
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri, statusFilter]);

  const detailSeqRef = useRef(0);
  const loadDetail = useCallback(
    async (conflictId: number) => {
      if (!backend.isTauri) return;
      const seq = ++detailSeqRef.current;
      setErrorMsg(null);
      try {
        const det = await tauriClient.getConflictDetail(conflictId);
        if (seq !== detailSeqRef.current) return;
        setDetail(det);
        setChosenVersionId(det.candidates[0]?.id ?? null);
      } catch (err) {
        if (seq !== detailSeqRef.current) return;
        setErrorMsg(normalizeCommandError(err).message);
      }
    },
    [backend.isTauri],
  );

  useEffect(() => {
    if (backend.isTauri) void loadConflicts();
  }, [backend.isTauri, loadConflicts]);

  useEffect(() => {
    if (backend.isTauri && selectedId) void loadDetail(selectedId);
  }, [backend.isTauri, selectedId, loadDetail]);

  useEffect(() => {
    if (!backend.isTauri) return;
    const onSilentRefresh = () => {
      void loadConflicts();
    };
    window.addEventListener("memcard:silent-refresh", onSilentRefresh);
    return () => window.removeEventListener("memcard:silent-refresh", onSilentRefresh);
  }, [backend.isTauri, loadConflicts]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          title="Pendências"
          subtitle="Compare o que mudou e escolha qual versão manter."
        />
        <div className={styles.content}>
          {isBlocked ? (
            <section className={styles.blockedBanner} role="alert">
              <h2 className={styles.blockedBannerTitle}>{BLOCKED_BANNER.title}</h2>
              <p className={styles.blockedBannerText}>{BLOCKED_BANNER.description}</p>
            </section>
          ) : null}

          <div className={styles.layout}>
            <ConflictInbox onOpenDialog={openDialog} />

            <div className={styles.comparison}>
              <section className={styles.alertPanel}>
                <h2 className={styles.alertTitle}>{ACTIVE_CONFLICT_ALERT.title}</h2>
                <p className={styles.alertText}>{ACTIVE_CONFLICT_ALERT.description}</p>
              </section>

              <div className={styles.candidatesGrid}>
                {ACTIVE_CONFLICT_CANDIDATES.map((candidate) => (
                  <CandidateCard key={candidate.id} candidate={candidate} />
                ))}
              </div>

              <DecisionPanel variant={variant} onOpenDialog={openDialog} />

              <div className={styles.toggleRow}>
                <LinkButton to={isBlocked ? "/conflicts" : "/conflicts/restore-blocked"}>
                  Ver restauração bloqueada
                </LinkButton>
                <Tag tone="neutral">No servidor</Tag>
              </div>
            </div>
          </div>
        </div>
      </>
    );
  }

  const canWrite = !backend.isReadOnlySession;
  const canRestore = canWrite && Boolean(detail?.allowRestore ?? backend.allowRestore);

  const handleActionError = (err: unknown) => {
    const normalized = normalizeCommandError(err);
    setErrorMsg(normalized.message);
    toast.error(normalized.message);
    const dialogId = mapErrorCodeToDialogId(normalized.code);
    if (dialogId) openDialog(dialogId);
  };

  const handleDownloadCandidate = async (versionId: number, sha256: string) => {
    if (!detail) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.downloadVersion(versionId, detail.conflict.gameName, sha256);
      const text = `Cópia isolada salva em ${res.destinationPath}.`;
      setFeedback(text);
      toast.success("Cópia salva no computador!");
    } catch (err) {
      handleActionError(err);
    }
  };

  const handleResolve = async (action: "mark" | "restore") => {
    if (!detail || !chosenVersionId) return;
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.resolveConflict({
        conflictId: detail.conflict.id,
        chosenVersionId,
        action,
        note: note.trim() || undefined,
        confirmText: action === "restore" ? (confirmText.trim() || "CONFIRMAR") : undefined,
      });
      setNote("");
      setConfirmText("");
      const text = res.directivePublished
        ? "Escolha enviada. Aguarde a confirmação do aparelho."
        : "Escolha registrada no servidor. A aplicação no aparelho ainda precisa ser confirmada.";
      setFeedback(text);
      toast.success("Escolha registrada");
      await Promise.all([loadConflicts(), backend.refreshOverview(true)]);
    } catch (err) {
      handleActionError(err);
    }
  };

  const newestCandidateId = detail?.candidates.length
    ? [...detail.candidates].sort((a, b) => {
        const ta = new Date(a.modifiedAt ?? a.detectedAt ?? 0).getTime();
        const tb = new Date(b.modifiedAt ?? b.detectedAt ?? 0).getTime();
        return tb - ta;
      })[0]?.id
    : null;

  return (
    <>
      <PageHeader
        title="Pendências"
        subtitle="Compare o que mudou e escolha qual versão manter."
        actions={
          <SegmentedControl<"open" | "resolved" | "all">
            ariaLabel="Filtrar conflitos"
            value={statusFilter}
            onChange={(next) => {
              setStatusFilter(next);
              setViewMode("list");
            }}
            options={[
              {
                value: "open",
                label:
                  statusFilter === "open" && listData
                    ? `Abertos · ${listData.conflicts.length}`
                    : "Abertos",
              },
              { value: "resolved", label: "Resolvidos" },
              { value: "all", label: "Todos" },
            ]}
          />
        }
      />
      <div className={styles.content}>
        <LinkedProgress canWrite={canWrite} />
        {[
          { name: "PC", status: backend.pcAgent?.watcherStatus },
          { name: "Recompilados", status: backend.switchAgent?.watcherStatus },
        ].map(({ name, status }) => status && status.queueLen > 0 ? (
          <Callout key={name} tone="warning" title={`${name} · ${status.queueLen} na fila`}
            actions={<LinkButton to="/pc-sync">Ver monitor</LinkButton>}>
            {status.paused ? "Monitor pausado." : "Mantenha o monitor ativo para concluir a sincronização."}
          </Callout>
        ) : null)}
        <DataStateBanner
          loading={loading}
          error={errorMsg}
          fromCache={Boolean(listData?.fromCache)}
          fetchedAt={listData?.fetchedAt ?? null}
          onRefresh={() => void loadConflicts()}
          emptyText={
            !loading && !errorMsg && listData && listData.conflicts.length === 0
              ? statusFilter === "open"
                ? "Nenhum conflito aberto no servidor."
                : "Nenhum conflito encontrado para este filtro."
              : null
          }
        />

        {feedback ? (
          <Callout tone="success" onDismiss={() => setFeedback(null)}>
            {feedback}
          </Callout>
        ) : null}

        {listData && listData.conflicts.length > 0 ? (
          <div className={styles.splitLayout}>
            <Panel className={styles.inboxPanel}>
              <h2 className={styles.inboxTitle}>
                Fila de revisão ({listData.conflicts.length}{" "}
                {statusFilter === "open"
                  ? listData.conflicts.length === 1
                    ? "aberto"
                    : "abertos"
                  : listData.conflicts.length === 1
                    ? "item"
                    : "itens"}
                )
              </h2>
              <div className={styles.inboxList}>
                {listData.conflicts.map((item) => {
                  const isActive = item.id === selectedId;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={[
                        styles.inboxItem,
                        isActive ? styles.inboxItemActive : "",
                      ]
                        .filter(Boolean)
                        .join(" ")}
                      onClick={() => {
                        setSelectedId(item.id);
                        setViewMode("compare");
                      }}
                    >
                      <div className={styles.inboxItemHeader}>
                        <span className={styles.inboxItemTitle}>{item.gameName}</span>
                        <Tag tone={item.isOpen ? "warning" : "success"}>
                          {item.isOpen ? "Aberto" : "Resolvido"}
                        </Tag>
                      </div>
                      <span className={styles.inboxItemSummary}>{item.reasonLabel}</span>
                    </button>
                  );
                })}
              </div>
            </Panel>

            <div className={styles.comparison}>
            {detail ? (
              <>
                <section className={styles.alertPanel}>
                  <h2 className={styles.alertTitle}>
                    {detail.conflict.gameName} · {detail.candidates.length}{" "}
                    {detail.candidates.length === 1 ? "versão" : "versões"}
                  </h2>
                  <p className={styles.alertText}>{detail.conflict.reasonLabel}</p>
                </section>

                <div className={styles.candidatesGrid}>
                  {detail.candidates.map((cand) => {
                    const selected = cand.id === chosenVersionId;
                    const isNewest = newestCandidateId === cand.id;
                    return (
                      <Panel
                        key={cand.id}
                        className={[
                          styles.candidateCard,
                          selected ? styles.candidateSelected : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                          <label style={{ display: "flex", gap: 8, alignItems: "center", fontWeight: 700, cursor: "pointer" }}>
                            <input
                              type="radio"
                              name="conflict-candidate"
                              checked={selected}
                              onChange={() => setChosenVersionId(cand.id)}
                            />
                            {cand.device ?? "Dispositivo"}
                            {cand.profile ? ` · ${cand.profile}` : ""}
                          </label>
                          {isNewest ? <Tag tone="success">Mais recente</Tag> : null}
                        </div>
                        <p className={styles.candidateDate}>
                          {cand.modifiedAt || cand.detectedAt
                            ? formatDateTime(cand.modifiedAt ?? cand.detectedAt ?? "")
                            : "horário desconhecido"}
                        </p>
                        <p className={styles.candidateMetaMono}>
                          {formatCleanBytes(cand.size)} · {cand.filename}
                        </p>
                        <div style={{ marginTop: "auto" }}>
                          <Button onClick={() => void handleDownloadCandidate(cand.id, cand.sha256)}>
                            <ActionIcon name="download" size={14} />
                            Testar cópia
                          </Button>
                        </div>
                      </Panel>
                    );
                  })}
                </div>

                <AdvancedDetails title="Detalhes técnicos (caminho do arquivo e SHA-256)">
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <code style={{ fontSize: 12, color: "var(--text-secondary)", overflowWrap: "anywhere" }}>
                      {detail.conflict.relativePath}
                    </code>
                    {detail.candidates.map((cand) => (
                      <div key={cand.id} style={{ fontSize: 12, color: "var(--text-muted-soft)", fontFamily: "var(--font-mono)" }}>
                        {cand.filename}: {cand.sha256.slice(0, 16)} ({cand.integrityStatus})
                      </div>
                    ))}
                  </div>
                </AdvancedDetails>

                {canWrite ? (
                  <Panel>
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                      <div>
                        <p style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text-primary)" }}>
                          Regra futura para {detail.conflict.gameName}
                        </p>
                        <p style={{ fontSize: 12, color: "var(--text-muted-soft)" }}>
                          Vale para os próximos conflitos deste jogo
                        </p>
                      </div>
                      <select
                        aria-label={`Regra futura para ${detail.conflict.gameName}`}
                        value={detail.gameConflictPolicy || "ask"}
                        onChange={async (e) => {
                          try {
                            await tauriClient.setGameConflictPolicy(
                              detail.conflict.gameId,
                              e.target.value,
                            );
                            setFeedback("Política de conflito do jogo atualizada.");
                            await loadDetail(detail.conflict.id);
                          } catch (err) {
                            setErrorMsg(normalizeCommandError(err).message);
                          }
                        }}
                      >
                        <option value="ask">Perguntar sempre (recomendado)</option>
                        <option value="prefer_pc">Preferir PC</option>
                        <option value="prefer_switch">Preferir Switch</option>
                        <option value="prefer_newest">Mais recente (manual)</option>
                      </select>
                    </div>
                  </Panel>
                ) : null}

                {detail.conflict.isOpen ? (
                  <Panel className={styles.decisionFooter}>
                    <span className={styles.decisionDescription}>
                      {canRestore
                        ? "Backup automático antes de substituir."
                        : "Restauração direta protegida pelo servidor ou sessão somente leitura."}
                    </span>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
                      <Button
                        disabled={!canWrite || !chosenVersionId}
                        onClick={() => void handleResolve("mark")}
                      >
                        <ActionIcon name="check" size={14} />
                        Marcar como resolvido
                      </Button>
                      <Button
                        tone="accent"
                        disabled={!canRestore || !chosenVersionId}
                        onClick={() => void handleResolve("restore")}
                      >
                        <ActionIcon name="shield-check" size={14} />
                        Manter versão escolhida
                      </Button>
                    </div>
                  </Panel>
                ) : (
                  <Panel>
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <Tag tone="success" dot>Conflito resolvido</Tag>
                      {detail.convergenceStatus ? (
                        <Tag
                          tone={
                            detail.convergenceStatus === "converged" ? "success" : "warning"
                          }
                        >
                          Convergência:{" "}
                          {({
                            open: "Aberto",
                            pending: "Aguardando convergência",
                            converged: "Convergido",
                            reverted: "Desfeito",
                          } as Record<string, string>)[detail.convergenceStatus] ?? detail.convergenceStatus}
                        </Tag>
                      ) : null}
                    </div>
                    {detail.resolutionNote ? (
                      <p style={{ marginTop: 8, fontSize: 13 }}>{detail.resolutionNote}</p>
                    ) : null}
                    {canWrite ? (
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
                        {detail.convergenceStatus !== "converged" ? (
                          <Button
                            onClick={async () => {
                              try {
                                await tauriClient.confirmConflictConvergence(detail.conflict.id);
                                setFeedback("Convergência confirmada.");
                                await loadDetail(detail.conflict.id);
                              } catch (err) {
                                setErrorMsg(normalizeCommandError(err).message);
                              }
                            }}
                          >
                            Confirmar convergência
                          </Button>
                        ) : null}
                        {detail.canUndo ? (
                          <Button onClick={() => setUndoConfirmOpen(true)}>
                            Desfazer restauração
                          </Button>
                        ) : null}
                      </div>
                    ) : null}
                    <ConfirmDialog
                      open={undoConfirmOpen}
                      title="Desfazer restauração?"
                      description="Recupera a cópia anterior do save antes desta resolução de conflito."
                      consequence="A versão aplicada na restauração será substituída pela cópia de segurança anterior."
                      confirmLabel="Desfazer restauração"
                      tone="warning"
                      onCancel={() => setUndoConfirmOpen(false)}
                      onConfirm={() => {
                        setUndoConfirmOpen(false);
                        void (async () => {
                          try {
                            await tauriClient.undoConflictResolution(
                              detail.conflict.id,
                              "CONFIRMAR",
                            );
                            setFeedback("Restauração desfeita; cópia anterior recuperada.");
                            await loadConflicts();
                          } catch (err) {
                            setErrorMsg(normalizeCommandError(err).message);
                          }
                        })();
                      }}
                    />
                  </Panel>
                )}
              </>
            ) : null}
          </div>
          </div>
        ) : null}
      </div>
    </>
  );
}
