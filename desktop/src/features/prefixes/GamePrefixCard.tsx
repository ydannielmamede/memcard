import { ActionIcon } from "../../components/ui/ActionIcon";
import { Button } from "../../components/ui/Button";
import { Tag } from "../../components/ui/Tag";
import type {
  GamePrefixBindingDto,
  PrefixEntryDto,
} from "../../services/types";
import {
  formatPrefixBytes,
  healthBadgeMeta,
  prefixModeLabel,
} from "./prefixFormat";
import styles from "./GamePrefixCard.module.css";

type GamePrefixCardProps = {
  prefix: PrefixEntryDto | null;
  binding: GamePrefixBindingDto | null;
  protonLabel: string;
  isOverride: boolean;
  srmDefaultProton: string | null;
  busy?: boolean;
  onOpenDir?: (prefixPath: string) => void;
  onRepair?: (prefixPath: string) => void;
  onChangePrefix: () => void;
};

export function GamePrefixCard({
  prefix,
  binding,
  protonLabel,
  isOverride,
  srmDefaultProton,
  busy = false,
  onOpenDir,
  onRepair,
  onChangePrefix,
}: GamePrefixCardProps) {
  const mode = binding?.mode ?? (prefix?.origin === "memcard_library" ? "isolated_library" : "steam_auto");
  const health = prefix ? healthBadgeMeta(prefix.health) : null;
  const canOpen = Boolean(prefix && onOpenDir);
  const canRepair = Boolean(prefix && !prefix.readOnly && prefix.health === "corrupted" && onRepair);

  return (
    <section className={styles.card} aria-label="Prefixo e compatibilidade">
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <ActionIcon name="layers" size={17} />
          <h2 className={styles.title}>Prefixo e compatibilidade</h2>
          {health ? (
            <Tag tone={health.tone}>
              {prefix?.health === "healthy" ? "✓ " : "⚠ "}
              {health.label}
            </Tag>
          ) : (
            <Tag tone="neutral">Sem prefixo detectado</Tag>
          )}
          {isOverride ? <Tag tone="info">Sobrescrita</Tag> : null}
          {binding?.pendingApply ? <Tag tone="warning">◷ Pendente Steam</Tag> : null}
        </div>

        <div className={styles.actions}>
          {canOpen ? (
            <Button
              className={styles.compactBtn}
              disabled={busy}
              onClick={() => onOpenDir?.(prefix!.path)}
            >
              Abrir drive_c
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
          <span className={styles.tileLabel}>Saves vinculados</span>
          <span className={styles.tileValue}>
            {prefix
              ? `${prefix.saveFileCount} arquivo(s)${prefix.sizeBytes !== null ? ` · ${formatPrefixBytes(prefix.sizeBytes)}` : ""}`
              : "—"}
          </span>
          <span className={styles.tileHintMuted}>
            Ludusavi e pc-save-sync
          </span>
        </div>
      </div>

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
