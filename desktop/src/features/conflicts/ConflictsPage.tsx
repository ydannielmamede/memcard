import { useCallback, useEffect, useRef, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { formatBytes, formatDateTime } from "../../services/formatters";
import { mapErrorCodeToDialogId, normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type { ConflictDetailDto, ConflictsListDto } from "../../services/types";
import { CandidateCard } from "./components/CandidateCard";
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
  const [viewMode, setViewMode] = useState<"list" | "compare">("list");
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

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="REVISÃO MANUAL"
          title="Conflitos"
          subtitle="Compare as versões e decida o que fazer com cada conflito."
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
        confirmText: action === "restore" ? confirmText.trim() : undefined,
      });
      setNote("");
      setConfirmText("");
      const text = `Conflito #${res.conflictId} resolvido (${res.action})${res.directivePublished ? " · diretiva publicada ao agente." : "."}`;
      setFeedback(text);
      toast.success(`Conflito #${res.conflictId} resolvido!`);
      await Promise.all([loadConflicts(), backend.refreshOverview(true)]);
    } catch (err) {
      handleActionError(err);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="REVISÃO MANUAL"
        title="Conflitos"
        subtitle="Compare os candidatos reais do servidor e registre a decisão."
      />
      <div className={styles.content}>
        <div className={styles.filterRow}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Button
              tone={statusFilter === "open" ? "accent" : "default"}
              onClick={() => {
                setStatusFilter("open");
                setViewMode("list");
              }}
            >
              Abertos
            </Button>
            <Button
              tone={statusFilter === "resolved" ? "accent" : "default"}
              onClick={() => {
                setStatusFilter("resolved");
                setViewMode("list");
              }}
            >
              Resolvidos
            </Button>
            <Button
              tone={statusFilter === "all" ? "accent" : "default"}
              onClick={() => {
                setStatusFilter("all");
                setViewMode("list");
              }}
            >
              Todos
            </Button>
          </div>
          {viewMode === "compare" && detail ? (
            <Button onClick={() => setViewMode("list")}>← Voltar à lista</Button>
          ) : null}
        </div>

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

        {listData && listData.conflicts.length > 0 && viewMode === "list" ? (
          <div className={styles.conflictCards}>
            {listData.conflicts.map((item) => (
              <div key={item.id} className={styles.conflictCard}>
                <div className={styles.conflictCardInfo}>
                  <div className={styles.conflictCardTitleRow}>
                    <h2 className={styles.conflictCardTitle}>{item.gameName}</h2>
                    <Tag tone={item.isOpen ? "error" : "success"} dot>
                      {item.isOpen ? "Precisa de decisão" : "Resolvido"}
                    </Tag>
                  </div>
                  <p className={styles.conflictCardMeta}>{item.reasonLabel}</p>
                  <code style={{ fontSize: 12, color: "var(--text-muted-soft)" }}>
                    {item.relativePath}
                  </code>
                </div>
                <Button
                  tone={item.isOpen ? "accent" : "default"}
                  onClick={() => {
                    setSelectedId(item.id);
                    setViewMode("compare");
                  }}
                >
                  {item.isOpen ? "Comparar e resolver" : "Ver detalhes"}
                </Button>
              </div>
            ))}
          </div>
        ) : null}

        {listData && listData.conflicts.length > 0 && viewMode === "compare" ? (
          <div className={styles.comparison}>
            {detail ? (
              <>
                <section className={styles.alertPanel}>
                  <h2 className={styles.alertTitle}>
                    {detail.conflict.gameName} — {detail.conflict.relativePath}
                  </h2>
                  <p className={styles.alertText}>{detail.conflict.reasonLabel}</p>
                </section>

                <div className={styles.candidatesGrid}>
                  {detail.candidates.map((cand) => {
                    const selected = cand.id === chosenVersionId;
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
                          <label style={{ display: "flex", gap: 8, alignItems: "center", fontWeight: 700 }}>
                            <input
                              type="radio"
                              name="conflict-candidate"
                              checked={selected}
                              onChange={() => setChosenVersionId(cand.id)}
                            />
                            {cand.filename}
                          </label>
                          <Tag tone={cand.integrityStatus === "ok" ? "success" : "warning"}>
                            {cand.integrityStatus}
                          </Tag>
                        </div>
                        <p className={styles.candidateMeta}>
                          Dispositivo: {cand.device ?? "desconhecido"}
                          {cand.profile ? ` · Perfil: ${cand.profile}` : ""}
                          {"\n"}
                          {cand.modifiedAt || cand.detectedAt
                            ? formatDateTime(cand.modifiedAt ?? cand.detectedAt ?? "")
                            : "horário desconhecido"}{" "}
                          · {formatBytes(cand.size)}
                        </p>
                        <div className={styles.divider} />
                        <div>
                          <p className={styles.hashLabel}>SHA-256</p>
                          <p className={styles.hashValue}>{cand.sha256.slice(0, 12)}</p>
                        </div>
                        <div style={{ marginTop: "auto" }}>
                          <Button onClick={() => void handleDownloadCandidate(cand.id, cand.sha256)}>
                            Baixar para testar
                          </Button>
                        </div>
                      </Panel>
                    );
                  })}
                </div>

                {canWrite ? (
                  <Panel>
                    <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                      <label style={{ fontSize: 13 }}>
                        Política deste jogo:{" "}
                        <select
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
                          <option value="prefer_switch">Preferir nuvem (Recompilados)</option>
                          <option value="prefer_newest">Mais recente (manual)</option>
                        </select>
                      </label>
                    </div>
                  </Panel>
                ) : null}

                {detail.conflict.isOpen ? (
                  <Panel className={styles.decisionPanel}>
                    <h3 className={styles.inboxTitle}>Escolha como resolver</h3>
                    <label style={{ fontSize: 13, display: "block" }}>
                      Nota da resolução (opcional)
                      <input
                        type="text"
                        value={note}
                        disabled={!canWrite}
                        onChange={(e) => setNote(e.target.value)}
                        style={{ width: "100%", marginTop: 6 }}
                      />
                    </label>
                    <div className={styles.decisionRow}>
                      <p className={styles.decisionDescription}>
                        Marca o conflito como resolvido mantendo o arquivo atual.
                      </p>
                      <Button
                        disabled={!canWrite || !chosenVersionId}
                        onClick={() => void handleResolve("mark")}
                      >
                        Marcar como resolvido
                      </Button>
                    </div>
                    <div className={styles.divider} />
                    <div className={styles.decisionRow}>
                      <div>
                        <p className={styles.decisionDescription}>
                          {canRestore
                            ? "Substitui o save ativo no servidor. Digite CONFIRMAR para habilitar."
                            : "Restauração direta protegida pelo servidor ou sessão somente leitura."}
                        </p>
                        {canRestore ? (
                          <input
                            type="text"
                            aria-label="Digite CONFIRMAR para restaurar a versão escolhida"
                            placeholder="CONFIRMAR"
                            value={confirmText}
                            onChange={(e) => setConfirmText(e.target.value)}
                            style={{ marginTop: 6 }}
                          />
                        ) : null}
                      </div>
                      <Button
                        tone="accent"
                        disabled={
                          !canRestore ||
                          !chosenVersionId ||
                          confirmText.trim().toUpperCase() !== "CONFIRMAR"
                        }
                        onClick={() => void handleResolve("restore")}
                      >
                        Restaurar escolhida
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
        ) : null}
      </div>
    </>
  );
}
