import { useId, useState } from "react";
import { ActionIcon } from "../../components/ui/ActionIcon";
import { SettingsRow } from "../../components/ui/SettingsRow";
import { Button } from "../../components/ui/Button";
import { formatBytes, pluralize } from "../../services/formatters";
import type {
  GamePrefixBindingDto,
  PrefixEntryDto,
  ProtonToolDto,
} from "../../services/types";
import { isExternalOrigin, originBadgeMeta, prefixModeLabel } from "./prefixFormat";
import styles from "./GamePrefixCard.module.css";

type GamePrefixCardProps = {
  prefix: PrefixEntryDto | null;
  binding: GamePrefixBindingDto | null;
  protonLabel: string;
  isOverride: boolean;
  protonTools?: readonly ProtonToolDto[];
  currentProtonTool?: string | null;
  steamRunning?: boolean;
  busy?: boolean;
  onOpenDir?: (prefixPath: string) => void;
  onRepair?: (prefixPath: string) => void;
  onChangePrefix: () => void;
  onQuickChangeProton?: (protonTool: string | null, closeSteamFirst: boolean) => Promise<void> | void;
};

function environmentLabel(prefix: PrefixEntryDto | null, binding: GamePrefixBindingDto | null) {
  if (!prefix) return binding?.prefixPath ? "Pasta não encontrada" : "Nenhum ambiente detectado";
  if (prefix.health === "missing") return "Pasta não encontrada";
  if (isExternalOrigin(prefix.origin)) return originBadgeMeta(prefix.origin).shortLabel;
  if (binding?.mode === "shared_existing") return "Pasta compartilhada";
  if (prefix.origin === "memcard_library") {
    return prefix.libraryLabel ? `Pasta própria em ${prefix.libraryLabel}` : "Pasta própria na biblioteca";
  }
  return prefix.origin === "steam_compatdata" ? "Gerenciado pela Steam" : prefix.name;
}

export function GamePrefixCard({
  prefix,
  binding,
  protonLabel,
  isOverride,
  protonTools = [],
  currentProtonTool = null,
  steamRunning = false,
  busy = false,
  onOpenDir,
  onRepair,
  onChangePrefix,
  onQuickChangeProton,
}: GamePrefixCardProps) {
  const editorId = useId();
  const [quickOpen, setQuickOpen] = useState(false);
  const [draftProton, setDraftProton] = useState("");
  const current = currentProtonTool?.trim() || (isOverride && prefix?.protonTool) || "";
  const canQuickProton = onQuickChangeProton && (protonTools.length > 0 || Boolean(current));
  const selected = protonTools.find((tool) => tool.id === draftProton);
  const canApply = !busy && draftProton !== current;
  const path = prefix?.path ?? binding?.prefixPath;
  const missing = prefix?.health === "missing" || (!prefix && Boolean(path));
  const corrupted = prefix?.health === "corrupted";
  const canRepair = corrupted && !prefix.readOnly && onRepair;
  const external = prefix && isExternalOrigin(prefix.origin);
  const steamVersion = (external && !isOverride) || protonLabel === "Padrão Steam"
    ? "Padrão da Steam"
    : protonLabel;
  const mode = binding?.mode ?? (prefix?.origin === "memcard_library" ? "isolated_library" : "steam_auto");

  const submitQuickProton = async (closeSteamFirst: boolean) => {
    if (!onQuickChangeProton || !canApply) return;
    await onQuickChangeProton(draftProton || null, closeSteamFirst);
    setQuickOpen(false);
  };

  return (
    <section className={styles.card} aria-label="Compatibilidade">
      {binding?.pendingApply && (
        <p role="status" className={styles.pending}>
          <ActionIcon name="clock" size={18} />
          A mudança será aplicada quando a Steam fechar.
        </p>
      )}
      <SettingsRow
        icon="monitor"
        title="Ambiente Windows"
        actions={
          <>
            {canRepair && (
              <Button tone="warning" disabled={busy} onClick={() => onRepair(prefix.path)}>
                Reparar
              </Button>
            )}
            <Button disabled={busy} onClick={onChangePrefix}>Configurar ambiente…</Button>
          </>
        }
      >
        <p>
          {environmentLabel(prefix, binding)}
          {prefix?.protonSource === "external" && prefix.protonDisplayName && ` · ${prefix.protonDisplayName}`}
          {prefix?.readOnly && " · Somente leitura"}
        </p>
        {missing && <p className={styles.warning}>Confira se o disco está conectado.</p>}
        {corrupted && (
          <p className={styles.warning}>
            {prefix.readOnly
              ? "Há arquivos danificados. Repare o ambiente no aplicativo de origem."
              : "Há arquivos danificados neste ambiente."}
          </p>
        )}
        {prefix?.supportsPosix === false && (
          <p className={styles.warning}>Este disco pode impedir que o jogo funcione corretamente.</p>
        )}
      </SettingsRow>

      <SettingsRow
        icon="layers"
        title="Proton na Steam"
        actions={canQuickProton && (
          <Button
            aria-expanded={quickOpen}
            aria-controls={quickOpen ? editorId : undefined}
            disabled={busy}
            onClick={() => {
              setDraftProton(current);
              setQuickOpen(!quickOpen);
            }}
          >
            {quickOpen ? "Cancelar" : "Trocar versão"}
          </Button>
        )}
      >
        <p>
          {steamVersion}
          {isOverride && " · Só para este jogo"}
        </p>
        {prefix?.protonHealthy === false && (
          <p className={styles.warning}>A versão atual apresenta problemas. Escolha outra versão.</p>
        )}
      </SettingsRow>

      {quickOpen && canQuickProton && (
        <div id={editorId} className={styles.editor} role="region" aria-label="Trocar versão do Proton">
          <select
            aria-label="Versão do Proton"
            disabled={busy}
            value={draftProton}
            onChange={(event) => setDraftProton(event.target.value)}
          >
            <option value="">Padrão da Steam</option>
            {current && !protonTools.some((tool) => tool.id === current) && (
              <option value={current}>{current} (não encontrado)</option>
            )}
            {protonTools.map((tool) => (
              <option key={tool.id} value={tool.id}>
                {tool.displayName}{tool.healthy ? "" : " (com problemas)"}
              </option>
            ))}
          </select>
          {selected?.healthy === false && (
            <p className={styles.warning} role="alert">
              {selected.healthReason || "Esta versão apresenta problemas e pode impedir a abertura do jogo."}
            </p>
          )}
          <p>Esta troca mantém seus saves e o ambiente Windows.</p>
          <div className={styles.actions}>
            {steamRunning && (
              <Button disabled={!canApply} onClick={() => void submitQuickProton(false)}>
                Aplicar ao fechar a Steam
              </Button>
            )}
            <Button tone="accent" disabled={!canApply} onClick={() => void submitQuickProton(steamRunning)}>
              {busy ? "Aplicando…" : steamRunning ? "Fechar Steam e aplicar" : "Aplicar versão"}
            </Button>
          </div>
        </div>
      )}

      {path && (
        <details className={styles.technical}>
          <summary>
            Detalhes técnicos
            <ActionIcon name="chevron-down" size={16} />
          </summary>
          <dl>
            <dt>Pasta do ambiente</dt>
            <dd>
              <code>{path}</code>
              {prefix && onOpenDir && !missing && (
                <Button disabled={busy} onClick={() => onOpenDir(prefix.path)}>
                  <ActionIcon name="folder" size={16} /> Abrir pasta do ambiente
                </Button>
              )}
            </dd>
            {prefix && (
              <>
                {(!external || binding) && (
                  <>
                    <dt>Tipo de prefixo</dt>
                    <dd>{prefixModeLabel(mode)}</dd>
                  </>
                )}
                {prefix.filesystem && (
                  <>
                    <dt>Sistema de arquivos</dt>
                    <dd>
                      {prefix.filesystem} · {prefix.supportsPosix ? "Compatível com POSIX" : "Sem suporte a POSIX"}
                    </dd>
                  </>
                )}
                <dt>Arquivos do usuário</dt>
                <dd>{pluralize(prefix.saveFileCount, "arquivo", "arquivos")}</dd>
                {prefix.sizeBytes !== null && (
                  <>
                    <dt>Tamanho do ambiente</dt>
                    <dd>{formatBytes(prefix.sizeBytes)}</dd>
                  </>
                )}
                {prefix.healthReason && (
                  <>
                    <dt>Diagnóstico</dt>
                    <dd>{prefix.healthReason}</dd>
                  </>
                )}
                {prefix.launchOptionsPreview && (
                  <>
                    <dt>Opções de inicialização</dt>
                    <dd>
                      <code>{prefix.launchOptionsPreview}</code>
                      {prefix.launchOptionsSource}
                    </dd>
                  </>
                )}
              </>
            )}
          </dl>
        </details>
      )}
    </section>
  );
}
