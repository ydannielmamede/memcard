(function () {
  const invoke = window.__TAURI__ && window.__TAURI__.core
    ? window.__TAURI__.core.invoke
    : null;

  const feedback = document.getElementById("pair-feedback");
  const logEl = document.getElementById("diag-log");
  const panelUrlEl = document.getElementById("panel-url");
  const codeEl = document.getElementById("pair-code");

  function log(msg) {
    if (logEl) logEl.textContent = "[" + new Date().toLocaleTimeString() + "] " + msg + "\n" + logEl.textContent;
  }

  document.getElementById("btn-pair")?.addEventListener("click", async () => {
    const panelUrl = (panelUrlEl?.value || "").trim().replace(/\/+$/, "");
    const code = (codeEl?.value || "").trim();
    if (!panelUrl || !code.startsWith("mc_pair_")) {
      if (feedback) feedback.textContent = "Informe a URL do painel e um código mc_pair_ válido.";
      return;
    }
    if (feedback) feedback.textContent = "Pareando com o servidor...";
    try {
      const resp = await fetch(panelUrl + "/api/v1/pairing/claim/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code,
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
      if (feedback) feedback.textContent = "✓ Pareado como " + data.device_id;
      log("Pareado com sucesso: " + data.device_id + " (" + (data.webdav?.urls || []).join(", ") + ")");
    } catch (err) {
      if (feedback) feedback.textContent = "✗ " + err.message;
    }
  });

  document.getElementById("btn-import-legacy")?.addEventListener("click", async () => {
    if (!invoke) {
      log("Modo preview web (execute via Tauri Desktop para importar config local).");
      return;
    }
    try {
      const res = await invoke("import_legacy_config");
      log(res);
    } catch (err) {
      log("Erro na importação: " + err);
    }
  });

  document.getElementById("btn-sync-now")?.addEventListener("click", async () => {
    log("Sincronização manual disparada.");
  });

  document.getElementById("btn-scan-now")?.addEventListener("click", async () => {
    log("Varredura de emuladores e recomps iniciada.");
  });
})();
