import { useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { useOptionalUiPrefs, type ThemeMode } from "../../app/providers/UiPrefs";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { Tag } from "../../components/ui/Tag";
import { ToggleSwitch } from "../../components/ui/ToggleSwitch";
import { ToolsDiagnosticsList } from "../../components/ui/ToolsDiagnosticsList";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  AuditEventDto,
  AutomationSettingsSnapshotDto,
  ServerDeviceDto,
  ServerTokenDto,
  SharedServerSettingsDto,
} from "../../services/types";
import { ActionHistoryPanel } from "./components/ActionHistoryPanel";
import { ApiTokensPanel } from "./components/ApiTokensPanel";
import { DevicesPrefsRow } from "./components/DevicesPrefsRow";
import { SessionRolePanel } from "./components/SessionRolePanel";
import { READ_ONLY_ALERT, resolveSettingsVariant } from "./mocks/settingsData";
import styles from "./SettingsPage.module.css";

type SettingsTab = "general" | "admin";

/** Configurações — Figma frames `3:397` (Geral) e `11:109` (Administração). */
export function SettingsPage({ variant: rawVariant }: { variant?: string }) {
  const variant = resolveSettingsVariant(rawVariant);
  const backend = useBackend();
  const uiPrefs = useOptionalUiPrefs();
  const isReadOnly = variant === "read-only";
  const { openDialog } = useDialog();
  const toast = useOptionalToast();

  const [activeTab, setActiveTab] = useState<SettingsTab>("general");
  const [devices, setDevices] = useState<ServerDeviceDto[]>([]);
  const [tokens, setTokens] = useState<ServerTokenDto[]>([]);
  const [shared, setShared] = useState<SharedServerSettingsDto | null>(null);
  const [audit, setAudit] = useState<AuditEventDto[]>([]);
  const [newDeviceName, setNewDeviceName] = useState("");
  const [keepSaves, setKeepSaves] = useState("10");
  const [policy, setPolicy] = useState("gfs");
  const [msg, setMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [updateStatus, setUpdateStatus] = useState<{
    status: string;
    latestVersion: string | null;
    updateAvailable: boolean;
    assetUrl: string | null;
    sha256: string | null;
    message: string;
  } | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [applyingUpdate, setApplyingUpdate] = useState(false);
  const [autoSettings, setAutoSettings] = useState<AutomationSettingsSnapshotDto | null>(null);
  const [sgdbKeyInput, setSgdbKeyInput] = useState("");
  const [savingSgdb, setSavingSgdb] = useState(false);

  const loadAutomationSettings = useCallback(async () => {
    if (!backend.isTauri) return;
    try {
      const snap = await tauriClient.automationSettingsGet();
      if (snap) setAutoSettings(snap);
    } catch {
      // ignore on partial mocks
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) void loadAutomationSettings();
  }, [backend.isTauri, loadAutomationSettings]);

  const loadServerData = useCallback(async () => {
    if (!backend.isTauri || !backend.serverProfile) return;
    setErrMsg(null);
    try {
      const [devList, sharedCfg, auditList] = await Promise.all([
        tauriClient.listServerDevices(),
        tauriClient.getSharedServerSettings(),
        tauriClient.listAuditEvents(),
      ]);
      setDevices(devList);
      setShared(sharedCfg);
      setKeepSaves(String(sharedCfg.retentionKeepSaves));
      setPolicy(sharedCfg.retentionPolicy);
      setAudit(auditList);
      if (backend.isAdminSession) {
        const tokList = await tauriClient.listServerTokens();
        setTokens(tokList);
      } else {
        setTokens([]);
      }
    } catch (err) {
      setErrMsg(normalizeCommandError(err).message);
    }
  }, [backend.isAdminSession, backend.isTauri, backend.serverProfile]);

  useEffect(() => {
    if (backend.isTauri && backend.serverProfile) void loadServerData();
  }, [backend.isTauri, backend.serverProfile, loadServerData]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
          eyebrow="SISTEMA"
          title="Configurações"
          subtitle="Gerencie suas preferências, dispositivos e segurança da conta."
        />
        <div className={styles.content}>
          {isReadOnly ? (
            <section className={styles.alertBanner} role="alert">
              <h2 className={styles.alertTitle}>{READ_ONLY_ALERT.title}</h2>
              <p className={styles.alertText}>{READ_ONLY_ALERT.description}</p>
            </section>
          ) : null}

          {uiPrefs ? (
            <section className={styles.prefList} aria-label="Preferências locais">
              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Tema</span>
                  <span className={styles.prefDesc}>
                    Escolha entre seguir o sistema ou fixar o visual escuro ou claro.
                  </span>
                </div>
                <SegmentedControl<ThemeMode>
                  ariaLabel="Tema da interface"
                  mode="group"
                  value={uiPrefs.themeMode}
                  onChange={(mode) => uiPrefs.setThemeMode(mode)}
                  options={[
                    { value: "system", label: "Sistema" },
                    { value: "dark", label: "Escuro" },
                    { value: "light", label: "Claro" },
                  ]}
                />
              </div>
              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Layout compacto</span>
                  <span className={styles.prefDesc}>
                    Reduz margens e barra lateral para janelas menores (1100 × 700).
                  </span>
                </div>
                <ToggleSwitch
                  ariaLabel="Layout compacto"
                  checked={uiPrefs.compact}
                  onChange={() => uiPrefs.toggleCompact()}
                />
              </div>
            </section>
          ) : null}

          <SessionRolePanel variant={variant} />
          <ApiTokensPanel isReadOnly={isReadOnly} onOpenDialog={openDialog} />
          <DevicesPrefsRow isReadOnly={isReadOnly} onOpenDialog={openDialog} />
          <ActionHistoryPanel />
        </div>
      </>
    );
  }

  const handleLocalChange = async (patch: Partial<typeof backend.settings>) => {
    setMsg(null);
    setErrMsg(null);
    const saved = await backend.updateSettings({ ...backend.settings, ...patch });
    if (saved) {
      setMsg("Preferência salva neste computador.");
      toast.success("Preferência salva!");
    }
  };

  const handleCreateDevice = async () => {
    if (!newDeviceName.trim()) return;
    setMsg(null);
    setErrMsg(null);
    try {
      await tauriClient.createServerDevice(newDeviceName.trim());
      setNewDeviceName("");
      setMsg("Dispositivo criado no servidor.");
      toast.success("Dispositivo criado!");
      await loadServerData();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrMsg(text);
      toast.error(text);
    }
  };

  const handleRevokeToken = async (id: number) => {
    setMsg(null);
    setErrMsg(null);
    try {
      await tauriClient.revokeServerToken(id);
      setMsg(`Chave #${id} revogada no servidor.`);
      toast.warning(`Chave #${id} revogada.`);
      await loadServerData();
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrMsg(text);
      toast.error(text);
    }
  };

  const handleSaveShared = async () => {
    setMsg(null);
    setErrMsg(null);
    const parsed = Number.parseInt(keepSaves, 10);
    if (Number.isNaN(parsed) || parsed < 1 || parsed > 500) {
      const text = "Informe um número entre 1 e 500 para versões mantidas.";
      setErrMsg(text);
      toast.warning(text);
      return;
    }
    try {
      const updated = await tauriClient.updateSharedServerSettings({
        retentionPolicy: policy,
        retentionKeepSaves: parsed,
      });
      setShared(updated);
      setMsg("Regra de retenção atualizada no servidor.");
      toast.success("Regra de retenção salva!");
    } catch (err) {
      const text = normalizeCommandError(err).message;
      setErrMsg(text);
      toast.error(text);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="SISTEMA"
        title="Configurações"
        subtitle="Ajuste a aparência deste app e gerencie dispositivos e acessos no servidor."
      />
      <div className={styles.content}>
        <SegmentedControl<SettingsTab>
          ariaLabel="Seções de configurações"
          value={activeTab}
          onChange={setActiveTab}
          options={[
            { value: "general", label: "Geral" },
            { value: "admin", label: "Administração" },
          ]}
        />

        {msg ? (
          <Callout tone="success" onDismiss={() => setMsg(null)}>
            {msg}
          </Callout>
        ) : null}
        {errMsg ? (
          <Callout tone="error" onDismiss={() => setErrMsg(null)}>
            {errMsg}
          </Callout>
        ) : null}

        {activeTab === "general" ? (
          <>
            <section className={styles.prefList} aria-label="Preferências deste computador">
              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Tema</span>
                  <span className={styles.prefDesc}>
                    Escolha entre seguir o sistema ({uiPrefs?.theme === "light" ? "Claro" : "Escuro"}) ou fixar um tema.
                  </span>
                </div>
                <SegmentedControl<ThemeMode>
                  ariaLabel="Tema da interface"
                  mode="group"
                  value={backend.settings.theme}
                  onChange={(mode) => void handleLocalChange({ theme: mode })}
                  options={[
                    { value: "system", label: "Sistema" },
                    { value: "dark", label: "Escuro" },
                    { value: "light", label: "Claro" },
                  ]}
                />
              </div>

              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Layout compacto</span>
                  <span className={styles.prefDesc}>
                    Reduz margens e largura da barra lateral para telas menores.
                  </span>
                </div>
                <ToggleSwitch
                  ariaLabel="Layout compacto"
                  checked={backend.settings.compact}
                  onChange={(next) => void handleLocalChange({ compact: next })}
                />
              </div>

              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Permitir HTTP local (sem TLS)</span>
                  <span className={styles.prefDesc}>
                    Use apenas em rede doméstica confiável quando não houver HTTPS configurado.
                  </span>
                </div>
                <ToggleSwitch
                  ariaLabel="Permitir HTTP local (sem TLS)"
                  checked={backend.settings.allowInsecureLocalHttp}
                  onChange={(next) => void handleLocalChange({ allowInsecureLocalHttp: next })}
                />
              </div>

              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Enviar diagnóstico (opt-in)</span>
                  <span className={styles.prefDesc}>
                    Métricas anônimas de sucesso/erro; nunca coleta conteúdo de saves.
                  </span>
                </div>
                <ToggleSwitch
                  ariaLabel="Enviar métricas anônimas de sucesso/erro"
                  checked={Boolean(backend.settings.telemetryOptIn)}
                  onChange={(next) => void handleLocalChange({ telemetryOptIn: next })}
                />
              </div>

              <div className={styles.prefRow}>
                <div className={styles.prefCopy}>
                  <span className={styles.prefTitle}>Exportar diagnóstico</span>
                  <span className={styles.prefDesc}>
                    Gera um relatório redigido sem tokens, senhas ou caminhos sensíveis.
                  </span>
                </div>
                <Button
                  onClick={async () => {
                    setMsg(null);
                    setErrMsg(null);
                    try {
                      const res = await tauriClient.exportDiagnostics();
                      setMsg(`Diagnóstico redigido exportado em ${res.path} (${res.bytes} bytes).`);
                      toast.success("Diagnóstico exportado com segredos e caminhos redigidos!");
                    } catch (err) {
                      setErrMsg(normalizeCommandError(err).message);
                    }
                  }}
                >
                  Exportar diagnóstico (redigido)
                </Button>
              </div>
            </section>

            <Panel>
              <div className={styles.row}>
                <div className={styles.rowInfo}>
                  <h2 className={styles.sectionTitle}>Atualizações do aplicativo</h2>
                  <p className={styles.sectionSubtitle}>
                    MemCard Desktop v{backend.appStatus?.appVersion ?? "0.1.0"} (AppImage) · Motores internos de sync sincronizados automaticamente em{" "}
                    <code>~/.local/share/memcard-desktop/</code>.
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <Tag tone={updateStatus?.updateAvailable ? "warning" : "success"}>
                    {updateStatus?.updateAvailable ? "Nova versão disponível" : "✓ Atualizado automaticamente"}
                  </Tag>
                  <Button
                    disabled={checkingUpdate}
                    onClick={async () => {
                      setCheckingUpdate(true);
                      setErrMsg(null);
                      try {
                        const res = await tauriClient.checkAppUpdate();
                        setUpdateStatus(res);
                        setMsg(res.message);
                      } catch (err) {
                        setErrMsg(normalizeCommandError(err).message);
                      } finally {
                        setCheckingUpdate(false);
                      }
                    }}
                  >
                    {checkingUpdate ? "Verificando…" : "Verificar agora"}
                  </Button>
                </div>
              </div>
              {updateStatus?.updateAvailable && updateStatus.assetUrl && updateStatus.sha256 ? (
                <div style={{ marginTop: 12, padding: 14, borderRadius: 10, border: "1px solid var(--border-success)", background: "var(--surface-panel-elevated)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                  <span>
                    <strong>MemCard Desktop v{updateStatus.latestVersion}</strong> pronto para instalar (SHA-256 verificado).
                  </span>
                  <Button
                    tone="accent"
                    disabled={applyingUpdate}
                    onClick={async () => {
                      if (!updateStatus.assetUrl || !updateStatus.sha256) return;
                      setApplyingUpdate(true);
                      setErrMsg(null);
                      try {
                        const applied = await tauriClient.applyAppUpdate(
                          updateStatus.assetUrl,
                          updateStatus.sha256,
                        );
                        setUpdateStatus(applied);
                        setMsg(applied.message);
                      } catch (err) {
                        setErrMsg(normalizeCommandError(err).message);
                      } finally {
                        setApplyingUpdate(false);
                      }
                    }}
                  >
                    {applyingUpdate ? "Baixando…" : "Reiniciar para atualizar"}
                  </Button>
                </div>
              ) : null}
              <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 10 }}>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Verificar e instalar atualizações automaticamente</span>
                    <span className={styles.prefDesc}>Atualizações assinadas via GitHub Releases ao abrir o aplicativo.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Verificar atualizações automaticamente"
                    checked={backend.settings.autoCheckUpdates ?? true}
                    onChange={(next) => void handleLocalChange({ autoCheckUpdates: next })}
                  />
                </div>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Manter na bandeja ao fechar janela</span>
                    <span className={styles.prefDesc}>Fechar (X) minimiza para o System Tray.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Manter na bandeja ao fechar janela"
                    checked={backend.settings.minimizeToTray ?? true}
                    onChange={(next) => void handleLocalChange({ minimizeToTray: next })}
                  />
                </div>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Notificações nativas ao abrir e fechar jogos</span>
                    <span className={styles.prefDesc}>Confirmação rápida e erros acionáveis via D-Bus.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Notificações nativas ao abrir e fechar jogos"
                    checked={backend.settings.notifyOnGameSync ?? true}
                    onChange={(next) => void handleLocalChange({ notifyOnGameSync: next })}
                  />
                </div>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Detectar jogos encerrados fora do wrapper</span>
                    <span className={styles.prefDesc}>Monitor leve sem leitura ou hash durante a partida.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Detectar jogos encerrados fora do wrapper"
                    checked={backend.settings.detectGamesOutsideWrapper ?? true}
                    onChange={(next) => void handleLocalChange({ detectGamesOutsideWrapper: next })}
                  />
                </div>
              </div>
            </Panel>

            <Panel>
              <div className={styles.row}>
                <div className={styles.rowInfo}>
                  <h2 className={styles.sectionTitle}>SteamGridDB (artes e ícones)</h2>
                  <p className={styles.sectionSubtitle}>
                    Usada automaticamente ao adicionar jogos e gerar atalhos .desktop com ícone
                    real. Cascata: cofre local → proxy do servidor → SRM local.
                  </p>
                </div>
                <Tag
                  tone={
                    autoSettings?.sgdbActiveSource && autoSettings.sgdbActiveSource !== "none"
                      ? "success"
                      : "neutral"
                  }
                >
                  {autoSettings?.sgdbActiveSource === "keyring"
                    ? "Cofre local"
                    : autoSettings?.sgdbActiveSource === "server_proxy"
                      ? "Proxy do servidor conectado"
                      : autoSettings?.sgdbActiveSource === "srm_local"
                        ? "Chave local do SRM"
                        : "Não configurada"}
                </Tag>
              </div>
              <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap", alignItems: "center" }}>
                <input
                  type="password"
                  aria-label="Chave API local do SteamGridDB"
                  placeholder={
                    autoSettings?.sgdbHasKeyringKey
                      ? "Chave salva no cofre (digite para substituir)"
                      : "Cole sua chave API do SteamGridDB (opcional)"
                  }
                  value={sgdbKeyInput}
                  onChange={(e) => setSgdbKeyInput(e.target.value)}
                  style={{
                    flex: "1 1 260px",
                    minHeight: 34,
                    padding: "6px 10px",
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    background: "var(--surface-window)",
                    color: "var(--text-primary)",
                  }}
                />
                <Button
                  disabled={savingSgdb || !sgdbKeyInput.trim()}
                  onClick={async () => {
                    setSavingSgdb(true);
                    setMsg(null);
                    setErrMsg(null);
                    try {
                      const updated = await tauriClient.sgdbKeySet(sgdbKeyInput.trim());
                      if (updated) setAutoSettings(updated);
                      setSgdbKeyInput("");
                      setMsg("Chave SteamGridDB salva com segurança no cofre do sistema.");
                      toast.success("Chave SteamGridDB salva no cofre!");
                    } catch (err) {
                      setErrMsg(normalizeCommandError(err).message);
                    } finally {
                      setSavingSgdb(false);
                    }
                  }}
                >
                  Salvar no cofre
                </Button>
                {autoSettings?.sgdbHasKeyringKey ? (
                  <Button
                    disabled={savingSgdb}
                    onClick={async () => {
                      setSavingSgdb(true);
                      setMsg(null);
                      setErrMsg(null);
                      try {
                        const updated = await tauriClient.sgdbKeyClear();
                        if (updated) setAutoSettings(updated);
                        setMsg("Chave SteamGridDB removida do cofre.");
                        toast.info("Chave SteamGridDB removida.");
                      } catch (err) {
                        setErrMsg(normalizeCommandError(err).message);
                      } finally {
                        setSavingSgdb(false);
                      }
                    }}
                  >
                    Remover chave
                  </Button>
                ) : null}
              </div>
            </Panel>

            <Panel>
              <div className={styles.row}>
                <h2 className={styles.sectionTitle}>Diagnóstico de ferramentas</h2>
                <Tag tone="neutral">Local (SHA-256)</Tag>
              </div>
              <p className={styles.sectionSubtitle}>
                Ferramentas embutidas no AppImage têm prioridade sobre cópias do PATH do sistema.
              </p>
              <div style={{ marginTop: 6 }}>
                <ToolsDiagnosticsList
                  tools={backend.appStatus?.tools ?? backend.pcAgent?.tools}
                  onChanged={() => backend.refresh()}
                />
              </div>
            </Panel>
          </>
        ) : (
          <>
            <Panel>
              <div className={styles.row}>
                <div className={styles.rowInfo}>
                  <h2 className={styles.sectionTitle}>Sessão e escopos no servidor</h2>
                  <p className={styles.sectionSubtitle}>
                    {backend.whoAmI
                      ? `${backend.whoAmI.userName} · papel: ${backend.whoAmI.userRole} · escopos: ${backend.whoAmI.scopes.join(", ")}`
                      : "Conecte um servidor para carregar configurações compartilhadas."}
                  </p>
                </div>
                {backend.whoAmI ? (
                  <Tag tone={backend.whoAmI.allowRestore ? "success" : "warning"} dot>
                    ALLOW_RESTORE: {backend.whoAmI.allowRestore ? "habilitado" : "desativado"}
                  </Tag>
                ) : null}
              </div>
            </Panel>

            {backend.serverProfile ? (
              <>
                <Panel>
                  <div className={styles.row}>
                    <h2 className={styles.sectionTitle}>Políticas de retenção compartilhadas</h2>
                    <Tag tone={backend.isAdminSession ? "success" : "warning"}>
                      {backend.isAdminSession ? "Editável (admin)" : "Somente leitura"}
                    </Tag>
                  </div>
                  {shared ? (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginTop: 6, alignItems: "center" }}>
                      <label style={{ fontSize: 13 }}>
                        Política:{" "}
                        <select
                          value={policy}
                          disabled={!backend.isAdminSession}
                          onChange={(e) => setPolicy(e.target.value)}
                        >
                          <option value="gfs">GFS</option>
                          <option value="linear">Linear</option>
                        </select>
                      </label>
                      <label style={{ fontSize: 13 }}>
                        Saves mantidos:{" "}
                        <input
                          type="number"
                          min={1}
                          max={500}
                          value={keepSaves}
                          disabled={!backend.isAdminSession}
                          onChange={(e) => setKeepSaves(e.target.value)}
                          style={{ width: 96 }}
                        />
                      </label>
                      <Button
                        tone="accent"
                        disabled={!backend.isAdminSession}
                        onClick={() => void handleSaveShared()}
                      >
                        Salvar no servidor
                      </Button>
                    </div>
                  ) : null}
                </Panel>

                <div className={styles.adminGrid}>
                  <Panel>
                    <h2 className={styles.sectionTitle}>Dispositivos conhecidos ({devices.length})</h2>
                    {devices.map((d) => (
                      <p key={d.id} className={styles.sectionSubtitle}>
                        {d.name}
                        {d.notes ? ` — ${d.notes}` : ""}
                      </p>
                    ))}
                    {backend.isAdminSession ? (
                      <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
                        <input
                          type="text"
                          placeholder="Nome do novo dispositivo"
                          value={newDeviceName}
                          onChange={(e) => setNewDeviceName(e.target.value)}
                          style={{ flex: 1 }}
                        />
                        <Button disabled={!newDeviceName.trim()} onClick={() => void handleCreateDevice()}>
                          Adicionar
                        </Button>
                      </div>
                    ) : null}
                  </Panel>

                  {backend.isAdminSession ? (
                    <Panel>
                      <h2 className={styles.sectionTitle}>Tokens de API ({tokens.length})</h2>
                      {tokens.map((t) => (
                        <div
                          key={t.id}
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 10,
                            padding: "10px 0",
                            borderTop: "1px solid var(--border-subtle)",
                          }}
                        >
                          <div style={{ minWidth: 0 }}>
                            <strong>{t.name}</strong> ({t.prefix}…) · escopos: {t.scopes.join(", ")}
                          </div>
                          {t.isActive ? (
                            <Button onClick={() => void handleRevokeToken(t.id)}>Revogar</Button>
                          ) : (
                            <Tag tone="warning">Revogado</Tag>
                          )}
                        </div>
                      ))}
                    </Panel>
                  ) : null}
                </div>

                <Panel>
                  <h2 className={styles.sectionTitle}>Histórico de auditoria ({audit.length})</h2>
                  {audit.slice(0, 15).map((ev) => (
                    <p key={ev.id} className={styles.sectionSubtitle}>
                      [{ev.actionLabel}] {ev.actor}: {ev.target} {ev.detail ? `— ${ev.detail}` : ""}
                    </p>
                  ))}
                </Panel>
              </>
            ) : null}
          </>
        )}
      </div>
    </>
  );
}
