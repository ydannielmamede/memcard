import { useEffect, useState } from "react";
import { ActionIcon } from "../../../components/ui/ActionIcon";
import { AdvancedDetails } from "../../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { tauriClient } from "../../../services/tauriClient";
import type {
  SwitchAgentConfigInputDto,
  SwitchAgentStatusDto,
  SwitchManualGameInputDto,
  WebDavProfileDto,
} from "../../../services/types";
import styles from "../../switch-sync/SwitchSyncPage.module.css";

type SwitchConfigCardProps = {
  status: SwitchAgentStatusDto | null;
  webdav: WebDavProfileDto | null;
  busy: boolean;
  onSave: (config: SwitchAgentConfigInputDto) => Promise<void>;
};

export function SwitchConfigCard({ status, webdav, busy, onSave }: SwitchConfigCardProps) {
  const [jksvProfile, setJksvProfile] = useState("");
  const [policy, setPolicy] = useState("ask");
  const [autoDiscoverRecomps, setAutoDiscoverRecomps] = useState(true);
  const [manualGames, setManualGames] = useState<SwitchManualGameInputDto[]>([]);
  const [provisionRemote, setProvisionRemote] = useState(false);

  useEffect(() => {
    if (!status) return;
    setJksvProfile(status.jksvProfile);
    setPolicy(status.initialConflictPolicy || "ask");
    setAutoDiscoverRecomps(status.configExists ? status.autoDiscoverRecomps : true);
    setManualGames(
      status.games
        .filter((g) => g.source === "manual")
        .map((g) => ({
          name: g.name,
          jksvFolder: g.jksvFolder,
          localDir: g.localDir,
          jksvProfile: g.profile && g.profile !== status.jksvProfile ? g.profile : "",
        })),
    );
    setProvisionRemote(Boolean(webdav) && !status.rcloneRemoteConfigured);
  }, [status, webdav]);

  const addManualGame = () => {
    setManualGames((prev) => [
      ...prev,
      { name: "", jksvFolder: "", localDir: "", jksvProfile: "" },
    ]);
  };

  const updateManualGame = (index: number, patch: Partial<SwitchManualGameInputDto>) => {
    setManualGames((prev) =>
      prev.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    );
  };

  const removeManualGame = (index: number) => {
    setManualGames((prev) => prev.filter((_, i) => i !== index));
  };

  const pickDirectory = async (
    current: string,
    onSelect: (chosen: string) => void,
  ) => {
    try {
      const picked = await tauriClient.pickLocalDirectory(current.trim() || undefined);
      if (picked) onSelect(picked);
    } catch {
      // Usuário pode digitar o caminho manualmente se o seletor nativo não estiver disponível.
    }
  };

  const handleSubmit = () => {
    const cleanGames = manualGames
      .map((g) => ({
        name: g.name.trim(),
        jksvFolder: g.jksvFolder.trim(),
        localDir: g.localDir.trim(),
        jksvProfile: g.jksvProfile.trim(),
      }))
      .filter((g) => g.name && g.jksvFolder && g.localDir);

    void onSave({
      jksvProfile: jksvProfile.trim(),
      autoDiscoverRecomps,
      wrapEmulators: false,
      initialConflictPolicy: policy,
      emulatorSaveRoots: [],
      games: cleanGames,
      provisionRcloneRemote: provisionRemote && Boolean(webdav),
    });
  };

  return (
    <Panel className={styles.agentPanel}>
      <div className={styles.agentHeader}>
        <div className={styles.agentIdentity}>
          <h2 className={styles.sectionTitle}>Preferências de Nativos / Recompilados</h2>
          <p className={styles.sectionDescription}>
            Jogos nativos e recompilados rodam diretamente no Linux, sem Proton nem prefixo Wine.
            Os saves são sincronizados com o servidor preservando perfis existentes.
          </p>
        </div>
        <Tag tone={status?.rcloneRemoteConfigured ? "success" : "warning"}>
          {status?.rcloneRemoteConfigured ? "✓ Conectado" : "△ Pendente"}
        </Tag>
      </div>

      <label className={styles.checkboxLabel}>
        <input
          type="checkbox"
          checked={autoDiscoverRecomps}
          onChange={(e) => setAutoDiscoverRecomps(e.target.checked)}
        />
        Detectar jogos nativos e recompilados automaticamente nas pastas configuradas
      </label>

      <div className={styles.formGrid}>
        <label className={styles.field}>
          <span>Perfil padrão de saves (opcional)</span>
          <input
            type="text"
            className={styles.input}
            placeholder="Todos (mais recente)"
            value={jksvProfile}
            onChange={(e) => setJksvProfile(e.target.value)}
          />
        </label>
        <label className={styles.field}>
          <span>Quando houver diferença na 1ª sincronização</span>
          <select
            className={styles.select}
            value={policy}
            onChange={(e) => setPolicy(e.target.value)}
          >
            <option value="ask">Perguntar antes (recomendado)</option>
            <option value="switch">Priorizar a nuvem</option>
            <option value="pc">Priorizar este PC</option>
            <option value="newest">Mais recente por relógio (cuidado com relógio incorreto)</option>
          </select>
        </label>
      </div>

      <div className={styles.subSection}>
        <div className={styles.inlineRow}>
          <h3 className={styles.subTitle}>
            Nativos / Recompilados adicionados manualmente ({manualGames.length})
          </h3>
          <Button disabled={busy} onClick={addManualGame}>
            <ActionIcon name="plus" />
            Adicionar jogo nativo / recomp
          </Button>
        </div>
        {manualGames.length === 0 ? (
          <p className={styles.sectionDescription}>
            Opcional — use apenas se algum recomp não for detectado automaticamente.
          </p>
        ) : (
          manualGames.map((game, idx) => (
            <div key={`game-${idx}`} className={styles.itemCard}>
              <div className={styles.formGrid}>
                <input
                  type="text"
                  aria-label={`Nome do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Nome do jogo"
                  value={game.name}
                  onChange={(e) => updateManualGame(idx, { name: e.target.value })}
                />
                <input
                  type="text"
                  aria-label={`Pasta na nuvem do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Nome da pasta na nuvem (/jksv/)"
                  value={game.jksvFolder}
                  onChange={(e) => updateManualGame(idx, { jksvFolder: e.target.value })}
                />
                <input
                  type="text"
                  aria-label={`Perfil do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Perfil (opcional)"
                  value={game.jksvProfile}
                  onChange={(e) => updateManualGame(idx, { jksvProfile: e.target.value })}
                />
              </div>
              <div className={styles.inlineRow}>
                <input
                  type="text"
                  aria-label={`Pasta local do jogo manual ${idx + 1}`}
                  className={`${styles.input} ${styles.grow}`}
                  placeholder="Pasta do save neste PC (ex.: .../save/save_0)"
                  value={game.localDir}
                  onChange={(e) => updateManualGame(idx, { localDir: e.target.value })}
                />
                <Button
                  disabled={busy}
                  onClick={() =>
                    void pickDirectory(game.localDir, (chosen) =>
                      updateManualGame(idx, { localDir: chosen }),
                    )
                  }
                >
                  <ActionIcon name="folder" />
                  Escolher pasta
                </Button>
                <Button disabled={busy} onClick={() => removeManualGame(idx)}>
                  <ActionIcon name="trash" />
                  Remover
                </Button>
              </div>
            </div>
          ))
        )}
      </div>

      <AdvancedDetails title="Opções avançadas de conexão">
        {webdav ? (
          <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
            <input
              type="checkbox"
              checked={provisionRemote}
              onChange={(e) => setProvisionRemote(e.target.checked)}
            />
            Atualizar conexão de arquivos usando o endereço salvo em Conectar
          </label>
        ) : (
          <LinkButton to="/connect" className={styles.actionButton}>
            <ActionIcon name="plug" />
            Configurar servidor de arquivos em Conectar
          </LinkButton>
        )}
      </AdvancedDetails>

      <div className={styles.agentActions}>
        <Button tone="accent" disabled={busy} onClick={handleSubmit}>
          <ActionIcon name="check" />
          Salvar preferências
        </Button>
      </div>
    </Panel>
  );
}
