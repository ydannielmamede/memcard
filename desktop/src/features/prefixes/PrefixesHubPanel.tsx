import { useEffect, useMemo, useState } from "react";
import { useOptionalToast } from "../../app/providers/Toast";
import { ActionMenu } from "../../components/ui/ActionMenu";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { Panel } from "../../components/ui/Panel";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import { pluralize } from "../../services/formatters";
import type {
  PrefixAssignInputDto,
  PrefixCloneInputDto,
  PrefixCreateInputDto,
  PrefixEntryDto,
  PrefixHubSnapshotDto,
} from "../../services/types";
import {
  formatPrefixBytes,
  healthBadgeMeta,
  isExternalOrigin,
  originBadgeMeta,
} from "./prefixFormat";
import { PrefixAssignSheet, type PrefixAssignGameTarget } from "./PrefixAssignSheet";
import { PrefixRemoveDialog } from "./PrefixRemoveDialog";
import styles from "./PrefixesHubPanel.module.css";

type PrefixFilter = "all" | "memcard_library" | "steam" | "external" | "orphan" | "alert";

type PrefixesHubPanelProps = {
  snapshot: PrefixHubSnapshotDto | null;
  loading?: boolean;
  busy?: boolean;
  initialLibraryFilter?: string | null;
  availableGames?: readonly PrefixAssignGameTarget[];
  createModalOpen: boolean;
  onCloseCreateModal: () => void;
  onComputeSizes: () => Promise<void> | void;
  onRepairHealth: () => Promise<void> | void;
  onRepairSinglePrefix: (prefixPath: string) => Promise<void> | void;
  onOpenDir: (prefixPath: string) => Promise<void> | void;
  onCreatePrefix: (input: PrefixCreateInputDto) => Promise<void> | void;
  onClonePrefix: (input: PrefixCloneInputDto) => Promise<void> | void;
  onRemovePrefix: (
    prefixPath: string,
    action: "quarantine" | "delete",
    acknowledgeSaves: boolean,
  ) => Promise<void> | void;
  onAssignGame: (input: PrefixAssignInputDto) => Promise<void> | void;
  onCloseSteamAndApply?: () => Promise<void> | void;
};

export function PrefixesHubPanel({
  snapshot,
  loading = false,
  busy = false,
  initialLibraryFilter = null,
  availableGames = [],
  createModalOpen,
  onCloseCreateModal,
  onComputeSizes,
  onRepairHealth,
  onRepairSinglePrefix,
  onOpenDir,
  onCreatePrefix,
  onClonePrefix,
  onRemovePrefix,
  onAssignGame,
  onCloseSteamAndApply,
}: PrefixesHubPanelProps) {
  const toast = useOptionalToast();
  const [filter, setFilter] = useState<PrefixFilter>("all");
  const [libraryFilter, setLibraryFilter] = useState<string | null>(initialLibraryFilter);
  const [query, setQuery] = useState("");
  const [removeTarget, setRemoveTarget] = useState<PrefixEntryDto | null>(null);
  const [cloneTarget, setCloneTarget] = useState<PrefixEntryDto | null>(null);
  const [cloneName, setCloneName] = useState("");
  const [cloneLibraryId, setCloneLibraryId] = useState("");
  const [assignState, setAssignState] = useState<{
    game: PrefixAssignGameTarget;
    currentPrefix: PrefixEntryDto | null;
    targetPrefixPath: string | null;
  } | null>(null);
  const [linkPickerTarget, setLinkPickerTarget] = useState<PrefixEntryDto | null>(null);
  const [linkGameName, setLinkGameName] = useState("");

  // Modal de criação
  const [createName, setCreateName] = useState("");
  const [createLibraryId, setCreateLibraryId] = useState("");
  const [createBindGame, setCreateBindGame] = useState("");

  useEffect(() => {
    setLibraryFilter(initialLibraryFilter);
  }, [initialLibraryFilter]);

  const posixLibraries = useMemo(
    () =>
      (snapshot?.libraries ?? []).filter(
        (l) => l.status === "online" && l.supportsLinuxPrefixes && l.subdirs.prefixes,
      ),
    [snapshot?.libraries],
  );

  useEffect(() => {
    if (createModalOpen && !createLibraryId && posixLibraries.length > 0) {
      setCreateLibraryId(posixLibraries.find((l) => l.isDefault)?.id ?? posixLibraries[0].id);
    }
  }, [createModalOpen, createLibraryId, posixLibraries]);

  useEffect(() => {
    if (cloneTarget && !cloneLibraryId && posixLibraries.length > 0) {
      setCloneLibraryId(posixLibraries.find((l) => l.isDefault)?.id ?? posixLibraries[0].id);
    }
  }, [cloneTarget, cloneLibraryId, posixLibraries]);

  const prefixes = snapshot?.prefixes ?? [];

  const counts = useMemo(() => {
    let memcard = 0;
    let steam = 0;
    let external = 0;
    let orphan = 0;
    let alert = 0;
    let totalSizeKnown = 0;
    let anySizeKnown = false;
    let orphanSizeKnown = 0;

    for (const p of prefixes) {
      if (p.origin === "memcard_library") memcard += 1;
      if (p.origin === "steam_compatdata") steam += 1;
      if (isExternalOrigin(p.origin)) external += 1;
      if (p.isOrphan) {
        orphan += 1;
        if (p.sizeBytes !== null) orphanSizeKnown += p.sizeBytes;
      }
      if (p.health === "corrupted" || p.health === "missing" || p.protonHealthy === false) {
        alert += 1;
      }
      if (p.sizeBytes !== null) {
        anySizeKnown = true;
        totalSizeKnown += p.sizeBytes;
      }
    }

    return {
      total: prefixes.length,
      memcard,
      steam,
      external,
      orphan,
      alert,
      anySizeKnown,
      totalSizeKnown,
      orphanSizeKnown,
    };
  }, [prefixes]);

  const filteredPrefixes = useMemo(() => {
    const q = query.trim().toLowerCase();
    return prefixes.filter((p) => {
      if (libraryFilter && p.libraryId !== libraryFilter) return false;
      if (filter === "memcard_library" && p.origin !== "memcard_library") return false;
      if (filter === "steam" && p.origin !== "steam_compatdata") return false;
      if (filter === "external" && !isExternalOrigin(p.origin)) return false;
      if (filter === "orphan" && !p.isOrphan) return false;
      if (filter === "alert" && p.health !== "corrupted" && p.protonHealthy !== false) {
        return false;
      }
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.path.toLowerCase().includes(q) ||
        p.originLabel.toLowerCase().includes(q) ||
        (p.protonDisplayName ?? "").toLowerCase().includes(q) ||
        p.linkedGames.some((g) => g.gameName.toLowerCase().includes(q))
      );
    });
  }, [prefixes, filter, libraryFilter, query]);

  const activeLibraryLabel = useMemo(() => {
    if (!libraryFilter) return null;
    return snapshot?.libraries.find((l) => l.id === libraryFilter)?.label ?? libraryFilter;
  }, [libraryFilter, snapshot?.libraries]);

  const healthIssuesCount =
    (snapshot?.healthReport.corruptedPrefixes.length ?? 0) +
    (snapshot?.healthReport.brokenTools.length ?? 0);
  const needsAttentionCount = counts.orphan + counts.alert + (snapshot?.healthReport.brokenTools.length ?? 0);

  return (
    <div className={styles.hub}>
      <div className={styles.statusRow}>
        <Tag tone={snapshot?.steamRunning ? "warning" : "success"} dot>
          {snapshot?.steamRunning
            ? "Steam aberta · alterações serão enfileiradas"
            : "Steam fechada · pronto para aplicar"}
        </Tag>

        {snapshot && snapshot.pendingApplyCount > 0 ? (
          <div className={styles.statusActions}>
            <Tag tone="warning">
              {pluralize(snapshot.pendingApplyCount, "alteração pendente", "alterações pendentes")}
            </Tag>
            {snapshot.steamRunning && onCloseSteamAndApply ? (
              <Button
                className={styles.compactBtn}
                disabled={busy}
                onClick={() => void onCloseSteamAndApply()}
              >
                Fechar Steam e aplicar
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className={styles.kpiGrid}>
        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Prefixos detectados</span>
          <span className={styles.kpiValue}>
            {counts.total} {counts.total === 1 ? "prefixo" : "prefixos"}
          </span>
          <span className={styles.kpiSub}>
            {counts.memcard} MemCard · {counts.steam} Steam · {counts.external} Externos
          </span>
        </div>

        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Espaço em disco</span>
          <span className={styles.kpiValue}>
            {counts.anySizeKnown ? formatPrefixBytes(counts.totalSizeKnown) : "—"}
          </span>
          <span className={styles.kpiSub}>
            Sob demanda ·{" "}
            <button
              type="button"
              className={styles.inlineLinkBtn}
              disabled={busy || prefixes.length === 0}
              onClick={() => void onComputeSizes()}
            >
              {counts.anySizeKnown ? "Atualizar" : "Calcular"}
            </button>
          </span>
        </div>

        <div
          className={[
            styles.kpiCard,
            needsAttentionCount > 0 ? styles.kpiCardWarning : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <span className={styles.kpiLabel}>Atenção necessária</span>
          <span
            className={[
              styles.kpiValue,
              needsAttentionCount > 0 ? styles.kpiValueWarning : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            {counts.alert > 0 && counts.orphan > 0
              ? `${pluralize(counts.orphan, "órfão", "órfãos")} · ${pluralize(counts.alert, "alerta", "alertas")}`
              : counts.orphan > 0
                ? pluralize(counts.orphan, "órfão", "órfãos")
                : counts.alert > 0
                  ? pluralize(counts.alert, "alerta", "alertas")
                  : (snapshot?.healthReport.brokenTools.length ?? 0) > 0
                    ? pluralize(snapshot?.healthReport.brokenTools.length ?? 0, "falha", "falhas")
                    : "Tudo em dia"}
          </span>
          <span className={styles.kpiSub}>
            {snapshot?.healthReport.brokenTools.length
              ? pluralize(snapshot.healthReport.brokenTools.length, "ferramenta Proton com falha", "ferramentas Proton com falha")
              : counts.orphan > 0
                ? "Ambientes sem jogo vinculado para revisar"
                : "Nenhum problema detectado"}
          </span>
        </div>

        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Órfãos</span>
          <span className={styles.kpiValue}>
            {counts.orphan} {counts.orphan === 1 ? "órfão" : "órfãos"}
          </span>
          <span className={styles.kpiSub}>
            {counts.orphanSizeKnown > 0
              ? `${formatPrefixBytes(counts.orphanSizeKnown)} recuperáveis com backup`
              : "Sem vínculo ativo no momento"}
          </span>
        </div>
      </div>

      {counts.orphan > 0 ? (
        <Callout
          tone="warning"
          title={`${pluralize(counts.orphan, "ambiente sem jogo vinculado (órfão)", "ambientes sem jogo vinculado (órfãos)")}`}
          actions={
            <Button onClick={() => setFilter("orphan")}>
              Filtrar órfãos
            </Button>
          }
        >
          Um prefixo órfão é um ambiente Windows sem nenhum jogo associado. Mover para a quarentena
          guarda um backup dos arquivos de usuário antes de remover, sem risco de perda imediata.
        </Callout>
      ) : null}

      {snapshot && !snapshot.healthReport.healthy ? (
        <Callout
          tone="warning"
          title={pluralize(healthIssuesCount, "alerta de saúde Proton detectado", "alertas de saúde Proton detectados")}
          actions={
            <Button disabled={busy} onClick={() => void onRepairHealth()}>
              Reparar preservando saves
            </Button>
          }
        >
          {snapshot.healthReport.corruptedPrefixes.length > 0
            ? `${pluralize(snapshot.healthReport.corruptedPrefixes.length, "prefixo corrompido", "prefixos corrompidos")}. `
            : ""}
          {snapshot.healthReport.brokenTools.length > 0
            ? `${pluralize(snapshot.healthReport.brokenTools.length, "ferramenta Proton com falha", "ferramentas Proton com falha")}. `
            : ""}
          O reparo reconstrói a estrutura preservando os arquivos de usuário.
        </Callout>
      ) : null}

      <Panel className={styles.tablePanel}>
        <div className={styles.filterToolbar}>
          <div className={styles.pillRow} role="group" aria-label="Filtrar prefixos">
            {(
              [
                { id: "all", label: `Todos (${counts.total})` },
                { id: "memcard_library", label: `MemCardLibrary (${counts.memcard})` },
                { id: "steam", label: `Steam (${counts.steam})` },
                { id: "external", label: `Externos (${counts.external})` },
                { id: "orphan", label: `Órfãos (${counts.orphan})` },
                { id: "alert", label: `Com alerta (${counts.alert})` },
              ] as Array<{ id: PrefixFilter; label: string }>
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                className={[
                  styles.filterPill,
                  filter === item.id ? styles.filterPillActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                aria-pressed={filter === item.id}
                onClick={() => setFilter(item.id)}
              >
                {item.label}
              </button>
            ))}
            {activeLibraryLabel ? (
              <button
                type="button"
                className={`${styles.filterPill} ${styles.filterPillActive}`}
                onClick={() => setLibraryFilter(null)}
              >
                {`Biblioteca: ${activeLibraryLabel} ✕`}
              </button>
            ) : null}
          </div>

          <input
            type="search"
            className={styles.searchInput}
            aria-label="Filtrar por jogo ou caminho"
            placeholder="Filtrar por jogo ou caminho…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        {loading && !snapshot ? (
          <p className={styles.cellSub}>Inspecionando prefixos neste PC…</p>
        ) : filteredPrefixes.length === 0 ? (
          <p className={styles.cellSub}>
            {prefixes.length === 0
              ? "Nenhum prefixo Wine/Proton detectado ainda. Crie um novo prefixo ou inicie um jogo Windows pela Steam."
              : "Nenhum prefixo corresponde ao filtro atual."}
          </p>
        ) : (
          <div className={styles.tableWrap}>
            <div className={styles.table} role="table" aria-label="Lista de prefixos Wine e Proton">
              <div className={styles.tableHead} role="row">
                <span role="columnheader">Prefixo e caminho</span>
                <span role="columnheader">Origem</span>
                <span role="columnheader">Jogos vinculados</span>
                <span role="columnheader">Proton</span>
                <span role="columnheader">Saves / tam.</span>
                <span role="columnheader">Saúde</span>
                <span role="columnheader" style={{ textAlign: "right" }}>
                  Ações
                </span>
              </div>

              {filteredPrefixes.map((p) => {
                const originMeta = originBadgeMeta(p.origin);
                const healthMeta = healthBadgeMeta(p.health);
                const primaryLinkedGame = p.linkedGames[0] ?? null;
                const isSystemGlobal = p.origin === "steam_compatdata" && p.readOnly;

                return (
                  <div
                    key={p.id}
                    role="row"
                    className={[
                      styles.tableRow,
                      p.health === "corrupted" ? styles.tableRowCorrupted : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                  >
                    <div className={styles.cellStack} role="cell">
                      <span className={styles.cellTitle} title={p.name}>
                        {p.name}
                      </span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                        <span className={styles.cellPath} title={p.path}>
                          {p.path}
                        </span>
                        <button
                          type="button"
                          className={styles.inlineLinkBtn}
                          title="Copiar caminho completo"
                          aria-label={`Copiar caminho de ${p.name}`}
                          onClick={() => {
                            void navigator.clipboard?.writeText(p.path).then(
                              () => toast.success("Caminho copiado!"),
                              () => toast.warning("Não foi possível copiar o caminho."),
                            );
                          }}
                        >
                          Copiar
                        </button>
                      </span>
                    </div>

                    <div role="cell">
                      <Tag tone={originMeta.tone}>{p.originLabel}</Tag>
                    </div>

                    <div className={styles.cellStack} role="cell">
                      {isSystemGlobal ? (
                        <>
                          <span className={styles.cellTitle} style={{ color: "var(--text-info)" }}>
                            Sistema · Global da Steam
                          </span>
                          <span className={styles.cellSub}>Protegido · não remover</span>
                        </>
                      ) : p.linkedGames.length > 0 ? (
                        <>
                          {p.linkedGames.map((g, gi) => (
                            <span key={`${g.appId ?? g.gameName}-${gi}`} className={styles.cellTitle}>
                              {g.gameName}
                            </span>
                          ))}
                          <span className={styles.cellSub}>
                            {p.linkedGames.length > 1
                              ? `Compartilhado · ${pluralize(p.linkedGames.length, "jogo", "jogos")}`
                              : p.linkedGames[0].mode === "isolated_library"
                                ? "Isolado · ativo"
                                : p.linkedGames[0].appId
                                  ? `Steam · AppID ${p.linkedGames[0].appId}`
                                  : "Vinculado"}
                          </span>
                        </>
                      ) : p.readOnly ? (
                        <>
                          <span className={styles.cellSub}>Disponível para reusar</span>
                          <span className={styles.cellSub}>Somente leitura</span>
                        </>
                      ) : (
                        <>
                          <span className={styles.cellSub}>Sem jogo vinculado</span>
                          <span className={styles.cellSub}>Pode vincular ou arquivar</span>
                        </>
                      )}
                    </div>

                    <div className={styles.cellStack} role="cell">
                      <span className={styles.cellTitle}>
                        {p.protonDisplayName ?? "Padrão Steam"}
                      </span>
                      {p.protonHealthy === false ? (
                        <span className={styles.cellSubWarn}>Alerta na ferramenta</span>
                      ) : p.protonSource === "override" ? (
                        <Tag tone="info">Sobrescrita</Tag>
                      ) : p.protonSource === "srm_default" ? (
                        <span className={styles.cellSub}>Padrão da Steam</span>
                      ) : p.protonSource === "external" ? (
                        <span className={styles.cellSub}>Externo</span>
                      ) : (
                        <span className={styles.cellSub}>Padrão Steam</span>
                      )}
                    </div>

                    <div className={styles.cellStack} role="cell">
                      <span className={styles.cellTitle}>
                        {pluralize(p.saveFileCount, "arquivo", "arquivos")}
                      </span>
                      <span className={styles.cellMono}>{formatPrefixBytes(p.sizeBytes)}</span>
                    </div>

                    <div role="cell" style={{ display: "flex", flexWrap: "wrap", gap: 5, alignItems: "center" }}>
                      {p.isOrphan ? <StatusBadge tone="warning" label="Órfão" /> : null}
                      {p.health === "corrupted" ? (
                        <StatusBadge tone="danger" label="Corrompido" />
                      ) : p.health === "missing" ? (
                        <StatusBadge tone="warning" label="Pasta ausente" />
                      ) : !p.isOrphan ? (
                        <StatusBadge
                          tone={p.health === "healthy" ? "success" : "warning"}
                          label={p.health === "healthy" ? "Ativo" : healthMeta.label}
                        />
                      ) : null}
                    </div>

                    <div className={styles.rowActions} role="cell">
                      {p.health === "corrupted" && !p.readOnly ? (
                        <Button
                          className={styles.compactBtn}
                          disabled={busy}
                          onClick={() => void onRepairSinglePrefix(p.path)}
                        >
                          Reparar
                        </Button>
                      ) : p.isOrphan && !p.readOnly ? (
                        <Button
                          className={styles.compactBtn}
                          disabled={busy}
                          onClick={() => {
                            setLinkPickerTarget(p);
                            setLinkGameName(availableGames[0]?.gameName ?? "");
                          }}
                        >
                          Vincular
                        </Button>
                      ) : (
                        <Button
                          className={styles.compactBtn}
                          disabled={busy}
                          onClick={() => void onOpenDir(p.path)}
                        >
                          Abrir
                        </Button>
                      )}

                      {!isSystemGlobal ? (
                        <ActionMenu
                          ariaLabel={`Mais ações para ${p.name}`}
                          items={[
                            {
                              id: "open",
                              label: "Abrir pasta",
                              disabled: busy,
                              onSelect: () => void onOpenDir(p.path),
                            },
                            ...(p.readOnly
                              ? [
                                  {
                                    id: "clone",
                                    label: "Clonar para biblioteca…",
                                    disabled: busy || posixLibraries.length === 0,
                                    onSelect: () => {
                                      setCloneTarget(p);
                                      setCloneName(`${p.name}-clone`);
                                    },
                                  },
                                ]
                              : []),
                            ...(!p.readOnly && primaryLinkedGame
                              ? [
                                  {
                                    id: "switch",
                                    label: "Trocar ambiente…",
                                    disabled: busy,
                                    onSelect: () =>
                                      setAssignState({
                                        game: {
                                          gameName: primaryLinkedGame.gameName,
                                          launcher: primaryLinkedGame.launcher,
                                          appId: primaryLinkedGame.appId,
                                        },
                                        currentPrefix: p,
                                        targetPrefixPath: p.path,
                                      }),
                                  },
                                ]
                              : []),
                            ...(!p.readOnly
                              ? [
                                  {
                                    id: "quarantine",
                                    label: "Mover para quarentena…",
                                    danger: true,
                                    dividerBefore: true,
                                    disabled: busy,
                                    description: "Faz backup dos arquivos antes",
                                    onSelect: () => setRemoveTarget(p),
                                  },
                                ]
                              : []),
                          ]}
                        />
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <div className={styles.footerNote}>
          <span>
            {`Mostrando ${filteredPrefixes.length} de ${pluralize(prefixes.length, "prefixo", "prefixos")} · Descoberta sob demanda.`}
          </span>
          <span>
            Launchers externos (Heroic, Lutris, Bottles, Hydra) em modo somente leitura.
          </span>
        </div>
      </Panel>

      {createModalOpen ? (
        <div
          className={styles.modalOverlay}
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget && !busy) onCloseCreateModal();
          }}
        >
          <form
            className={styles.modal}
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-prefix-title"
            onSubmit={(e) => {
              e.preventDefault();
              if (!createLibraryId || !createName.trim()) return;
              const matched = availableGames.find((g) => g.gameName === createBindGame);
              void Promise.resolve(
                onCreatePrefix({
                  libraryId: createLibraryId,
                  name: createName.trim(),
                  bindGameName: createBindGame.trim() || null,
                  bindLauncher: matched?.launcher ?? null,
                  bindAppId: matched?.appId ?? null,
                }),
              ).then(() => {
                setCreateName("");
                setCreateBindGame("");
                onCloseCreateModal();
              });
            }}
          >
            <h2 id="create-prefix-title" className={styles.modalTitle}>
              Novo prefixo isolado
            </h2>

            {posixLibraries.length === 0 ? (
              <Callout tone="warning">
                Nenhuma biblioteca POSIX online com <code>prefixes/</code> habilitado encontrada.
                Adicione um disco ext4/btrfs em Armazenamento primeiro.
              </Callout>
            ) : (
              <>
                <label className={styles.field}>
                  <span className={styles.fieldLabel}>Biblioteca de destino</span>
                  <select
                    className={styles.fieldInput}
                    value={createLibraryId}
                    onChange={(e) => setCreateLibraryId(e.target.value)}
                  >
                    {posixLibraries.map((lib) => (
                      <option key={lib.id} value={lib.id}>
                        {`${lib.label} (${lib.filesystem ?? "POSIX"})`}
                      </option>
                    ))}
                  </select>
                </label>

                <label className={styles.field}>
                  <span className={styles.fieldLabel}>Nome do prefixo ou jogo</span>
                  <input
                    type="text"
                    className={styles.fieldInput}
                    placeholder="Ex.: nome-do-jogo"
                    value={createName}
                    onChange={(e) => setCreateName(e.target.value)}
                  />
                </label>

                {availableGames.length > 0 ? (
                  <label className={styles.field}>
                    <span className={styles.fieldLabel}>Vincular a um jogo (opcional)</span>
                    <select
                      className={styles.fieldInput}
                      value={createBindGame}
                      onChange={(e) => setCreateBindGame(e.target.value)}
                    >
                      <option value="">Não vincular agora</option>
                      {availableGames.map((g) => (
                        <option key={`${g.launcher}-${g.gameName}`} value={g.gameName}>
                          {g.gameName}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
              </>
            )}

            <div className={styles.modalFooter}>
              <Button disabled={busy} onClick={onCloseCreateModal}>
                Cancelar
              </Button>
              <Button
                type="submit"
                tone="accent"
                disabled={busy || posixLibraries.length === 0 || !createName.trim()}
              >
                Criar prefixo
              </Button>
            </div>
          </form>
        </div>
      ) : null}

      {cloneTarget ? (
        <div
          className={styles.modalOverlay}
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget && !busy) setCloneTarget(null);
          }}
        >
          <form
            className={styles.modal}
            role="dialog"
            aria-modal="true"
            aria-labelledby="clone-prefix-title"
            onSubmit={(e) => {
              e.preventDefault();
              if (!cloneLibraryId || !cloneName.trim()) return;
              void Promise.resolve(
                onClonePrefix({
                  sourcePrefixPath: cloneTarget.path,
                  targetLibraryId: cloneLibraryId,
                  newName: cloneName.trim(),
                }),
              ).then(() => {
                setCloneTarget(null);
                setCloneName("");
              });
            }}
          >
            <h2 id="clone-prefix-title" className={styles.modalTitle}>
              Clonar prefixo — {cloneTarget.name}
            </h2>
            <label className={styles.field}>
              <span className={styles.fieldLabel}>Biblioteca de destino (POSIX)</span>
              <select
                className={styles.fieldInput}
                value={cloneLibraryId}
                onChange={(e) => setCloneLibraryId(e.target.value)}
              >
                {posixLibraries.map((lib) => (
                  <option key={lib.id} value={lib.id}>
                    {`${lib.label} (${lib.filesystem ?? "POSIX"})`}
                  </option>
                ))}
              </select>
            </label>
            <label className={styles.field}>
              <span className={styles.fieldLabel}>Nome do novo prefixo</span>
              <input
                type="text"
                className={styles.fieldInput}
                value={cloneName}
                onChange={(e) => setCloneName(e.target.value)}
              />
            </label>
            <div className={styles.modalFooter}>
              <Button disabled={busy} onClick={() => setCloneTarget(null)}>
                Cancelar
              </Button>
              <Button
                type="submit"
                tone="accent"
                disabled={busy || !cloneLibraryId || !cloneName.trim()}
              >
                Clonar prefixo
              </Button>
            </div>
          </form>
        </div>
      ) : null}

      {linkPickerTarget ? (
        <div
          className={styles.modalOverlay}
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget && !busy) setLinkPickerTarget(null);
          }}
        >
          <form
            className={styles.modal}
            role="dialog"
            aria-modal="true"
            aria-labelledby="link-prefix-title"
            onSubmit={(e) => {
              e.preventDefault();
              const clean = linkGameName.trim();
              if (!clean) return;
              const matched = availableGames.find((g) => g.gameName === clean);
              setAssignState({
                game: matched ?? { gameName: clean, launcher: "steam" },
                currentPrefix: null,
                targetPrefixPath: linkPickerTarget.path,
              });
              setLinkPickerTarget(null);
            }}
          >
            <h2 id="link-prefix-title" className={styles.modalTitle}>
              Vincular prefixo — {linkPickerTarget.name}
            </h2>
            <label className={styles.field}>
              <span className={styles.fieldLabel}>Jogo que usará este prefixo</span>
              {availableGames.length > 0 ? (
                <select
                  className={styles.fieldInput}
                  value={linkGameName}
                  onChange={(e) => setLinkGameName(e.target.value)}
                >
                  {availableGames.map((g) => (
                    <option key={`${g.launcher}-${g.gameName}`} value={g.gameName}>
                      {g.gameName}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  className={styles.fieldInput}
                  placeholder="Nome exato do jogo"
                  value={linkGameName}
                  onChange={(e) => setLinkGameName(e.target.value)}
                />
              )}
            </label>
            <div className={styles.modalFooter}>
              <Button disabled={busy} onClick={() => setLinkPickerTarget(null)}>
                Cancelar
              </Button>
              <Button type="submit" tone="accent" disabled={!linkGameName.trim()}>
                Continuar…
              </Button>
            </div>
          </form>
        </div>
      ) : null}

      {assignState && snapshot ? (
        <PrefixAssignSheet
          game={assignState.game}
          snapshot={snapshot}
          currentPrefix={assignState.currentPrefix}
          initialMode={
            assignState.currentPrefix?.origin === "memcard_library"
              ? "isolated_library"
              : assignState.currentPrefix?.origin === "steam_compatdata"
                ? "steam_auto"
                : "shared_existing"
          }
          initialTargetPrefixPath={assignState.targetPrefixPath}
          busy={busy}
          onCancel={() => setAssignState(null)}
          onSubmit={async (input) => {
            await onAssignGame(input);
            setAssignState(null);
          }}
        />
      ) : null}

      {removeTarget ? (
        <PrefixRemoveDialog
          prefix={removeTarget}
          busy={busy}
          onCancel={() => setRemoveTarget(null)}
          onConfirm={async (action, ack) => {
            await onRemovePrefix(removeTarget.path, action, ack);
            setRemoveTarget(null);
          }}
        />
      ) : null}
    </div>
  );
}
