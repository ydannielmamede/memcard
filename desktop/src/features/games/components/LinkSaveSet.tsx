import { useEffect, useState } from "react";
import { Button } from "../../../components/ui/Button";
import { ConfirmDialog } from "../../../components/ui/ConfirmDialog";
import { Panel } from "../../../components/ui/Panel";
import { normalizeCommandError, tauriClient, type LinkedSaveSet } from "../../../services/tauriClient";
import styles from "../GameDetailPage.module.css";

type Target = Pick<LinkedSaveSet, "agent" | "game"> & { gameId: number; root: string; extraRoots?: string[] };

export function LinkSaveSet({ agent, game, gameId, root, extraRoots = [] }: Target) {
  const paths = [root, ...extraRoots];
  const multiple = paths.length > 1;
  const foldersOk = paths.length <= 16 && new Set(paths).size === paths.length
    && paths.every((path) => path.startsWith("/")) && (!multiple || agent === "pc");
  const label = multiple ? "Vincular pastas" : "Vincular pasta";
  const [linked, setLinked] = useState<LinkedSaveSet | null>(null);
  const [profile, setProfile] = useState("default");
  const [player, setPlayer] = useState("default");
  const [format, setFormat] = useState("raw-v1");
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(true);
  const valid = [profile, player].every((value) => /^[a-z0-9][a-z0-9_-]{0,63}$/.test(value));
  useEffect(() => {
    let current = true;
    void tauriClient.listSaveSets().then((rows) => {
      if (current) setLinked(rows?.find((item) => item.agent === agent && item.game === game) ?? null);
    }).catch((err) => {
      if (current) setError(normalizeCommandError(err).message);
    }).finally(() => { if (current) setBusy(false); });
    return () => { current = false; };
  }, [agent, game]);

  async function link() {
    if (busy || !valid || !foldersOk || linked) return;
    setBusy(true);
    setError("");
    try {
      const item = { agent, game, profile, player };
      await tauriClient.linkSaveSet({ ...item, gameId, root, format, ...(multiple ? { extraRoots } : {}) });
      setLinked(item);
    } catch (err) {
      setError(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
      setConfirm(false);
    }
  }

  return (
    <Panel className={styles.policyCard}>
      <details>
        <summary>Vincular progresso entre aparelhos · {agent === "pc" ? "PC" : "Recompilado"} · Piloto</summary>
        {linked ? (
          <p role="status">Vinculado a {linked.player} · {linked.profile}. Compare as cópias em Pendências.</p>
        ) : (
          <div style={{ display: "grid", gap: 10, marginTop: 12, overflowWrap: "anywhere" }}>
            <p>{game}</p>
            <ol>{paths.map((path, i) => <li key={i}>{path}</li>)}</ol>
            {multiple && <p>Confira se as pastas estão na mesma ordem nos dois PCs. A primeira corresponde à primeira do outro PC e assim por diante.</p>}
            {!foldersOk && <p role="alert">Confira os caminhos completos. Use até 16 pastas distintas no PC e uma no recompilado.</p>}
            <p className={styles.meta}>
              Use pastas exclusivas deste jogo e o mesmo jogador, perfil e formato nos dois aparelhos.
              Guarde uma cópia separada e feche o jogo antes de vincular.
            </p>
            <label className={styles.policyField}>
              Jogador
              <input value={player} className={styles.retentionInput} onChange={(e) => setPlayer(e.target.value)} />
            </label>
            <label className={styles.policyField}>
              Perfil
              <input value={profile} className={styles.retentionInput} onChange={(e) => setProfile(e.target.value)} />
            </label>
            {!valid && <p role="alert">Comece com letra minúscula ou número. Use até 64 letras de a a z, números, hífen ou sublinhado.</p>}
            <label className={styles.policyField}>
              Formato
              <select value={format} onChange={(e) => setFormat(e.target.value)}>
                <option value="raw-v1">Arquivos compatíveis</option>
                <option value="retroarch-sram-v1">RetroArch · SRAM</option>
                <option value="jksv-v1">JKSV</option>
              </select>
            </label>
            <Button disabled={busy || !valid || !foldersOk} onClick={() => setConfirm(true)}>{label}…</Button>
            {error && <p role="alert">{error}</p>}
          </div>
        )}
      </details>
      <ConfirmDialog open={confirm} busy={busy} title={multiple ? "Usar estas pastas no piloto?" : "Usar esta pasta no piloto?"}
        description={`${game} · ${player} · ${profile} · ${format} · ${paths.join(" · ")}`}
        consequence="A próxima sincronização poderá transferir todos os arquivos das pastas indicadas. Este jogo passará a usar conjuntos em lugar do WebDAV. Não há conversão de saves."
        confirmLabel={label} onConfirm={() => void link()} onCancel={() => setConfirm(false)} />
    </Panel>
  );
}
