import { useEffect, useState } from "react";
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
      // Usuário pode digitar o caminho manualmente se o diálogo nativo não estiver disponível.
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
          <h2 className={styles.sectionTitle}>Configuração (switch-sync.json e rclone)</h2>
          <p className={styles.sectionDescription}>
            Configure o remote <code>{status?.remoteName ?? "memcard-jksv"}:</code>, o perfil JKSV,
            pastas de emuladores (auto-casadas por Title ID) e mapeamentos manuais de recomps.
          </p>
        </div>
        <Tag tone={status?.rcloneRemoteConfigured ? "success" : "warning"}>
          {status?.rcloneRemoteConfigured
            ? `✓ Remote ${status.remoteName}: pronto`
            : `△ Remote ${status?.remoteName ?? "memcard-jksv"}: pendente`}
        </Tag>
      </div>

      <div className={styles.itemCard}>
        <div className={styles.inlineRow}>
          <Tag tone={webdav ? "success" : "warning"}>
            {webdav ? `WebDAV salvo: ${webdav.username}` : "WebDAV não conectado"}
          </Tag>
          {webdav ? (
            <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
              <input
                type="checkbox"
                checked={provisionRemote}
                onChange={(e) => setProvisionRemote(e.target.checked)}
              />
              Configurar remote <code>{status?.remoteName ?? "memcard-jksv"}:</code>{" "}
              automaticamente usando o WebDAV salvo
            </label>
          ) : (
            <LinkButton to="/integrations" className={styles.actionButton}>
              Conectar WebDAV em Outras integrações
            </LinkButton>
          )}
        </div>
      </div>

      <div className={styles.formGrid}>
        <label className={styles.field}>
          <span>Perfil JKSV global (opcional)</span>
          <input
            type="text"
            className={styles.input}
            placeholder="Todos (mais recente)"
            value={jksvProfile}
            onChange={(e) => setJksvProfile(e.target.value)}
          />
        </label>
        <label className={styles.field}>
          <span>Política inicial de conflito</span>
          <select
            className={styles.select}
            value={policy}
            onChange={(e) => setPolicy(e.target.value)}
          >
            <option value="newest">Mais recente (newest)</option>
            <option value="switch">Priorizar Switch (switch)</option>
            <option value="pc">Priorizar PC (pc)</option>
            <option value="ask">Perguntar / registrar conflito (ask)</option>
          </select>
        </label>
      </div>

      <div className={styles.checkboxRow}>
        <label className={styles.checkboxLabel}>
          <input
            type="checkbox"
            checked={autoDiscoverRecomps}
            onChange={(e) => setAutoDiscoverRecomps(e.target.checked)}
          />
          Auto-descobrir recomps no PC
        </label>
        <label className={styles.checkboxLabel}>
          <input
            type="checkbox"
            checked={wrapEmulators}
            onChange={(e) => setWrapEmulators(e.target.checked)}
          />
          Envolver emuladores ao instalar wrappers
        </label>
      </div>

      <div className={styles.subSection}>
        <div className={styles.inlineRow}>
          <h3 className={styles.subTitle}>Pastas de emuladores ({emulatorRoots.length})</h3>
          {status?.detectedEmulators.map((preset) => (
            <Button
              key={preset.rootDir}
              disabled={busy}
              onClick={() => addPreset(preset)}
            >
              + {preset.name} (detectado)
            </Button>
          ))}
          <Button disabled={busy} onClick={addEmptyEmulator}>
            + Adicionar emulador
          </Button>
        </div>

        {emulatorRoots.length === 0 ? (
          <p className={styles.sectionDescription}>
            Nenhuma pasta de emulador configurada ainda. Adicione Eden, Sudachi, Citron ou Yuzu
            para casar automaticamente todos os saves de <code>/jksv/</code> via Title ID.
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
                  placeholder="~/.local/share/eden/nand/user/save/0000000000000000"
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
                <input
                  type="text"
                  aria-label={`Processos do emulador ${idx + 1}`}
                  className={`${styles.input} ${styles.grow}`}
                  placeholder="Processos (separados por vírgula, ex.: eden,yuzu)"
                  value={emu.processNames.join(", ")}
                  onChange={(e) =>
                    updateEmulator(idx, {
                      processNames: e.target.value
                        .split(",")
                        .map((p) => p.trim())
                        .filter(Boolean),
                    })
                  }
                />
                <label className={styles.checkboxLabel} style={{ fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={emu.createMissing}
                    onChange={(e) => updateEmulator(idx, { createMissing: e.target.checked })}
                  />
                  Criar pasta se faltar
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
          <h3 className={styles.subTitle}>Mapeamentos manuais ({manualGames.length})</h3>
          <Button disabled={busy} onClick={addManualGame}>
            + Adicionar jogo manual
          </Button>
        </div>
        {manualGames.length === 0 ? (
          <p className={styles.sectionDescription}>
            Opcional — use para Ryujinx ou recomps fora da descoberta automática.
          </p>
        ) : (
          manualGames.map((game, idx) => (
            <div key={`game-${idx}`} className={styles.itemCard}>
              <div className={styles.formGrid}>
                <input
                  type="text"
                  aria-label={`Nome do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Nome (ex.: Super Mario Odyssey)"
                  value={game.name}
                  onChange={(e) => updateManualGame(idx, { name: e.target.value })}
                />
                <input
                  type="text"
                  aria-label={`Pasta JKSV do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Pasta JKSV (ex.: Super Mario Odyssey)"
                  value={game.jksvFolder}
                  onChange={(e) => updateManualGame(idx, { jksvFolder: e.target.value })}
                />
                <input
                  type="text"
                  aria-label={`Perfil do jogo manual ${idx + 1}`}
                  className={styles.input}
                  placeholder="Perfil JKSV (opcional)"
                  value={game.jksvProfile}
                  onChange={(e) => updateManualGame(idx, { jksvProfile: e.target.value })}
                />
              </div>
              <div className={styles.inlineRow}>
                <input
                  type="text"
                  aria-label={`Pasta local do jogo manual ${idx + 1}`}
                  className={`${styles.input} ${styles.grow}`}
                  placeholder="/caminho/para/pasta/de/save"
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

      <div className={styles.agentActions}>
        <Button tone="accent" disabled={busy} onClick={handleSubmit}>
          Salvar configuração
        </Button>
      </div>
    </Panel>
  );
}
