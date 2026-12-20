import { Fragment, useCallback, useEffect, useState } from "react";
import { useBackend } from "../../app/providers/BackendContext";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { Tag } from "../../components/ui/Tag";
import { normalizeCommandError, tauriClient } from "../../services/tauriClient";
import type {
  DesktopLauncherApplyResultDto,
  DesktopLauncherPreviewDto,
  ParserApplyResultDto,
  ParserDiffDto,
  SrmDetectionDto,
} from "../../services/types";
import { SetupStepRow } from "./components/SetupStepRow";
import {
  getSteamSrmSteps,
  STEAM_SRM_HEADER,
  type SteamSrmVariant,
} from "./mocks/steamSrmData";
import styles from "./SteamSrmPage.module.css";

function normalizeVariant(variant?: string): SteamSrmVariant {
  return variant === "srm-closed" ? "srm-closed" : "default";
}

function launcherActionLabel(action: string): { label: string; tone: "success" | "warning" | "neutral" } {
  switch (action) {
    case "create":
      return { label: "Criar", tone: "success" };
    case "update":
      return { label: "Atualizar", tone: "warning" };
    case "preserve_external":
      return { label: "Preservar externo", tone: "neutral" };
    default:
      return { label: action, tone: "neutral" };
  }
}

/**
 * Steam e SRM — Figma frames 2:470 (`/steam-srm`) e 2:2270 (`/steam-srm/closed`).
 * Em runtime Tauri, renderiza assistente real em 4 etapas sem dados mockados.
 */
export function SteamSrmPage({ variant }: { variant?: string }) {
  const backend = useBackend();
  const [detection, setDetection] = useState<SrmDetectionDto | null>(null);
  const [parserDiff, setParserDiff] = useState<ParserDiffDto | null>(null);
  const [parserResult, setParserResult] = useState<ParserApplyResultDto | null>(null);
  const [launchersPreview, setLaunchersPreview] = useState<DesktopLauncherPreviewDto | null>(null);
  const [launchersResult, setLaunchersResult] = useState<DesktopLauncherApplyResultDto | null>(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadEnvironment = useCallback(async () => {
    if (!backend.isTauri) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const det = await tauriClient.detectSrm();
      setDetection(det);
      if (det.shortcutsFiles.length > 0) {
        try {
          const prev = await tauriClient.previewSrmDesktopLaunchers();
          setLaunchersPreview(prev);
        } catch (err) {
          setErrorMsg(normalizeCommandError(err).message);
        }
      } else {
        setLaunchersPreview(null);
      }
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  }, [backend.isTauri]);

  useEffect(() => {
    if (backend.isTauri) void loadEnvironment();
  }, [backend.isTauri, loadEnvironment]);

  if (!backend.isTauri) {
    const resolvedVariant = normalizeVariant(variant);
    const steps = getSteamSrmSteps(resolvedVariant);
    return (
      <>
        <PageHeader
          eyebrow={STEAM_SRM_HEADER.eyebrow}
          title={STEAM_SRM_HEADER.title}
          subtitle={STEAM_SRM_HEADER.subtitle}
        />
        <Panel className={styles.flowPanel}>
          {steps.map((step, index) => (
            <Fragment key={step.number}>
              {index > 0 ? <div className={styles.divider} aria-hidden="true" /> : null}
              <SetupStepRow step={step} />
            </Fragment>
          ))}
        </Panel>
      </>
    );
  }

  const handlePreviewParser = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const diff = await tauriClient.previewSrmParserDiff();
      setParserDiff(diff);
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handleApplyParser = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.applySrmParser();
      setParserResult(res);
      setParserDiff(null);
      setFeedback(
        `Parser "${res.parserTitle}" aplicado (${res.action})${res.backupPath ? ` · backup em ${res.backupPath}` : "."}`,
      );
      await loadEnvironment();
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const handlePublishLaunchers = async () => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await tauriClient.applySrmDesktopLaunchers();
      setLaunchersResult(res);
      setLaunchersPreview({
        items: res.items,
        totalFound: res.items.length,
        managedCount: res.items.filter((i) => i.action !== "preserve_external").length,
        preservedExternalCount: res.preservedExternal,
      });
      setFeedback(
        `Atalhos publicados: ${res.created} criado(s), ${res.updated} atualizado(s), ${res.preservedExternal} externo(s) preservado(s), ${res.iconsMissing} sem ícone local.`,
      );
    } catch (err) {
      setErrorMsg(normalizeCommandError(err).message);
    } finally {
      setBusy(false);
    }
  };

  const hasSteam = (detection?.steamRoots.length ?? 0) > 0;
  const hasSrmDir = (detection?.srmUserDataDirs.length ?? 0) > 0;
  const srmRunning = Boolean(detection?.srmRunning);
  const canEditParser = hasSrmDir && !srmRunning && !busy;
  const shortcutsCount = launchersPreview?.totalFound ?? 0;

  return (
    <>
      <PageHeader
        eyebrow={STEAM_SRM_HEADER.eyebrow}
        title={STEAM_SRM_HEADER.title}
        subtitle="Assistente em 4 etapas com detecção, diff e atalhos .desktop reais — sem dados simulados."
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {errorMsg ? (
          <Panel>
            <p role="alert" style={{ color: "var(--text-error, #f87171)", fontSize: 13 }}>
              {errorMsg}
            </p>
          </Panel>
        ) : null}
        {feedback ? (
          <Panel>
            <p role="status" style={{ color: "var(--text-success, #4ade80)", fontSize: 13 }}>
              {feedback}
            </p>
          </Panel>
        ) : null}

        <Panel className={styles.flowPanel}>
          {/* Etapa 01 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 className={styles.stepTitle ?? ""} style={{ fontSize: 16, fontWeight: 600 }}>
                  01 · Detectar ambiente Steam e SRM
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Steam: {detection?.steamRoots.join(", ") || "não encontrada"} · SRM:{" "}
                  {detection?.srmUserDataDirs.join(", ") || "não encontrado"} · shortcuts.vdf:{" "}
                  {detection?.shortcutsFiles.length ?? 0}
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <Tag tone={!hasSteam ? "warning" : srmRunning ? "warning" : "success"}>
                  {!hasSteam
                    ? "Steam ausente"
                    : srmRunning
                      ? "△ SRM aberto — feche antes de editar"
                      : "✓ SRM fechado — pronto"}
                </Tag>
                <Button disabled={busy} onClick={() => void loadEnvironment()}>
                  Detectar novamente
                </Button>
              </div>
            </div>
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 02 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  02 · Configurar parser MemCard no SRM
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Revisa o diff em <code>userConfigurations.json</code> e cria backup automático antes de gravar.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <Tag tone={parserResult ? "success" : srmRunning ? "warning" : hasSrmDir ? "neutral" : "warning"}>
                  {parserResult
                    ? "✓ Parser aplicado"
                    : srmRunning
                      ? "Bloqueada (SRM aberto)"
                      : hasSrmDir
                        ? "Pronta"
                        : "SRM não encontrado"}
                </Tag>
                <Button disabled={!canEditParser} onClick={() => void handlePreviewParser()}>
                  Revisar diff do parser
                </Button>
                <Button
                  tone="accent"
                  disabled={!canEditParser || !parserDiff}
                  onClick={() => void handleApplyParser()}
                >
                  Aplicar parser com backup
                </Button>
              </div>
            </div>

            {parserDiff ? (
              <div
                style={{
                  padding: 12,
                  borderRadius: 8,
                  border: "1px solid var(--border-default)",
                  background: "var(--surface-server)",
                  fontFamily: "var(--font-mono)",
                  fontSize: 12,
                }}
              >
                <div style={{ marginBottom: 8, color: "var(--text-secondary)" }}>
                  Ação: <strong>{parserDiff.action}</strong> · Destino: {parserDiff.configPath}
                  {parserDiff.backupPreviewPath ? ` · Backup: ${parserDiff.backupPreviewPath}` : ""}
                </div>
                {parserDiff.lines.map((line, idx) => (
                  <div
                    key={`${line.field}-${idx}`}
                    style={{
                      color:
                        line.op === "+"
                          ? "var(--text-success)"
                          : line.op === "~"
                            ? "var(--text-warning)"
                            : "var(--text-secondary)",
                    }}
                  >
                    {line.op} {line.field}: {line.detail}
                  </div>
                ))}
              </div>
            ) : null}
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 03 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  03 · Gerar atalhos na Steam via SRM
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Abra o Steam ROM Manager, selecione o parser <strong>MemCard</strong>, clique em{" "}
                  <strong>Parse</strong> e depois em <strong>Save to Steam</strong>. Em seguida, recarregue o{" "}
                  <code>shortcuts.vdf</code> abaixo.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <Tag tone={shortcutsCount > 0 ? "success" : "neutral"}>
                  {shortcutsCount} atalho(s) detectado(s)
                </Tag>
                <Button disabled={busy} onClick={() => void loadEnvironment()}>
                  Recarregar shortcuts.vdf
                </Button>
              </div>
            </div>
          </div>

          <div className={styles.divider} aria-hidden="true" />

          {/* Etapa 04 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600 }}>
                  04 · Prévia e publicação de atalhos .desktop
                </h2>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  Usa o GameID de 64 bits exigido pela Steam (<code>steam://rungameid/&lt;id64&gt;</code>) para
                  abrir o jogo diretamente e preserva arquivos criados fora do MemCard.
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {launchersResult ? (
                  <Tag tone="success">
                    {launchersResult.created} criado(s) · {launchersResult.updated} atualizado(s)
                  </Tag>
                ) : null}
                <Button
                  tone="accent"
                  disabled={busy || shortcutsCount === 0}
                  onClick={() => void handlePublishLaunchers()}
                >
                  Publicar atalhos .desktop
                </Button>
              </div>
            </div>

            {!launchersPreview || launchersPreview.items.length === 0 ? (
              <p style={{ fontSize: 13, color: "var(--text-secondary)" }}>
                Nenhum atalho encontrado em <code>shortcuts.vdf</code>. Conclua a etapa 03 no SRM e clique em
                “Recarregar shortcuts.vdf”.
              </p>
            ) : (
              <div role="table" aria-label="Atalhos .desktop detectados" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div
                  role="row"
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1.4fr 1.5fr 0.9fr 1.6fr 1fr",
                    gap: 10,
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--text-secondary)",
                    padding: "6px 8px",
                    borderBottom: "1px solid var(--border-default)",
                  }}
                >
                  <span role="columnheader">JOGO</span>
                  <span role="columnheader">APPID / RUNGAMEID</span>
                  <span role="columnheader">ÍCONE</span>
                  <span role="columnheader">DESTINO</span>
                  <span role="columnheader">AÇÃO</span>
                </div>
                {launchersPreview.items.map((item) => {
                  const badge = launcherActionLabel(item.action);
                  return (
                    <div
                      key={item.appId}
                      role="row"
                      style={{
                        display: "grid",
                        gridTemplateColumns: "1.4fr 1.5fr 0.9fr 1.6fr 1fr",
                        gap: 10,
                        alignItems: "center",
                        fontSize: 12,
                        padding: "8px",
                        borderBottom: "1px solid var(--border-default)",
                      }}
                    >
                      <span role="cell" style={{ fontWeight: 600 }}>{item.name}</span>
                      <span role="cell" style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
                        {item.appId}
                        {item.launchId ? ` → ${item.launchId}` : ""}
                      </span>
                      <span role="cell">
                        <Tag tone={item.iconStatus === "local" ? "success" : "warning"}>
                          {item.iconStatus === "local" ? "Local" : "Ausente"}
                        </Tag>
                      </span>
                      <span
                        role="cell"
                        style={{
                          fontFamily: "var(--font-mono)",
                          fontSize: 11,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                        title={item.desktopPath}
                      >
                        {item.desktopPath}
                      </span>
                      <span role="cell">
                        <Tag tone={badge.tone}>{badge.label}</Tag>
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </Panel>
      </div>
    </>
  );
}
