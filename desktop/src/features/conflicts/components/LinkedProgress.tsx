import { useEffect, useState } from "react";
import { Button } from "../../../components/ui/Button";
import { ConfirmDialog } from "../../../components/ui/ConfirmDialog";
import { Panel } from "../../../components/ui/Panel";
import { formatCleanBytes, formatDateTime } from "../../../services/formatters";
import {
  normalizeCommandError, tauriClient,
  type LinkedSaveSet, type SaveSetChoice, type SaveSetReview,
} from "../../../services/tauriClient";

const labels = {
  local: "Continuar deste PC",
  remote: "Continuar da nuvem",
  undo: "Desfazer escolha",
};

function Review({ item, canWrite }: { item: LinkedSaveSet; canWrite: boolean }) {
  const [versions, setVersions] = useState<SaveSetReview | null>(null);
  const [choice, setChoice] = useState<SaveSetChoice | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function compare() {
    setBusy(true);
    setVersions(null);
    setMessage("Conferindo as versões…");
    try {
      const result = await tauriClient.reviewSaveSet(item);
      setVersions(result);
      setMessage(result.action === "conflict" ? "Os dois aparelhos avançaram. Escolha onde continuar."
        : result.action === "confirm" ? "As duas cópias coincidem." : "Sincronização pendente. Feche o jogo e sincronize.");
    } catch (err) {
      setMessage(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!choice || !versions || !canWrite || busy) return;
    setBusy(true);
    try {
      await tauriClient.chooseSaveSet(item, choice, versions.review);
      setMessage("Versão confirmada neste PC. A próxima sincronização vai conferir os outros aparelhos.");
      setVersions(null);
    } catch (err) {
      setVersions(null);
      setMessage(normalizeCommandError(err).message);
    } finally {
      setChoice(null);
      setBusy(false);
    }
  }

  return (
    <Panel>
      <h2>{item.game} · {item.agent === "pc" ? "PC" : "Recompilado"}</h2>
      <p>Jogador {item.player} · Perfil {item.profile}</p>
      <Button disabled={busy} onClick={() => void compare()}>Comparar progresso</Button>
      <p role="status">{message}</p>
      {versions && <>
        <p>Este PC · {formatDateTime(new Date(versions.local_modified * 1000).toISOString())} · {formatCleanBytes(versions.local_bytes)}</p>
        <p>Nuvem · {versions.remote_name || `Aparelho ${versions.remote}`} · {formatDateTime(versions.uploaded)} · {formatCleanBytes(versions.remote_bytes)}</p>
        {versions.action === "conflict" && canWrite && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Button disabled={busy} onClick={() => setChoice("local")}>{labels.local}</Button>
            <Button disabled={busy} onClick={() => setChoice("remote")}>{versions.remote_name ? `Continuar de ${versions.remote_name}` : labels.remote}</Button>
          </div>
        )}
        {versions.undo && canWrite && (
          <Button disabled={busy} onClick={() => setChoice("undo")}>{labels.undo}</Button>
        )}
      </>}
      <ConfirmDialog
        open={choice !== null}
        title={choice ? labels[choice] : ""}
        description={choice === "undo"
          ? "A cópia anterior será restaurada neste PC e enviada como uma nova versão."
          : "O MemCard guarda a outra versão neste PC. Você pode desfazer enquanto o progresso não mudar."}
        consequence={`${item.game} · Perfil ${item.profile}`}
        confirmLabel="Confirmar escolha"
        busy={busy}
        onCancel={() => setChoice(null)}
        onConfirm={() => void apply()}
      />
    </Panel>
  );
}

export function LinkedProgress({ canWrite }: { canWrite: boolean }) {
  const [items, setItems] = useState<LinkedSaveSet[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void tauriClient.listSaveSets().then((rows) => {
      if (active && Array.isArray(rows)) setItems(rows);
    }).catch((err) => {
      if (active) setError(normalizeCommandError(err).message);
    });
    return () => { active = false; };
  }, []);
  if (error) return <p role="status">{error}</p>;
  return <>{items.map((item) => (
    <Review key={JSON.stringify(item)} item={item} canWrite={canWrite} />
  ))}</>;
}
