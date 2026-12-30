import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useDialog } from "../../app/providers/Dialogs";
import { useOptionalToast } from "../../app/providers/Toast";
import { useOptionalUiPrefs, type TextScale, type ThemeMode } from "../../app/providers/UiPrefs";
import { AdvancedDetails } from "../../components/ui/AdvancedDetails";
import { Button } from "../../components/ui/Button";
import { Callout } from "../../components/ui/Callout";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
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
    const results = await Promise.allSettled([
      tauriClient.listServerDevices(),
      tauriClient.getSharedServerSettings(),
      tauriClient.listAuditEvents(),
      backend.isAdminSession ? tauriClient.listServerTokens() : Promise.resolve([]),
    ]);
    const errors: string[] = [];
    if (results[0].status === "fulfilled") setDevices(results[0].value);
    else errors.push(normalizeCommandError(results[0].reason).message);
    if (results[1].status === "fulfilled") {
      const sharedCfg = results[1].value;
      setShared(sharedCfg);
      setKeepSaves(String(sharedCfg.retentionKeepSaves));
      setPolicy(sharedCfg.retentionPolicy);
    } else {
      errors.push(normalizeCommandError(results[1].reason).message);
    }
    if (results[2].status === "fulfilled") setAudit(results[2].value);
    else errors.push(normalizeCommandError(results[2].reason).message);
    if (results[3].status === "fulfilled") setTokens(results[3].value);
    else if (backend.isAdminSession) errors.push(normalizeCommandError(results[3].reason).message);
    if (errors.length > 0) setErrMsg(errors[0]);
  }, [backend.isAdminSession, backend.isTauri, backend.serverProfile]);

  useEffect(() => {
    if (backend.isTauri && backend.serverProfile) void loadServerData();
  }, [backend.isTauri, backend.serverProfile, loadServerData]);

  if (!backend.isTauri) {
    return (
      <>
        <PageHeader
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
    } else {
      const err = "Não foi possível salvar a preferência. Tente novamente.";
      setErrMsg(err);
      toast.error(err);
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
            <Panel>
              <h2 className={styles.sectionTitle}>Aparência</h2>
              <div className={styles.prefList} aria-label="Aparência">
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

                {uiPrefs ? (
                  <div className={styles.prefRow}>
                    <div className={styles.prefCopy}>
                      <span className={styles.prefTitle}>Tamanho do texto</span>
                      <span className={styles.prefDesc}>
                        Escala tipográfica em rem sem cortar conteúdo (mínimo 11px).
                      </span>
                    </div>
                    <SegmentedControl<TextScale>
                      ariaLabel="Tamanho do texto"
                      mode="group"
                      value={uiPrefs.textScale}
                      onChange={(scale) => uiPrefs.setTextScale(scale)}
                      options={[
                        { value: "100", label: "Padrão 100%" },
                        { value: "112", label: "Médio 112%" },
                        { value: "125", label: "Grande 125%" },
                      ]}
                    />
                  </div>
                ) : null}

                {uiPrefs ? (
                  <div className={styles.prefRow}>
                    <div className={styles.prefCopy}>
                      <span className={styles.prefTitle}>Reduzir animações</span>
                      <span className={styles.prefDesc}>
                        Desativa transições e efeitos de movimento em toda a interface.
                      </span>
                    </div>
                    <ToggleSwitch
                      ariaLabel="Reduzir animações"
                      checked={uiPrefs.reducedMotion}
                      onChange={(next) => uiPrefs.setReducedMotion(next)}
                    />
                  </div>
                ) : null}
              </div>
              <p className={styles.prefDesc} style={{ marginTop: 12, color: "var(--text-muted-soft)" }}>
                Transparência reduzida (fallback sólido em modais) e alto contraste seguem automaticamente as preferências do sistema.
              </p>
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Rede</h2>
              <div className={styles.prefList} aria-label="Rede">
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Permitir HTTP local (sem criptografia)</span>
                    <span className={styles.prefDesc}>
                      Aceita conexão sem HTTPS na sua rede doméstica.
                    </span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Permitir HTTP local (sem criptografia)"
                    checked={backend.settings.allowInsecureLocalHttp}
                    onChange={(next) => void handleLocalChange({ allowInsecureLocalHttp: next })}
                  />
                </div>
              </div>
              {backend.settings.allowInsecureLocalHttp ? (
                <div style={{ marginTop: 10 }}>
                  <Callout tone="warning" title="Risco de segurança ativo">
                    Com HTTP local ativo, seus dados e credenciais trafegam sem criptografia na rede.
                    Use apenas em rede doméstica confiável.
                  </Callout>
                </div>
              ) : null}
              <div style={{ marginTop: 10 }}>
                <Link
                  to="/integrations"
                  style={{ fontSize: 12.5, fontWeight: 600, color: "var(--text-accent)" }}
                >
                  Gerenciar servidor e pasta na nuvem em Conexões →
                </Link>
              </div>
            </Panel>

            <Panel>
              <h2 className={styles.sectionTitle}>Privacidade</h2>
              <div className={styles.prefList} aria-label="Privacidade">
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Enviar diagnóstico anônimo</span>
                    <span className={styles.prefDesc}>
                      Métricas de erro e desempenho; nunca coleta arquivos de save.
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
                    <span className={styles.prefTitle}>Exportar relatório de diagnóstico</span>
                    <span className={styles.prefDesc}>
                      Tokens, senhas e caminhos pessoais são removidos automaticamente.
                    </span>
                  </div>
                  <Button
                    onClick={async () => {
                      setMsg(null);
                      setErrMsg(null);
                      try {
                        const res = await tauriClient.exportDiagnostics();
                        setMsg(`Diagnóstico anonimizado exportado em ${res.path} (${res.bytes} bytes).`);
                        toast.success("Diagnóstico exportado com segredos e caminhos redigidos!");
                      } catch (err) {
                        setErrMsg(normalizeCommandError(err).message);
                      }
                    }}
                  >
                    Exportar relatório
                  </Button>
                </div>
              </div>
            </Panel>

            <Panel>
              <div className={styles.row}>
                <div className={styles.rowInfo}>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                    <h2 className={styles.sectionTitle}>Atualizações</h2>
                    <StatusBadge
                      tone={updateStatus?.updateAvailable ? "warning" : "success"}
                      label={updateStatus?.updateAvailable ? "Nova versão disponível" : "Atualizado"}
                    />
                  </div>
                  <p className={styles.sectionSubtitle}>
                    MemCard Desktop v{backend.appStatus?.appVersion ?? "0.1.0"} instalada.
                  </p>
                </div>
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
              {updateStatus?.updateAvailable && updateStatus.assetUrl && updateStatus.sha256 ? (
                <div style={{ marginTop: 12, padding: 14, borderRadius: 10, border: "1px solid var(--border-success)", background: "var(--surface-panel-elevated)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                  <span>
                    <strong>MemCard Desktop v{updateStatus.latestVersion}</strong> pronto para instalar.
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
                    <span className={styles.prefDesc}>Atualizações verificadas ao abrir o aplicativo.</span>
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
                    <span className={styles.prefDesc}>Continua sincronizando em segundo plano.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Manter na bandeja ao fechar janela"
                    checked={backend.settings.minimizeToTray ?? true}
                    onChange={(next) => void handleLocalChange({ minimizeToTray: next })}
                  />
                </div>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Notificações do sistema</span>
                    <span className={styles.prefDesc}>Avisa sobre conflitos ou falhas de sincronização.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Notificações do sistema"
                    checked={backend.settings.notifyOnGameSync ?? true}
                    onChange={(next) => void handleLocalChange({ notifyOnGameSync: next })}
                  />
                </div>
                <div className={styles.prefRow}>
                  <div className={styles.prefCopy}>
                    <span className={styles.prefTitle}>Detectar jogos encerrados fora do atalho</span>
                    <span className={styles.prefDesc}>Identifica sessões fechadas diretamente pela Steam.</span>
                  </div>
                  <ToggleSwitch
                    ariaLabel="Detectar jogos encerrados fora do atalho"
                    checked={backend.settings.detectGamesOutsideWrapper ?? true}
                    onChange={(next) => void handleLocalChange({ detectGamesOutsideWrapper: next })}
                  />
                </div>
              </div>
            </Panel>

            <AdvancedDetails title="Avançado (Artes SteamGridDB e diagnóstico de ferramentas)">
              <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                <div>
                  <div className={styles.row}>
                    <div className={styles.rowInfo}>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <h3 className={styles.sectionTitle}>SteamGridDB (artes e ícones)</h3>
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
                              ? "Proxy do servidor"
                              : "Não configurada"}
                        </Tag>
                      </div>
                      <p className={styles.sectionSubtitle}>
                        Usada automaticamente ao adicionar jogos e gerar atalhos com ícone real.
                      </p>
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap", alignItems: "center" }}>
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
                      style={{ flex: "1 1 260px", minHeight: 34 }}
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
                </div>

                <div>
                  <div className={styles.row}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <h3 className={styles.sectionTitle}>Diagnóstico de ferramentas</h3>
                      <Tag tone="neutral">Local (SHA-256)</Tag>
                    </div>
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
                </div>
              </div>
            </AdvancedDetails>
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
                    {backend.whoAmI.allowRestore ? "Restauração habilitada" : "Restauração protegida"}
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
                          aria-label="Nome do novo dispositivo"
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
