import { heroicPauseReason } from "../heroicStatus";
import { useRef, useState } from "react";
import { Button } from "../../../components/ui/Button";
import { tauriClient } from "../../../services/tauriClient";
import type { PcAgentStatusDto, PcConfiguredGameDto } from "../../../services/types";
import styles from "./ShortcutSetup.module.css";

type Game = PcConfiguredGameDto;
type Props = {
  agent?: PcAgentStatusDto | null;
  refresh: () => Promise<PcAgentStatusDto | null>;
};

function classify(game: Game) {
  if (!game.enabled || game.autoSyncDisabled || game.wrapperState === "pending_disable") return "manual";
  if (heroicPauseReason(game)) return "heroic";
  if (game.wrapped || game.wrapperState === "active" || game.wrapperState === "pending_steam_close") return "active";
  if (!game.path || !game.accessible || game.preRegistered) return "access";
  if (game.lastError || game.wrapperState === "error") return "review";
  if (game.launcher === "steam" && game.isNonSteam) return "ready";
  if (["desktop", "lutris"].includes(game.launcher)) return "ready";
  return "review";
}

function identity(game: Game) {
  return JSON.stringify([game.name, game.launcher, game.path, game.appId, game.customSavePaths]);
}

export function ShortcutSetup({ agent, refresh }: Props) {
  const [selection, setSelection] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState(false);
  const [progress, setProgress] = useState("");
  const [result, setResult] = useState<string[]>([]);
  const running = useRef(false);
  const games = agent?.games ?? [];
  const paused = games.filter((g) => classify(g) === "heroic");
  const ready = games.filter((g) => classify(g) === "ready");
  const access = games.filter((g) => classify(g) === "access");
  const review = games.filter((g) => classify(g) === "review");
  const selected = ready.filter((g) => selection.includes(identity(g)));
  if (!agent?.installed || (!paused.length && !ready.length && !access.length && !review.length && !progress && !result.length)) {
    return null;
  }

  function select(keys: string[]) {
    setSelection(keys);
    setReviewed(false);
  }

  async function activate() {
    if (running.current || !reviewed || !selected.length || agent?.activeGame) return;
    running.current = true;
    setResult([]);
    const requested = new Set<string>();
    try {
      for (const [index, game] of selected.entries()) {
        setProgress(`Configurando ${index + 1} de ${selected.length} · ${game.name}`);
        try {
          const op = await tauriClient.enableReviewedShortcut(game);
          if (op.status === "completed") requested.add(identity(game));
        } catch {
          // The authoritative state below distinguishes queued and failed shortcuts.
        }
      }
      const current = await refresh().catch(() => null);
      setResult(selected.map((game) => {
        const status = current?.games.find((g) => identity(g) === identity(game));
        if (!requested.has(identity(game)) || !status) return `${game.name} · Revise o atalho`;
        if (status.wrapperState === "pending_steam_close") return `${game.name} · Feche a Steam para concluir`;
        if (status.wrapped && !status.autoSyncDisabled) return `${game.name} · Atalho ativo`;
        return `${game.name} · Ativação sem confirmação`;
      }));
      select([]);
    } finally {
      setProgress("");
      running.current = false;
    }
  }

  return (
    <details className={styles.panel}>
      <summary>Sincronizar ao abrir e fechar {ready.length > 0 && `· ${ready.length} para configurar`}</summary>
      <div className={styles.body}>
        {ready.length > 0 && <>
          <p>Escolha os jogos que você abre pelo atalho do MemCard. Aguarde o jogo fechar antes de trocar de aparelho.</p>
          <fieldset disabled={Boolean(progress)}>
            <legend>Atalhos disponíveis</legend>
            {ready.length > 1 && <label>
              <input type="checkbox" checked={selected.length === ready.length}
                onChange={(e) => select(e.target.checked ? ready.map(identity) : [])} />
              Selecionar todos
            </label>}
            {ready.map((game) => {
              const key = identity(game);
              return <label key={key}>
                <input type="checkbox" checked={selection.includes(key)}
                  onChange={(e) => select(e.target.checked ? [...selection, key] : selection.filter((k) => k !== key))} />
                {game.name}
              </label>;
            })}
          </fieldset>
          {selected.length > 0 && <label>
            <input type="checkbox" checked={reviewed} disabled={Boolean(progress)}
              onChange={(e) => setReviewed(e.target.checked)} />
            Conferi que outra nuvem não sincroniza estes saves
          </label>}
          {agent.activeGame && <p>Feche {agent.activeGame} para configurar os atalhos.</p>}
          <Button tone="accent" disabled={!reviewed || !selected.length || Boolean(progress || agent.activeGame)}
            onClick={() => void activate()}>
            Ativar nos selecionados ({selected.length})
          </Button>
        </>}
        {paused.map((game) => <p key={identity(game)}>{game.name} · {heroicPauseReason(game)}</p>)}
        {access.length > 0 && <p>Confira o acesso à pasta de {access.map((g) => g.name).join(", ")}.</p>}
        {review.length > 0 && <p>Revise o atalho e a nuvem de cada jogo antes de ativar individualmente — {review.map((g) => g.name).join(", ")}.</p>}
        <div role="status" aria-live="polite">
          {progress || result.map((message) => <p key={message}>{message}</p>)}
        </div>
      </div>
    </details>
  );
}
