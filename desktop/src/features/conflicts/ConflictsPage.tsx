import { useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { Button, LinkButton } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { DataStateBanner } from "../../components/ui/DataStateBanner";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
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
  const [note, setNote] = useState("");
  const [confirmText, setConfirmText] = useState("");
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
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setLoading(false);
    }
  }, [backend.isTauri, statusFilter]);

  const loadDetail = useCallback(
    async (conflictId: number) => {
      if (!backend.isTauri) return;
      setErrorMsg(null);
      try {
        const det = await tauriClient.getConflictDetail(conflictId);
        setDetail(det);
        setChosenVersionId(det.candidates[0]?.id ?? null);
      } catch (err) {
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
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Button
            tone={statusFilter === "open" ? "accent" : "default"}
            onClick={() => setStatusFilter("open")}
          >
            Abertos
          </Button>
          <Button
            tone={statusFilter === "resolved" ? "accent" : "default"}
            onClick={() => setStatusFilter("resolved")}
          >
            Resolvidos
          </Button>
          <Button
            tone={statusFilter === "all" ? "accent" : "default"}
            onClick={() => setStatusFilter("all")}
          >
            Todos
          </Button>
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

        {listData && listData.conflicts.length > 0 ? (
          <div className={styles.layout}>
            <Panel className={styles.inboxPanel}>
              <h2 className={styles.inboxTitle}>Caixa de entrada</h2>
              <div className={styles.tagRow}>
                <Tag tone={statusFilter === "open" ? "warning" : "neutral"}>
                  {listData.conflicts.length} item(ns)
                </Tag>
              </div>
              {listData.conflicts.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`${styles.inboxItem} ${item.id === selectedId ? styles.inboxItemActive : ""}`}
                  onClick={() => setSelectedId(item.id)}
                >
                  <span className={styles.inboxItemTitle}>
                    {item.isOpen ? "△ " : "✓ "}
                    {item.gameName}
                  </span>
                  <span className={styles.inboxItemSummary}>{item.reasonLabel}</span>
                </button>
              ))}
            </Panel>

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
                        <Panel key={cand.id}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                            <label style={{ display: "flex", gap: 8, alignItems: "center", fontWeight: 600 }}>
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
                          <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 6 }}>
                            Dispositivo: {cand.device ?? "desconhecido"}
                            {cand.profile ? ` · Perfil: ${cand.profile}` : ""} ·{" "}
                            {cand.modifiedAt ?? cand.detectedAt ?? "horário desconhecido"} ·{" "}
                            {cand.size} bytes · SHA <code>{cand.sha256.slice(0, 12)}</code>
                          </p>
                          <div style={{ marginTop: 10 }}>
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
                      <label style={{ fontSize: 13, display: "block" }}>
                        Nota da resolução (opcional)
                        <input
                          type="text"
                          value={note}
                          disabled={!canWrite}
                          onChange={(e) => setNote(e.target.value)}
                          style={{
                            width: "100%",
                            marginTop: 6,
                            padding: "8px 10px",
                            borderRadius: 6,
                            border: "1px solid var(--border-default)",
                            background: "var(--surface-panel)",
                            color: "var(--text-primary)",
                          }}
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
                              : "Restauração direta bloqueada (ALLOW_RESTORE=False ou sessão somente leitura)."}
                          </p>
                          {canRestore ? (
                            <input
                              type="text"
                              placeholder="CONFIRMAR"
                              value={confirmText}
                              onChange={(e) => setConfirmText(e.target.value)}
                              style={{
                                marginTop: 6,
                                padding: "6px 10px",
                                borderRadius: 6,
                                border: "1px solid var(--border-default)",
                                background: "var(--surface-panel)",
                                color: "var(--text-primary)",
                              }}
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
                        <Tag tone="success">✓ Conflito resolvido</Tag>
                        {detail.convergenceStatus ? (
                          <Tag
                            tone={
                              detail.convergenceStatus === "converged" ? "success" : "warning"
                            }
                          >
                            Convergência: {detail.convergenceStatus}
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
                            <Button
                              onClick={async () => {
                                if (
                                  window.confirm(
                                    "Desfazer esta restauração e recuperar a cópia anterior?",
                                  )
                                ) {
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
                                }
                              }}
                            >
                              Desfazer restauração
                            </Button>
                          ) : null}
                        </div>
                      ) : null}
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
