import { useEffect, useState } from "react";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Tag } from "../../components/ui/Tag";
import { pluralize } from "../../services/formatters";
import type {
  GamePrefixBindingDto,
  PrefixEntryDto,
  ProtonToolDto,
} from "../../services/types";
import {
  formatPrefixBytes,
  healthBadgeMeta,
  prefixModeLabel,
  protonDisplayLabel,
} from "./prefixFormat";
import { ProtonToolPicker } from "./ProtonToolPicker";
import styles from "./GamePrefixCard.module.css";

type GamePrefixCardProps = {
  prefix: PrefixEntryDto | null;
  binding: GamePrefixBindingDto | null;
  protonLabel: string;
  isOverride: boolean;
  srmDefaultProton: string | null;
  protonTools?: readonly ProtonToolDto[];
  currentProtonTool?: string | null;
  steamRunning?: boolean;
  busy?: boolean;
  onOpenDir?: (prefixPath: string) => void;
  onRepair?: (prefixPath: string) => void;
  onChangePrefix: () => void;
  onQuickChangeProton?: (protonTool: string | null, closeSteamFirst: boolean) => Promise<void> | void;
};

export function GamePrefixCard({
  prefix,
  binding,
  protonLabel,
  isOverride,
  srmDefaultProton,
  protonTools = [],
  currentProtonTool = null,
  steamRunning = false,
  busy = false,
  onOpenDir,
  onRepair,
  onChangePrefix,
  onQuickChangeProton,
}: GamePrefixCardProps) {
  const mode = binding?.mode ?? (prefix?.origin === "memcard_library" ? "isolated_library" : "steam_auto");
  const health = prefix ? healthBadgeMeta(prefix.health) : null;
  const canOpen = Boolean(prefix && onOpenDir);
  const canRepair = Boolean(prefix && !prefix.readOnly && prefix.health === "corrupted" && onRepair);
  const canQuickProton = Boolean(onQuickChangeProton && protonTools.length > 0);
  const [quickOpen, setQuickOpen] = useState(false);
  const [draftProton, setDraftProton] = useState<string | null>(currentProtonTool ?? null);

  useEffect(() => {
    setDraftProton(currentProtonTool ?? null);
  }, [currentProtonTool]);

  const normalizedDraft = (draftProton ?? "").trim() || null;
  const normalizedCurrent = (currentProtonTool ?? "").trim() || null;
  const protonChanged = normalizedDraft !== normalizedCurrent;

  const submitQuickProton = async (closeSteamFirst: boolean) => {
    if (!onQuickChangeProton || !protonChanged) return;
    await onQuickChangeProton(normalizedDraft, closeSteamFirst);
    setQuickOpen(false);
  };

  return (
    <section className={styles.card} aria-label="Prefixo e compatibilidade">
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <ActionIcon name="layers" size={17} />
          <h2 className={styles.title}>Ambiente Windows e compatibilidade</h2>
          {health ? (
            <StatusBadge
              tone={prefix?.health === "healthy" ? "success" : "warning"}
              label={prefix?.health === "healthy" ? "Ativo" : health.label}
            />
          ) : (
            <StatusBadge tone="neutral" label="Não detectado" />
          )}
          {isOverride ? <Tag tone="info">Sobrescrita</Tag> : null}
          {binding?.pendingApply ? <StatusBadge tone="warning" label="Pendente Steam" /> : null}
        </div>

        <div className={styles.actions}>
          {canOpen ? (
            <Button
              className={styles.compactBtn}
              disabled={busy}
              onClick={() => onOpenDir?.(prefix!.path)}
            >
              Abrir pasta
            </Button>
          ) : null}
          {canRepair ? (
            <Button
              className={styles.compactBtn}
              disabled={busy}
              onClick={() => onRepair?.(prefix!.path)}
            >
              Reparar
            </Button>
          ) : null}
          {canQuickProton ? (
            <Button
              className={styles.compactBtn}
              disabled={busy}
              onClick={() => {
                setDraftProton(currentProtonTool ?? null);
                setQuickOpen((v) => !v);
              }}
            >
              Trocar só Proton
            </Button>
          ) : null}
          <Button
            className={styles.compactBtn}
            disabled={busy}
            onClick={onChangePrefix}
          >
            Trocar prefixo…
          </Button>
        </div>
      </div>

      <div className={styles.grid}>
        <div className={styles.tile}>
          <span className={styles.tileLabel}>Modo atual</span>
          <span className={styles.tileValue}>{prefixModeLabel(mode)}</span>
          <span className={mode === "isolated_library" ? styles.tileHintOk : styles.tileHintMuted}>
            {mode === "isolated_library"
              ? "Independente do AppID"
              : mode === "shared_existing"
                ? "Reutiliza prefixo existente"
                : "Gerenciado pela Steam"}
          </span>
        </div>

        <div className={styles.tile}>
          <span className={styles.tileLabel}>Caminho em disco</span>
          <span className={styles.tileValueMono} title={prefix?.path ?? undefined}>
            {prefix?.path ?? "Criado ao iniciar pela Steam"}
          </span>
          <span
            className={
              prefix?.supportsPosix === false ? styles.tileHintWarn : styles.tileHintOk
            }
          >
            {prefix
              ? `${prefix.libraryLabel ? `${prefix.libraryLabel} · ` : ""}${prefix.filesystem ?? "POSIX"} ${prefix.supportsPosix ? "✓" : "⚠"}`
              : "Aguardando detecção"}
          </span>
        </div>

        <div className={styles.tile}>
          <span className={styles.tileLabel}>Versão do Proton</span>
          <span className={styles.tileValue}>{protonLabel}</span>
          <span className={isOverride ? styles.tileHintInfo : styles.tileHintMuted}>
            {isOverride
              ? srmDefaultProton
                ? `Sobrescreve padrão SRM (${srmDefaultProton})`
                : "Sobrescrita deste jogo"
              : srmDefaultProton
                ? "Herdado do parser SRM"
                : "Padrão global da Steam"}
          </span>
        </div>

        <div className={styles.tile}>
          <span className={styles.tileLabel}>Arquivos de usuário no prefixo</span>
          <span className={styles.tileValue}>
            {prefix
              ? `${pluralize(prefix.saveFileCount, "arquivo", "arquivos")}${prefix.sizeBytes !== null ? ` · ${formatPrefixBytes(prefix.sizeBytes)}` : ""}`
              : "—"}
          </span>
          <span className={styles.tileHintMuted}>
            Detectados na pasta de usuário do ambiente Windows
          </span>
        </div>
      </div>

      {quickOpen && canQuickProton ? (
        <div className={styles.quickProtonBar} role="region" aria-label="Trocar somente o Proton">
          <div className={styles.quickProtonTop}>
            <div className={styles.quickProtonPicker}>
              <ProtonToolPicker
                tools={protonTools}
                value={draftProton}
                onChange={setDraftProton}
                allowInherit
                inheritedLabel={
                  srmDefaultProton ? protonDisplayLabel(srmDefaultProton, protonTools) : null
                }
                disabled={busy}
                ariaLabel="Selecionar versão rápida do Proton"
              />
            </div>
            <div className={styles.quickProtonActions}>
              {steamRunning ? (
                <>
                  <Button
                    className={styles.compactBtn}
                    disabled={busy || !protonChanged}
                    onClick={() => void submitQuickProton(false)}
                  >
                    Enfileirar na Steam
                  </Button>
                  <Button
                    tone="accent"
                    className={styles.compactBtn}
                    disabled={busy || !protonChanged}
                    onClick={() => void submitQuickProton(true)}
                  >
                    {busy ? "Aplicando…" : "Fechar Steam e aplicar"}
                  </Button>
                </>
              ) : (
                <Button
                  tone="accent"
                  className={styles.compactBtn}
                  disabled={busy || !protonChanged}
                  onClick={() => void submitQuickProton(false)}
                >
                  {busy ? "Aplicando…" : "Aplicar só Proton"}
                </Button>
              )}
              <Button
                className={styles.compactBtn}
                disabled={busy}
                onClick={() => setQuickOpen(false)}
              >
                Cancelar
              </Button>
            </div>
          </div>
          <p className={styles.quickProtonHint}>
            Altera somente o Proton (CompatToolMapping). Prefixo, saves e Auto Sync não são modificados.
          </p>
        </div>
      ) : null}

      {prefix?.launchOptionsPreview ? (
        <div className={styles.commandStrip}>
          <code className={styles.commandCode} title={prefix.launchOptionsPreview}>
            {prefix.launchOptionsPreview}
          </code>
          {prefix.launchOptionsSource ? (
            <span className={styles.commandSource}>{prefix.launchOptionsSource}</span>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
