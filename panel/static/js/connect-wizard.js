(function () {
  "use strict";

  const root = document.getElementById("connect-root");
  if (!root) return;

  const DEFAULT_ORIGIN = (root.dataset.defaultOrigin || window.location.origin).replace(/\/+$/, "");
  const PANEL_ORIGIN = (root.dataset.panelOrigin || window.location.origin).replace(/\/+$/, "");
  const DEFAULT_USER = root.dataset.defaultUser || "memcard";
  const DEEP_LINK_URL = root.dataset.deepLinkUrl || "";
  const REVEAL_URL = root.dataset.revealUrl || "";
  const TEST_WEBDAV_URL = root.dataset.testWebdavUrl || "";

  function getCsrfToken() {
    const input = document.querySelector("input[name='csrfmiddlewaretoken']");
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function copyText(text, btn) {
    if (!text) return;
    const done = () => {
      if (!btn) return;
      const orig = btn.textContent;
      btn.textContent = "Copiado!";
      setTimeout(() => { btn.textContent = orig; }, 1600);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => {});
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (_) {}
      ta.remove();
    }
  }

  // Destination tabs (PC | Mobile APK | WebDAV)
  const destButtons = Array.from(root.querySelectorAll("[data-connect-tab]"));
  const destPanels = Array.from(root.querySelectorAll("[data-connect-panel]"));
  let androidQrAutoLoaded = false;

  function selectDest(name) {
    destButtons.forEach((btn) => {
      const active = btn.dataset.connectTab === name;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    destPanels.forEach((panel) => {
      panel.hidden = panel.dataset.connectPanel !== name;
    });
    if (name === "mobile" && !androidQrAutoLoaded) {
      const btn = document.getElementById("btn-generate-android-qr");
      if (btn && !btn.disabled && typeof generateAndroidQr === "function") {
        androidQrAutoLoaded = true;
        generateAndroidQr();
      }
    }
  }

  destButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.connectTab || "pc";
      selectDest(target);
      try { history.replaceState(null, "", "#" + target); } catch (_) {}
    });
  });

  if (window.location.hash) {
    const h = window.location.hash.replace(/^#/, "");
    if (h === "webdav" || h === "jksv" || h === "retroarch") {
      selectDest("webdav");
    }
  }

  // WebDAV sub-tabs (Switch JKSV | RetroArch)
  const davButtons = Array.from(root.querySelectorAll("[data-webdav-tab]"));
  const davPanels = Array.from(root.querySelectorAll("[data-webdav-panel]"));
  const davUrlEl = document.getElementById("webdav-url-value");

  function selectWebdav(tab) {
    davButtons.forEach((btn) => {
      const active = btn.dataset.webdavTab === tab;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    davPanels.forEach((p) => {
      p.hidden = p.dataset.webdavPanel !== tab;
    });
    if (davUrlEl) {
      davUrlEl.textContent = DEFAULT_ORIGIN + (tab === "retroarch" ? "/retroarch/" : "/jksv/");
    }
  }

  davButtons.forEach((btn) => {
    btn.addEventListener("click", () => selectWebdav(btn.dataset.webdavTab || "jksv"));
  });

  // Device filter reload
  const devSelect = document.getElementById("connect-device-select");
  if (devSelect) {
    devSelect.addEventListener("change", () => {
      const url = new URL(window.location.href);
      if (devSelect.value) url.searchParams.set("device", devSelect.value);
      else url.searchParams.delete("device");
      url.hash = "webdav";
      window.location.href = url.toString();
    });
  }

  // Copy buttons
  root.querySelectorAll("[data-copy-text]").forEach((btn) => {
    btn.addEventListener("click", () => copyText(btn.dataset.copyText || "", btn));
  });
  root.querySelectorAll("[data-copy-el]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById(btn.dataset.copyEl || "");
      if (el) copyText((el.textContent || "").trim(), btn);
    });
  });

  // 1-Click deep link pairing (`memcard://pair`)
  const deepLinkBtn = document.getElementById("btn-open-deep-link");
  const deepLinkStatus = document.getElementById("deep-link-status");
  const fallbackCodeEl = document.getElementById("fallback-pair-code");
  const fallbackExpiryEl = document.getElementById("fallback-pair-expiry");
  const copyCodeBtn = document.getElementById("btn-copy-pair-code");
  let lastPairCode = "";

  if (copyCodeBtn) {
    copyCodeBtn.addEventListener("click", () => copyText(lastPairCode, copyCodeBtn));
  }

  if (deepLinkBtn && DEEP_LINK_URL) {
    deepLinkBtn.addEventListener("click", async () => {
      deepLinkBtn.disabled = true;
      if (deepLinkStatus) deepLinkStatus.textContent = "Gerando código de uso único…";
      try {
        const res = await fetch(DEEP_LINK_URL, {
          method: "POST",
          headers: { "X-CSRFToken": getCsrfToken(), Accept: "application/json" },
          credentials: "same-origin",
        });
        const data = await res.json();
        if (!res.ok || !data.ok) {
          if (deepLinkStatus) deepLinkStatus.textContent = "Não foi possível gerar o código agora.";
          return;
        }
        lastPairCode = data.code || "";
        const formatted = lastPairCode.length === 8
          ? lastPairCode.slice(0, 4) + "-" + lastPairCode.slice(4)
          : lastPairCode;
        if (fallbackCodeEl) fallbackCodeEl.textContent = "Código: " + formatted;
        if (fallbackExpiryEl) fallbackExpiryEl.textContent = "expira em 5 min";
        if (copyCodeBtn) copyCodeBtn.hidden = !lastPairCode;
        if (deepLinkStatus) deepLinkStatus.textContent = "Abrindo MemCard Desktop… se não abrir, use o código acima no app.";
        if (data.deep_link) {
          window.location.href = data.deep_link;
        }
      } catch (_) {
        if (deepLinkStatus) deepLinkStatus.textContent = "Falha de comunicação com o servidor.";
      } finally {
        deepLinkBtn.disabled = false;
      }
    });
  }

  // Android QR Code pairing (local server-rendered SVG, no external calls)
  const androidQrBtn = document.getElementById("btn-generate-android-qr");
  const androidQrPanel = document.getElementById("android-qr-panel");
  const androidQrBox = document.getElementById("android-qr-box");
  const androidServerInput = document.getElementById("android-server-input");
  const androidServerUrlEl = document.getElementById("android-server-url");
  const androidCodeEl = document.getElementById("android-pair-code");
  const androidExpiryEl = document.getElementById("android-pair-expiry");
  const androidLocalhostWarnEl = document.getElementById("android-localhost-warn");
  const androidStatusEl = document.getElementById("android-qr-status");
  const androidCopyServerBtn = document.getElementById("btn-copy-android-server");
  const androidCopyBtn = document.getElementById("btn-copy-android-code");
  let lastAndroidCode = "";

  if (androidCopyServerBtn) {
    androidCopyServerBtn.addEventListener("click", () => {
      const val = (androidServerUrlEl && androidServerUrlEl.textContent || "").trim()
        || (androidServerInput && androidServerInput.value || "").trim();
      copyText(val, androidCopyServerBtn);
    });
  }
  if (androidCopyBtn) {
    androidCopyBtn.addEventListener("click", () => copyText(lastAndroidCode, androidCopyBtn));
  }
  if (androidServerInput) {
    androidServerInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        generateAndroidQr();
      }
    });
  }

  async function generateAndroidQr() {
    if (!androidQrBtn || !DEEP_LINK_URL || androidQrBtn.disabled) return;
    const requestedServer = androidServerInput ? androidServerInput.value.trim() : "";
    androidQrBtn.disabled = true;
    if (androidStatusEl) androidStatusEl.textContent = "Gerando QR Code de uso único…";
    try {
      const res = await fetch(DEEP_LINK_URL, {
        method: "POST",
        headers: {
          "X-CSRFToken": getCsrfToken(),
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({ kind: "android", server_url: requestedServer }),
        credentials: "same-origin",
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        if (androidStatusEl) {
          androidStatusEl.textContent = data && data.error === "invalid_server_url"
            ? "Endereço inválido ou fora de ALLOWED_HOSTS/rede local."
            : "Não foi possível gerar o QR Code agora.";
        }
        return;
      }
      lastAndroidCode = data.code || "";
      const formatted = lastAndroidCode.length === 8
        ? lastAndroidCode.slice(0, 4) + "-" + lastAndroidCode.slice(4)
        : lastAndroidCode;
      if (data.server) {
        if (androidServerUrlEl) androidServerUrlEl.textContent = data.server;
        if (androidServerInput) androidServerInput.value = data.server;
      }
      if (androidCodeEl) androidCodeEl.textContent = "Código: " + formatted;
      if (androidExpiryEl) androidExpiryEl.textContent = "expira em 5 min";
      if (androidLocalhostWarnEl) {
        const srv = String(data.server || PANEL_ORIGIN).toLowerCase();
        androidLocalhostWarnEl.hidden = !(srv.includes("localhost") || srv.includes("127.0.0.1"));
      }
      if (androidQrBox && typeof data.qr_svg === "string") {
        const parsed = new DOMParser().parseFromString(data.qr_svg, "image/svg+xml");
        const svgEl = parsed.documentElement;
        androidQrBox.textContent = "";
        if (svgEl && svgEl.tagName.toLowerCase() === "svg") {
          svgEl.style.width = "180px";
          svgEl.style.height = "180px";
          androidQrBox.appendChild(document.importNode(svgEl, true));
        }
      }
      if (androidQrPanel) androidQrPanel.hidden = false;
      androidQrBtn.textContent = "Gerar novo QR Code";
      if (androidStatusEl) androidStatusEl.textContent = "Escaneie o QR Code no app MemCard Android.";
    } catch (_) {
      if (androidStatusEl) androidStatusEl.textContent = "Falha de comunicação com o servidor.";
    } finally {
      androidQrBtn.disabled = false;
    }
  }

  if (androidQrBtn && DEEP_LINK_URL) {
    androidQrBtn.addEventListener("click", generateAndroidQr);
  }

  if (window.location.hash && window.location.hash.replace(/^#/, "") === "mobile") {
    selectDest("mobile");
  }

  // Reveal WebDAV password (CSRF-protected)
  const revealBtn = document.getElementById("btn-reveal-webdav-pass");
  const passEl = document.getElementById("webdav-pass-value");
  let revealed = false;
  let cachedPass = "";

  if (revealBtn && passEl && REVEAL_URL) {
    revealBtn.addEventListener("click", async () => {
      if (revealed) {
        passEl.textContent = "••••••••••••";
        revealBtn.textContent = "Revelar";
        revealed = false;
        return;
      }
      if (!cachedPass) {
        try {
          const res = await fetch(REVEAL_URL, {
            method: "POST",
            headers: { "X-CSRFToken": getCsrfToken(), Accept: "application/json" },
            credentials: "same-origin",
          });
          const data = await res.json();
          if (res.ok && data.configured && data.password) {
            cachedPass = data.password;
          } else {
            passEl.textContent = "Não configurada";
            return;
          }
        } catch (_) {
          passEl.textContent = "Erro ao revelar";
          return;
        }
      }
      passEl.textContent = cachedPass;
      revealBtn.textContent = "Ocultar";
      revealed = true;
    });
  }

  // Test WebDAV connectivity
  const testStatusEl = document.getElementById("webdav-test-status");
  root.querySelectorAll("[data-test-folder]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const folder = btn.dataset.testFolder || "jksv";
      if (!TEST_WEBDAV_URL) return;
      btn.disabled = true;
      if (testStatusEl) testStatusEl.textContent = "Testando conexão WebDAV…";
      try {
        const form = new FormData();
        form.append("origin", DEFAULT_ORIGIN);
        form.append("username", DEFAULT_USER);
        form.append("folder", folder);
        form.append("use_env_password", "1");
        const res = await fetch(TEST_WEBDAV_URL, {
          method: "POST",
          headers: { "X-CSRFToken": getCsrfToken(), Accept: "application/json" },
          body: form,
          credentials: "same-origin",
        });
        const data = await res.json();
        if (testStatusEl) {
          testStatusEl.textContent = data.ok
            ? "✓ WebDAV respondeu normalmente (" + (data.message || "OK") + ")."
            : "⚠ " + (data.message || data.error || "Falha ao testar WebDAV.");
        }
      } catch (_) {
        if (testStatusEl) testStatusEl.textContent = "⚠ Falha ao comunicar com o servidor.";
      } finally {
        btn.disabled = false;
      }
    });
  });
})();
