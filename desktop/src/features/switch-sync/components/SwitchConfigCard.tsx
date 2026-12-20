import { useEffect, useState } from "react";
import { AdvancedDetails } from "../../../components/ui/AdvancedDetails";
import { Button, LinkButton } from "../../../components/ui/Button";
import { Panel } from "../../../components/ui/Panel";
import { Tag } from "../../../components/ui/Tag";
import { tauriClient } from "../../../services/tauriClient";
import type {
  SwitchAgentConfigInputDto,
  SwitchAgentStatusDto,
  SwitchEmulatorPresetDto,
  SwitchEmulatorRootInputDto,
  SwitchManualGameInputDto,
  WebDavProfileDto,
} from "../../../services/types";
import styles from "../SwitchSyncPage.module.css";

type SwitchConfigCardProps = {
  status: SwitchAgentStatusDto | null;
  webdav: WebDavProfileDto | null;
  busy: boolean;
  onSave: (config: SwitchAgentConfigInputDto) => Promise<void>;
};

export function SwitchConfigCard({ status, webdav, busy, onSave }: SwitchConfigCardProps) {
  const [jksvProfile, setJksvProfile] = useState("");
  const [policy, setPolicy] = useState("newest");
  const [autoDiscoverRecomps, setAutoDiscoverRecomps] = useState(false);
  const [wrapEmulators, setWrapEmulators] = useState(false);
  const [emulatorRoots, setEmulatorRoots] = useState<SwitchEmulatorRootInputDto[]>([]);
  const [manualGames, setManualGames] = useState<SwitchManualGameInputDto[]>([]);
  const [provisionRemote, setProvisionRemote] = useState(false);

  useEffect(() => {
    if (!status) return;
    setJksvProfile(status.jksvProfile);
    setPolicy(status.initialConflictPolicy || "newest");
    setAutoDiscoverRecomps(status.autoDiscoverRecomps);
    setWrapEmulators(status.wrapEmulators);
    setEmulatorRoots(
      status.emulatorSaveRoots.map((e) => ({
        name: e.name,
        rootDir: e.rootDir,
        processNames: e.processNames,
        createMissing: e.createMissing,
        enabled: e.enabled,
      })),
    );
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

  const addPreset = (preset: SwitchEmulatorPresetDto) => {
    const already = emulatorRoots.some(
      (item) => item.rootDir.trim().toLowerCase() === preset.rootDir.trim().toLowerCase(),
    );
    if (already) return;
    setEmulatorRoots((prev) => [
      ...prev,
      {
        name: preset.name,
        rootDir: preset.rootDir,
        processNames: preset.processNames,
        createMissing: true,
        enabled: true,
      },
    ]);
  };

  const addEmptyEmulator = () => {
    setEmulatorRoots((prev) => [
      ...prev,
      {
        name: "Emulador Switch",
        rootDir: "",
        processNames: [],
        createMissing: true,
        enabled: true,
      },
    ]);
  };

  const updateEmulator = (index: number, patch: Partial<SwitchEmulatorRootInputDto>) => {
    setEmulatorRoots((prev) =>
      prev.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    );
  };

  const removeEmulator = (index: number) => {
    setEmulatorRoots((prev) => prev.filter((_, i) => i !== index));
  };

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
      const picked = await tauriClient.pickSrmDirectory(current.trim() || undefined);
      if (picked) onSelect(picked);
    } catch {
      // Usuário pode digitar o caminho manualmente se o seletor nativo não estiver disponível.
    }
  };

  const handleSubmit = () => {
    const cleanEmus = emulatorRoots
      .map((e) => ({
        ...e,
        name: e.name.trim(),
        rootDir: e.rootDir.trim(),
        processNames: e.processNames.map((p) => p.trim()).filter(Boolean),
      }))
      .filter((e) => e.name && e.rootDir);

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
      wrapEmulators,
      initialConflictPolicy: policy,
      emulatorSaveRoots: cleanEmus,
      games: cleanGames,
      provisionRcloneRemote: provisionRemote && Boolean(webdav),
    });
  };

  return (
    <Panel className={styles.agentPanel}>
      <div className={styles.agentHeader}>
        <div className={styles.agentIdentity}>
          <h2 className={styles.sectionTitle}>Emuladores e preferências</h2>
          <p className={styles.sectionDescription}>
            Indique onde ficam os saves dos seus emuladores de Switch neste PC para encontrar seus
            jogos automaticamente.
          </p>
        </div>
        <Tag tone={status?.rcloneRemoteConfigured ? "success" : "warning"}>
          {status?.rcloneRemoteConfigured ? "✓ Conectado" : "△ Pendente"}
        </Tag>
      </div>

      <div className={styles.formGrid}>
        <label className={styles.field}>
          <span>Perfil padrão do Switch (opcional)</span>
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
            <option value="newest">Usar o mais recente</option>
            <option value="switch">Priorizar o Switch</option>
            <option value="pc">Priorizar este PC</option>
            <option value="ask">Perguntar antes</option>
          </select>
        </label>
      </div>

      <div className={styles.subSection}>
        <div className={styles.inlineRow}>
          <h3 className={styles.subTitle}>Emuladores de Switch neste PC ({emulatorRoots.length})</h3>
          {status?.detectedEmulators.map((preset) => (
            <Button
              key={preset.rootDir}
              disabled={busy}
              onClick={() => addPreset(preset)}
            >
              + {preset.name}
            </Button>
          ))}
          <Button disabled={busy} onClick={addEmptyEmulator}>
            + Adicionar emulador
          </Button>
        </div>

        {emulatorRoots.length === 0 ? (
          <p className={styles.sectionDescription}>
            Adicione Eden, Sudachi, Citron ou Yuzu para reconhecer seus jogos automaticamente. Se
            usa Ryujinx, adicione o jogo em <strong>Jogos adicionados manualmente</strong> abaixo.
          </p>
        ) : (
          emulatorRoots.map((emu, idx) => (
            <div key={`emu-${idx}`} className={styles.itemCard}>
              <div className={styles.inlineRow}>
                <input
                  type="text"
                  aria-label={`Nome do emulador ${idx + 1}`}
                  className={styles.input}
                  placeholder="Ex.: Eden"
                  value={emu.name}
                  onChange={(e) => updateEmulator(idx, { name: e.target.value })}
                />
                <input
                  type="text"
                  aria-label={`Pasta do emulador ${idx + 1}`}
                  className={`${styles.input} ${styles.grow}`}
                  placeholder="Pasta de saves do emulador"
                  value={emu.rootDir}
                  onChange={(e) => updateEmulator(idx, { rootDir: e.target.value })}
                />
                <Button
                  disabled={busy}
                  onClick={() =>
                    void pickDirectory(emu.rootDir, (chosen) =>
                      updateEmulator(idx, { rootDir: chosen }),
                    )
                  }
                >
                  Escolher pasta
                </Button>
              </div>
              <div className={styles.inlineRow}>
                <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={emu.createMissing}
                    onChange={(e) => updateEmulator(idx, { createMissing: e.target.checked })}
                  />
                  Criar pasta do jogo se ainda não existir
                </label>
                <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={emu.enabled}
                    onChange={(e) => updateEmulator(idx, { enabled: e.target.checked })}
                  />
                  Ativo
                </label>
                <Button disabled={busy} onClick={() => removeEmulator(idx)}>
                  Remover
                </Button>
              </div>
            </div>
          ))
        )}
      </div>

      <div className={styles.subSection}>
        <div className={styles.inlineRow}>
          <h3 className={styles.subTitle}>Jogos adicionados manualmente ({manualGames.length})</h3>
          <Button disabled={busy} onClick={addManualGame}>
            + Adicionar jogo
          </Button>
        </div>
        {manualGames.length === 0 ? (
          <p className={styles.sectionDescription}>
            Opcional — útil para Ryujinx ou saves em pastas personalizadas.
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
                  aria-label={`Pasta no Switch do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Nome da pasta no servidor"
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
                  placeholder="Pasta do save neste PC"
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
                  Escolher pasta
                </Button>
                <Button disabled={busy} onClick={() => removeManualGame(idx)}>
                  Remover
                </Button>
              </div>
            </div>
          ))
        )}
      </div>

      <AdvancedDetails title="Opções avançadas de conexão e descoberta">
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
            Configurar servidor de arquivos em Conectar
          </LinkButton>
        )}
        <div className={styles.checkboxRow}>
          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={autoDiscoverRecomps}
              onChange={(e) => setAutoDiscoverRecomps(e.target.checked)}
            />
            Procurar versões nativas de PC (recomps) automaticamente
          </label>
          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={wrapEmulators}
              onChange={(e) => setWrapEmulators(e.target.checked)}
            />
            Envolver atalhos de emuladores ao configurar wrappers
          </label>
        </div>
      </AdvancedDetails>

      <div className={styles.agentActions}>
        <Button tone="accent" disabled={busy} onClick={handleSubmit}>
          Salvar configuração
        </Button>
      </div>
    </Panel>
  );
}
