(function () {
  const invoke = window.__TAURI__ && window.__TAURI__.core
    ? window.__TAURI__.core.invoke
    : null;
  const dialog = window.__TAURI__ && window.__TAURI__.dialog
    ? window.__TAURI__.dialog
    : null;

  const feedback = document.getElementById("pair-feedback");
  const logEl = document.getElementById("diag-log");
  const panelUrlEl = document.getElementById("panel-url");
  const codeEl = document.getElementById("pair-code");
  const serverEl = document.getElementById("connected-server");
  const metaEl = document.getElementById("connected-meta");
  const gamesListEl = document.getElementById("games-list");
  const pauseBtn = document.getElementById("btn-toggle-pause");
  const badgeEl = document.getElementById("status-badge");

  let isPaused = false;

  function log(msg) {
    if (!logEl) return;
    logEl.textContent = "[" + new Date().toLocaleTimeString() + "] " + msg + "\n" + logEl.textContent;
  }

  function setStatus(label, colorVar) {
    if (!badgeEl) return;
    badgeEl.textContent = "● " + label;
    badgeEl.style.color = colorVar || "var(--ok)";
  }

  // Navegação de abas
  document.querySelectorAll(".js-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-tab");
      document.querySelectorAll(".js-tab").forEach((b) => b.classList.toggle("btn-primary", b === btn));
      document.querySelectorAll("[data-panel]").forEach((p) => {
        p.hidden = p.getAttribute("data-panel") !== target;
      });
    });
  });

  async function refreshStatus() {
    if (!invoke) return;
    try {
      const st = await invoke("load_desktop_status");
      const cfg = st.config || {};
      isPaused = Boolean(cfg.paused);
      if (pauseBtn) pauseBtn.textContent = isPaused ? "Retomar sync" : "Pausar sync";
      if (cfg.panel_url) {
        if (serverEl) serverEl.textContent = cfg.panel_url;
        if (metaEl) {
          metaEl.textContent =
            "Dispositivo: " + (cfg.device_id || "desktop") +
            " · Perfil: " + (cfg.jksv_profile || "Padrão") +
            (st.has_credentials ? " · Keyring ✓" : " · Sem credenciais");
        }
        setStatus(isPaused ? "Pausado" : "Pronto", isPaused ? "var(--warn)" : "var(--ok)");
      }
      if (gamesListEl) {
        const games = cfg.games || [];
        if (games.length === 0) {
          gamesListEl.textContent = "Nenhum jogo vinculado ainda.";
        } else {
          gamesListEl.innerHTML = games
            .map(
              (g) =>
                '<div style="padding:6px 0;border-bottom:1px solid var(--border);">' +
                "<strong>" + g.name + "</strong> " +
                '<span class="mono muted">' + g.local_dir + "</span></div>"
            )
            .join("");
        }
      }
    } catch (err) {
      log("Erro ao carregar status: " + err);
    }
  }

  function parsePairingInput(raw, fallbackUrl) {
    const trimmed = (raw || "").trim();
    if (trimmed.startsWith("{")) {
      try {
        const obj = JSON.parse(trimmed);
        const url = (obj.panel_urls && obj.panel_urls[0]) || fallbackUrl;
        return { panelUrl: String(url || "").replace(/\/+$/, ""), code: String(obj.code || "").trim() };
      } catch (_e) {
        return null;
      }
    }
    return { panelUrl: String(fallbackUrl || "").trim().replace(/\/+$/, ""), code: trimmed };
  }

  document.getElementById("btn-pair")?.addEventListener("click", async () => {
    const parsed = parsePairingInput(codeEl?.value, panelUrlEl?.value);
    if (!parsed || !parsed.panelUrl || !parsed.code.startsWith("mc_pair_")) {
      if (feedback) feedback.textContent = "Informe a URL do painel e um código mc_pair_ (ou JSON do QR) válido.";
      return;
    }
    if (feedback) feedback.textContent = "Pareando com " + parsed.panelUrl + "...";
    try {
      const resp = await fetch(parsed.panelUrl + "/api/v1/pairing/claim/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: parsed.code,
          device_name: "MemCard Desktop",
          hostname: "desktop",
          os: "linux",
          app_version: "1.0.0",
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.detail || "Falha no pareamento");
      }
      if (invoke) {
        const msg = await invoke("save_paired_account", {
          payload: {
            device_id: data.device_id,
            panel_url: parsed.panelUrl,
            webdav_urls: (data.webdav && data.webdav.urls) || [],
            webdav_user: (data.webdav && data.webdav.username) || "",
            webdav_pass: (data.webdav && data.webdav.password) || "",
            api_token: (data.api && data.api.token) || "",
            jksv_profile: (data.sync_defaults && data.sync_defaults.jksv_profile) || "",
          },
        });
        log(msg);
      }
      if (feedback) feedback.textContent = "✓ Pareado como " + data.device_id;
      await refreshStatus();
    } catch (err) {
      if (feedback) feedback.textContent = "✗ " + err.message;
    }
  });

  document.getElementById("btn-import-legacy")?.addEventListener("click", async () => {
    if (!invoke) {
      log("Execute dentro do MemCard Desktop para importar switch-sync.json.");
      return;
    }
    try {
      const res = await invoke("import_legacy_config");
      if (feedback) feedback.textContent = res;
      log(res);
      await refreshStatus();
    } catch (err) {
      log("Erro na importação: " + err);
    }
  });

  document.getElementById("btn-pick-folder")?.addEventListener("click", async () => {
    if (!dialog || !dialog.open) return;
    const selected = await dialog.open({ directory: true, multiple: false });
    const dirEl = document.getElementById("link-game-dir");
    if (typeof selected === "string" && dirEl) dirEl.value = selected;
  });

  document.getElementById("btn-link-game")?.addEventListener("click", async () => {
    const name = (document.getElementById("link-game-name")?.value || "").trim();
    const dir = (document.getElementById("link-game-dir")?.value || "").trim();
    if (!name || !dir) {
      log("Informe nome do jogo e pasta local.");
      return;
    }
    if (!invoke) return;
    try {
      const msg = await invoke("link_game_folder", { name, jksvFolder: name, localDir: dir });
      log(msg);
      await refreshStatus();
    } catch (err) {
      log("Erro ao vincular jogo: " + err);
    }
  });

  document.getElementById("btn-sync-now")?.addEventListener("click", async () => {
    if (!invoke) {
      log("Sincronização disponível dentro do app Tauri.");
      return;
    }
    setStatus("Sincronizando...", "var(--accent)");
    try {
      const res = await invoke("run_sync_now");
      log(
        "Sync concluído via " + res.active_origin + ": " +
        res.outcomes.length + " jogo(s), " + res.conflicts_opened + " conflito(s)."
      );
      setStatus(res.conflicts_opened > 0 ? "Conflito" : "Sincronizado", res.conflicts_opened > 0 ? "var(--warn)" : "var(--ok)");
    } catch (err) {
      log("Erro no sync: " + err);
      setStatus("Offline", "var(--danger)");
    }
  });

  pauseBtn?.addEventListener("click", async () => {
    if (!invoke) return;
    isPaused = await invoke("set_sync_paused", { paused: !isPaused });
    pauseBtn.textContent = isPaused ? "Retomar sync" : "Pausar sync";
    setStatus(isPaused ? "Pausado" : "Pronto", isPaused ? "var(--warn)" : "var(--ok)");
  });

  document.getElementById("btn-probe-routes")?.addEventListener("click", async () => {
    if (!invoke) return;
    try {
      const origin = await invoke("probe_routes");
      log("✓ Rota ativa alcançada: " + origin);
    } catch (err) {
      log("✗ Nenhuma rota WebDAV acessível: " + err);
    }
  });

  document.getElementById("btn-copy-logs")?.addEventListener("click", async () => {
    const raw = logEl ? logEl.textContent : "";
    const safe = invoke ? await invoke("export_redacted_logs", { rawLog: raw }) : raw;
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(safe);
      log("✓ Logs redigidos copiados para a área de transferência.");
    }
  });

  refreshStatus();
})();
