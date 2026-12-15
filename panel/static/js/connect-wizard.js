(function () {
  "use strict";

  const root = document.getElementById("connect-wizard-root");
  if (!root) return;

  const PLACEHOLDER_PASS = root.dataset.placeholderPass || "SUA_SENHA_WEBDAV";
  const DEFAULT_ORIGIN = root.dataset.defaultOrigin || "";
  const DEFAULT_USER = root.dataset.defaultUser || "memcard";
  const DEFAULT_EMU = root.dataset.defaultEmu || "PPSSPP-Ext";
  const HAS_ENV_PASS = root.dataset.hasEnvPass === "1";
  const REVEAL_URL = root.dataset.revealUrl || "";
  const TEST_WEBDAV_URL = root.dataset.testWebdavUrl || "";
  const SAVE_SWITCH_SYNC_URL = root.dataset.saveSwitchSyncUrl || "";
  const SWITCH_AGENT_URL = window.location.origin + (root.dataset.switchAgentPath || "");

  const originInput = document.getElementById("cfg-origin");
  const userInput = document.getElementById("cfg-username");
  const passInput = document.getElementById("cfg-password");
  const emuInput = document.getElementById("cfg-emulator");
  const curlFolderSelect = document.getElementById("cfg-curl-folder");
  const togglePassBtn = document.getElementById("btn-toggle-pass");
  const revealEnvBtn = document.getElementById("btn-reveal-env-pass");
  const revealStatus = document.getElementById("reveal-status");
  const jksvJsonStatus = document.getElementById("jksv-json-status");
  const jksvJsonError = document.getElementById("jksv-json-error");
  const switchSyncJsonStatus = document.getElementById("switch-sync-json-status");
  const switchSyncJsonError = document.getElementById("switch-sync-json-error");

  const summaryOriginEl = document.getElementById("summary-origin");
  const summaryUserEl = document.getElementById("summary-user");
  const passBannerEl = document.getElementById("switch-pass-banner");

  const INITIAL_STATIC_DEFAULTS = {
    ludusavi_service: valOf("code-ludusavi-service"),
    ludusavi_timer: valOf("code-ludusavi-timer"),
    switch_sync_json: valOf("code-switch-sync-json"),
    switch_sync_service: valOf("code-switch-sync-service"),
    switch_sync_timer: valOf("code-switch-sync-timer"),
  };

  // Automatic .env credentials by default when configured on the server
  let usingEnvPassword = HAS_ENV_PASS;
  let envPasswordLoaded = false;

  function valOf(id) {
    const el = document.getElementById(id);
    return el ? el.value : "";
  }

  function getCsrfToken() {
    const input = document.querySelector("input[name='csrfmiddlewaretoken']");
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function normalizeOrigin(raw) {
    let val = (raw || "").trim().replace(/\/+$/, "");
    if (!val) return DEFAULT_ORIGIN;
    if (!/^https?:\/\//i.test(val)) val = "http://" + val;
    return val;
  }

  function sanitizeSegment(raw) {
    const cleaned = (raw || "").trim().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+|[-.]+$/g, "");
    return cleaned || DEFAULT_EMU;
  }

  function escapeCfg(val) {
    return val.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  }

  function shellSingleQuote(val) {
    return "'" + val.replace(/'/g, "'\"'\"'") + "'";
  }

  function heredocDelimiter(content, base) {
    const lines = new Set((content || "").split(/\r?\n/));
    let delim = base || "EOF";
    let suffix = 1;
    while (lines.has(delim)) {
      delim = (base || "EOF") + "_" + suffix;
      suffix += 1;
    }
    return delim;
  }

  function currentValues() {
    const origin = normalizeOrigin(originInput ? originInput.value : DEFAULT_ORIGIN);
    const username = (userInput ? userInput.value : "").trim() || DEFAULT_USER;
    const rawPass = passInput ? (passInput.value || "") : "";
    const password = rawPass || PLACEHOLDER_PASS;
    const emulator = sanitizeSegment(emuInput ? emuInput.value : DEFAULT_EMU);
    const curlFolder = curlFolderSelect ? curlFolderSelect.value : "retroarch";
    return { origin, username, rawPass, password, emulator, curlFolder };
  }

  function generateSnippet(key) {
    const { origin, username, password, emulator, curlFolder } = currentValues();
    if (key === "retroarch") {
      return (
        "# MemCard — RetroArch 1.22+ Cloud Sync (WebDAV)\n" +
        "# Edite o retroarch.cfg sempre com o RetroArch FECHADO.\n" +
        'cloud_sync_enable = "true"\n' +
        'cloud_sync_driver = "webdav"\n' +
        'webdav_url = "' + escapeCfg(origin) + '/retroarch/"\n' +
        'webdav_username = "' + escapeCfg(username) + '"\n' +
        'webdav_password = "' + escapeCfg(password) + '"\n' +
        'cloud_sync_destructive = "false"\n' +
        'cloud_sync_sync_mode = "0"\n' +
        'cloud_sync_sync_saves = "true"\n' +
        'cloud_sync_sync_configs = "false"\n' +
        'cloud_sync_sync_thumbs = "false"\n' +
        'cloud_sync_sync_system = "false"\n' +
        'savefiles_in_content_dir = "false"\n' +
        'savestates_in_content_dir = "false"\n' +
        'sort_savefiles_enable = "true"\n' +
        'sort_savestates_enable = "true"\n'
      );
    }
    if (key === "jksv") {
      return JSON.stringify({ origin, basepath: "jksv", username, password }, null, 4) + "\n";
    }
    if (key === "jksv_pc_rclone") {
      return (
        "# 1. Criar o remote WebDAV /jksv/ no rclone (uma única vez)\n" +
        "rclone config create memcard-jksv webdav url=" + shellSingleQuote(origin + "/jksv/") +
        " vendor=other user=" + shellSingleQuote(username) +
        " pass=" + shellSingleQuote(password) + "\n\n" +
        "# 2. Sincronizar manualmente Switch <-> PC (teste com --dry-run primeiro)\n" +
        "python3 ~/memcard/scripts/switch-pc-sync.py --dry-run\n" +
        "python3 ~/memcard/scripts/switch-pc-sync.py\n\n" +
        "# 3. Opcional: usar como wrapper estilo Steam Cloud no atalho do jogo\n" +
        "python3 ~/memcard/scripts/switch-pc-sync.py --game 'Super Mario Odyssey' --wrap -- /caminho/do/OdysseyRecomp\n"
      );
    }
    if (key === "switch_sync_install") {
      const svc = (valOf("code-switch-sync-service") || INITIAL_STATIC_DEFAULTS.switch_sync_service).replace(/\n+$/, "");
      const tmr = (valOf("code-switch-sync-timer") || INITIAL_STATIC_DEFAULTS.switch_sync_timer).replace(/\n+$/, "");
      const svcDelim = heredocDelimiter(svc, "EOF");
      const tmrDelim = heredocDelimiter(tmr, "EOF");
      return (
        "mkdir -p ~/.config/systemd/user\n\n" +
        "cat <<'" + svcDelim + "' > ~/.config/systemd/user/switch-sync.service\n" +
        svc + "\n" + svcDelim + "\n\n" +
        "cat <<'" + tmrDelim + "' > ~/.config/systemd/user/switch-sync.timer\n" +
        tmr + "\n" + tmrDelim + "\n\n" +
        "systemctl --user daemon-reload\n" +
        "systemctl --user enable --now switch-sync.timer\n"
      );
    }
    if (key === "ludusavi_rclone") {
      return (
        "# 1. Criar o remote WebDAV no rclone (uma única vez)\n" +
        "rclone config create memcard-pc webdav url=" + shellSingleQuote(origin + "/pc/") +
        " vendor=other user=" + shellSingleQuote(username) +
        " pass=" + shellSingleQuote(password) + "\n\n" +
        "# 2. Fazer backup com o Ludusavi e enviar ao MemCard\n" +
        "ludusavi backup --force\n" +
        "rclone copy ~/ludusavi-backup memcard-pc:\n"
      );
    }
    if (key === "standalone") {
      return (
        "# 1. Criar o remote WebDAV (uma única vez)\n" +
        "rclone config create memcard-standalone webdav url=" + shellSingleQuote(origin + "/standalone/") +
        " vendor=other user=" + shellSingleQuote(username) +
        " pass=" + shellSingleQuote(password) + "\n\n" +
        "# 2a. Backup unidirecional (1 aparelho) — seguro (" + emulator + ")\n" +
        "rclone copy /caminho/dos/saves/" + emulator + " memcard-standalone:" + emulator + "\n\n" +
        "# 2b. Sync bidirecional (2+ aparelhos) — rode com --resync na 1ª vez\n" +
        "# rclone bisync /caminho/dos/saves/" + emulator + " memcard-standalone:" + emulator + " --resync\n" +
        "# rclone bisync /caminho/dos/saves/" + emulator + " memcard-standalone:" + emulator + "\n"
      );
    }
    if (key === "curl") {
      const creds = shellSingleQuote(username + ":" + password);
      const target = shellSingleQuote(origin + "/" + curlFolder + "/memcard-teste.txt");
      return (
        "curl -f -u " + creds + " -T /etc/hostname " + target + "\n" +
        "curl -f -u " + creds + " -X DELETE " + target + "\n"
      );
    }
    if (key === "ludusavi_install") {
      const svc = (valOf("code-ludusavi-service") || INITIAL_STATIC_DEFAULTS.ludusavi_service).replace(/\n+$/, "");
      const tmr = (valOf("code-ludusavi-timer") || INITIAL_STATIC_DEFAULTS.ludusavi_timer).replace(/\n+$/, "");
      const svcDelim = heredocDelimiter(svc, "EOF");
      const tmrDelim = heredocDelimiter(tmr, "EOF");
      return (
        "mkdir -p ~/.config/systemd/user\n\n" +
        "cat <<'" + svcDelim + "' > ~/.config/systemd/user/ludusavi-sync.service\n" +
        svc + "\n" + svcDelim + "\n\n" +
        "cat <<'" + tmrDelim + "' > ~/.config/systemd/user/ludusavi-sync.timer\n" +
        tmr + "\n" + tmrDelim + "\n\n" +
        "systemctl --user daemon-reload\n" +
        "systemctl --user enable --now ludusavi-sync.timer\n"
      );
    }
    if (key in INITIAL_STATIC_DEFAULTS) {
      return INITIAL_STATIC_DEFAULTS[key];
    }
    return "";
  }

  function setDirtyState(textarea, isDirty) {
    textarea.dataset.dirty = isDirty ? "1" : "0";
    const block = textarea.closest(".code-block");
    if (block) block.classList.toggle("is-dirty", isDirty);
  }

  function validateJsonEditor(textareaId, statusEl, errorEl) {
    const ta = document.getElementById(textareaId);
    if (!ta || !statusEl || !errorEl) return;
    try {
      const parsed = JSON.parse(ta.value);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        statusEl.textContent = "JSON válido";
        statusEl.className = "badge badge-ok";
        errorEl.textContent = "";
      } else {
        statusEl.textContent = "JSON inválido";
        statusEl.className = "badge badge-danger";
        errorEl.textContent = "O conteúdo precisa ser um objeto JSON { ... }.";
      }
    } catch (err) {
      statusEl.textContent = "JSON inválido";
      statusEl.className = "badge badge-danger";
      errorEl.textContent = err && err.message ? err.message : "Erro de sintaxe JSON.";
    }
  }

  function validateJksvJson() {
    validateJsonEditor("code-jksv", jksvJsonStatus, jksvJsonError);
    validateJsonEditor("code-switch-sync-json", switchSyncJsonStatus, switchSyncJsonError);
  }

  function updateServerSummary() {
    const { origin, username, rawPass } = currentValues();
    if (summaryOriginEl) summaryOriginEl.textContent = origin;
    if (summaryUserEl) summaryUserEl.textContent = username;
    if (passBannerEl) {
      if (rawPass) {
        passBannerEl.className = "badge badge-ok";
        passBannerEl.textContent = usingEnvPassword ? "✓ Senha .env pronta" : "✓ Senha personalizada";
      } else if (usingEnvPassword && HAS_ENV_PASS) {
        passBannerEl.className = "badge badge-ok";
        passBannerEl.textContent = "✓ Senha .env automática";
      } else {
        passBannerEl.className = "badge badge-warn";
        passBannerEl.textContent = "Senha não definida";
      }
    }
  }

  function updateInstallerPreviews() {
    const { origin, username, password } = currentValues();
    const pcPrev = document.getElementById("code-switch-pc-preview");
    if (pcPrev) {
      const swTa = document.getElementById("code-switch-sync-json");
      const cfgText = swTa ? swTa.value.trim() : "{}";
      const cfgDelim = heredocDelimiter(cfgText, "MEMCARD_CFG_EOF");
      pcPrev.value = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        "echo '[0/5] Verificando dependências (python3, rclone, curl)...'",
        "if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1 || ! command -v curl >/dev/null 2>&1; then",
        "  if command -v pacman >/dev/null 2>&1; then",
        "    sudo pacman -S --needed --noconfirm python rclone curl",
        "  elif command -v apt-get >/dev/null 2>&1; then",
        "    sudo apt-get update && sudo apt-get install -y python3 rclone curl",
        "  elif command -v dnf >/dev/null 2>&1; then",
        "    sudo dnf install -y python3 rclone curl",
        "  else",
        "    echo 'Erro: instale python3, rclone e curl manualmente.' >&2; exit 1",
        "  fi",
        "fi",
        "",
        "echo '[1/5] Baixando agente memcard-switch-sync...'",
        "mkdir -p ~/.local/bin ~/.config/memcard ~/.config/systemd/user",
        "curl -fsSL " + shellSingleQuote(SWITCH_AGENT_URL) + " -o ~/.local/bin/memcard-switch-sync",
        "chmod +x ~/.local/bin/memcard-switch-sync",
        'for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do',
        '  if [ -f "$rc" ] && ! grep -q ".local/bin" "$rc"; then',
        '    echo \'export PATH="$HOME/.local/bin:$PATH"\' >> "$rc"',
        "  fi",
        "done",
        "",
        "echo '[2/5] Configurando e testando rclone (memcard-jksv)...'",
        "WEBDAV_PASS=" + shellSingleQuote(password),
        'if [ "$WEBDAV_PASS" = ' + shellSingleQuote(PLACEHOLDER_PASS) + ' ] || [ -z "$WEBDAV_PASS" ]; then',
        '  read -rsp \'Digite a senha real do WebDAV (WEBDAV_PASS): \' WEBDAV_PASS; echo ""',
        "fi",
        "rclone config create memcard-jksv webdav url=" + shellSingleQuote(origin + "/jksv/") + " vendor=other user=" + shellSingleQuote(username) + ' pass="$WEBDAV_PASS" >/dev/null',
        "rclone lsd memcard-jksv: >/dev/null",
        "",
        "echo '[3/5] Gravando ~/.config/memcard/switch-sync.json...'",
        "cat <<'" + cfgDelim + "' > ~/.config/memcard/switch-sync.json",
        cfgText,
        cfgDelim,
        "",
        "echo '[4/5] Criando e ativando timer (5 min) + monitor instantâneo (2s)...'",
        "cat <<'MEMCARD_SVC_EOF' > ~/.config/systemd/user/switch-sync.service",
        "[Unit]",
        "Description=Sincronização bidirecional Switch (JKSV) <-> PC (MemCard)",
        "After=network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=oneshot",
        "ExecStart=%h/.local/bin/memcard-switch-sync",
        "MEMCARD_SVC_EOF",
        "",
        "cat <<'MEMCARD_TMR_EOF' > ~/.config/systemd/user/switch-sync.timer",
        "[Unit]",
        "Description=Timer de sincronização Switch (JKSV) <-> PC (MemCard)",
        "",
        "[Timer]",
        "OnCalendar=*:0/5",
        "Persistent=true",
        "",
        "[Install]",
        "WantedBy=timers.target",
        "MEMCARD_TMR_EOF",
        "",
        "cat <<'MEMCARD_WATCH_EOF' > ~/.config/systemd/user/switch-sync-watch.service",
        "[Unit]",
        "Description=Monitor instantâneo de trocas de perfil Switch <-> PC (MemCard)",
        "After=network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        "ExecStart=%h/.local/bin/memcard-switch-sync --watch --watch-interval 5",
        "Restart=on-failure",
        "RestartSec=5",
        "",
        "[Install]",
        "WantedBy=default.target",
        "MEMCARD_WATCH_EOF",
        "",
        "systemctl --user daemon-reload",
        "systemctl --user enable --now switch-sync.timer switch-sync-watch.service",
        "systemctl --user restart switch-sync-watch.service",
        "",
        "echo '[5/5] Descobrindo jogos e executando 1ª sincronização...'",
        "~/.local/bin/memcard-switch-sync --scan || true",
        "~/.local/bin/memcard-switch-sync || true",
        "echo 'Tudo pronto e sincronizado!'",
      ].join("\n");
    }

    const andPrev = document.getElementById("code-switch-android-preview");
    if (andPrev) {
      const emuNameEl = document.getElementById("input-android-emu-name");
      const emuDirEl = document.getElementById("input-android-emu-dir");
      const emuCreateEl = document.getElementById("chk-android-create-missing");
      const autoRecompsEl = document.getElementById("chk-android-auto-recomps");
      const recompRootsEl = document.getElementById("input-android-recomp-roots");
      const enableTaskerEl = document.getElementById("chk-android-enable-tasker");
      const enableBootEl = document.getElementById("chk-android-enable-boot");
      const createMissing = emuCreateEl ? Boolean(emuCreateEl.checked) : true;
      const autoRecomps = autoRecompsEl ? Boolean(autoRecompsEl.checked) : true;
      const enableTasker = enableTaskerEl ? Boolean(enableTaskerEl.checked) : true;
      const enableBoot = enableBootEl ? Boolean(enableBootEl.checked) : false;

      const selectedEmus = [];
      const seenEmuDirs = new Set();
      document.querySelectorAll(".js-android-emu-preset.btn-primary").forEach((btn) => {
        const rname = (btn.getAttribute("data-emu-name") || "").trim();
        const rdir = (btn.getAttribute("data-emu-dir") || "").trim();
        if (rdir && !seenEmuDirs.has(rdir)) {
          seenEmuDirs.add(rdir);
          selectedEmus.push({
            name: rname || "Emulador Android",
            root_dir: rdir,
            process_names: [],
            create_missing: createMissing,
            enabled: true,
          });
        }
      });
      const customEmuDir = emuDirEl ? emuDirEl.value.trim() : "";
      const customEmuName = (emuNameEl ? emuNameEl.value.trim() : "") || "Eden Android";
      if (customEmuDir && !seenEmuDirs.has(customEmuDir)) {
        seenEmuDirs.add(customEmuDir);
        selectedEmus.unshift({
          name: customEmuName,
          root_dir: customEmuDir,
          process_names: [],
          create_missing: createMissing,
          enabled: true,
        });
      }
      if (selectedEmus.length === 0 && !autoRecomps) {
        selectedEmus.push({
          name: customEmuName,
          root_dir: customEmuDir || "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
          process_names: [],
          create_missing: createMissing,
          enabled: true,
        });
      }

      const defaultRecompRoots = [
        "/storage/emulated/0/Games",
        "/storage/emulated/0/Documents",
        "/storage/emulated/0/Download",
      ];
      let recompRoots = defaultRecompRoots.slice();
      if (recompRootsEl && recompRootsEl.value.trim()) {
        const parsedRoots = recompRootsEl.value
          .replace(/,/g, "\n")
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean);
        if (parsedRoots.length > 0) recompRoots = parsedRoots;
      }

      const swTa = document.getElementById("code-switch-sync-json");
      let savedProf = "";
      let savedGameProfs = {};
      let initPol = "newest";
      if (swTa) {
        try {
          const parsed = JSON.parse(swTa.value);
          if (parsed && typeof parsed === "object") {
            savedProf = parsed.jksv_profile || "";
            savedGameProfs = parsed.game_profiles || {};
            initPol = parsed.initial_conflict_policy || "newest";
          }
        } catch (err) {}
      }
      const andCfg = {
        remote: "memcard-jksv:",
        state_dir: "~/.local/state/memcard/switch-sync",
        pc_prefix: "Android - ",
        pc_zip_mode: "fixed",
        cleanup_old_pc_zips: true,
        preserve_local_paths: true,
        remote_config_sync: true,
        auto_discover_recomps: autoRecomps,
        auto_scan_mounted_drives: false,
        recomp_scan_roots: recompRoots,
        recomp_exclude_dirs: [
          "Android",
          "DCIM",
          "Pictures",
          "Movies",
          "Music",
          "Podcasts",
          "Alarms",
          "Notifications",
          "Ringtones",
          "Audiobooks",
          "Recordings",
        ],
        auto_wrap_desktop: false,
        notify_on_sync: true,
        agent_url: SWITCH_AGENT_URL,
        initial_conflict_policy: initPol,
        jksv_profile: savedProf,
        game_profiles: savedGameProfs,
        emulator_save_roots: selectedEmus,
        games: [],
      };
      const andCfgText = JSON.stringify(andCfg, null, 2);
      const andCfgDelim = heredocDelimiter(andCfgText, "MEMCARD_CFG_EOF");
      const previewLines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        "echo '[0/5] Instalando python, rclone e curl no Termux...'",
        "if command -v pkg >/dev/null 2>&1; then",
        "  if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1 || ! command -v curl >/dev/null 2>&1; then",
        "    pkg update -y && pkg install -y python rclone curl",
        "  fi",
        "fi",
        'if [ ! -d "$HOME/storage/shared" ] && command -v termux-setup-storage >/dev/null 2>&1; then',
        "  termux-setup-storage || true; sleep 2",
        "fi",
        "",
        "echo '[1/5] Baixando agente memcard-switch-sync...'",
        "mkdir -p ~/.local/bin ~/.config/memcard ~/.shortcuts",
        "curl -fsSL " + shellSingleQuote(SWITCH_AGENT_URL) + " -o ~/.local/bin/memcard-switch-sync",
        "chmod +x ~/.local/bin/memcard-switch-sync",
        'if [ ! -f "$HOME/.bashrc" ] || ! grep -q ".local/bin" "$HOME/.bashrc"; then',
        '  echo \'export PATH="$HOME/.local/bin:$PATH"\' >> "$HOME/.bashrc"',
        "fi",
        "",
        "echo '[2/5] Configurando e testando rclone (memcard-jksv)...'",
        "WEBDAV_PASS=" + shellSingleQuote(password),
        'if [ "$WEBDAV_PASS" = ' + shellSingleQuote(PLACEHOLDER_PASS) + ' ] || [ -z "$WEBDAV_PASS" ]; then',
        '  read -rsp \'Digite a senha real do WebDAV (WEBDAV_PASS): \' WEBDAV_PASS; echo ""',
        "fi",
        "rclone config create memcard-jksv webdav url=" + shellSingleQuote(origin + "/jksv/") + " vendor=other user=" + shellSingleQuote(username) + ' pass="$WEBDAV_PASS" >/dev/null',
        "rclone lsd memcard-jksv: >/dev/null",
        "",
        "echo '[3/5] Gravando ~/.config/memcard/switch-sync.json (Android)...'",
        "cat <<'" + andCfgDelim + "' > ~/.config/memcard/switch-sync.json",
        andCfgText,
        andCfgDelim,
        "",
        "echo '[4/5] Criando atalhos 1-toque para Termux:Widget / Tasker / Boot...'",
        'cat <<\'WIDGET_EOF\' > "$HOME/.shortcuts/Sync Switch (MemCard).sh"',
        "#!/data/data/com.termux/files/usr/bin/bash",
        "~/.local/bin/memcard-switch-sync",
        "echo ''",
        "read -rp 'Concluído! Pressione Enter para fechar...' _",
        "WIDGET_EOF",
        'chmod +x "$HOME/.shortcuts/Sync Switch (MemCard).sh"',
        'cat <<\'WATCH_WIDGET_EOF\' > "$HOME/.shortcuts/Monitor Switch Live (MemCard).sh"',
        "#!/data/data/com.termux/files/usr/bin/bash",
        "~/.local/bin/memcard-switch-sync --watch --watch-interval 2",
        "WATCH_WIDGET_EOF",
        'chmod +x "$HOME/.shortcuts/Monitor Switch Live (MemCard).sh"',
        'cat <<\'SCAN_WIDGET_EOF\' > "$HOME/.shortcuts/Descobrir Jogos (MemCard).sh"',
        "#!/data/data/com.termux/files/usr/bin/bash",
        "~/.local/bin/memcard-switch-sync --scan",
        "echo ''",
        "read -rp 'Descoberta concluída! Pressione Enter para fechar...' _",
        "SCAN_WIDGET_EOF",
        'chmod +x "$HOME/.shortcuts/Descobrir Jogos (MemCard).sh"',
      ];
      if (enableTasker) {
        previewLines.push(
          'mkdir -p "$HOME/.termux/tasker"',
          'cat <<\'TASKER_EOF\' > "$HOME/.termux/tasker/memcard-sync.sh"',
          "#!/data/data/com.termux/files/usr/bin/bash",
          "~/.local/bin/memcard-switch-sync",
          "TASKER_EOF",
          'chmod +x "$HOME/.termux/tasker/memcard-sync.sh"'
        );
      }
      if (enableBoot) {
        previewLines.push(
          'mkdir -p "$HOME/.termux/boot"',
          'cat <<\'BOOT_EOF\' > "$HOME/.termux/boot/memcard-watch.sh"',
          "#!/data/data/com.termux/files/usr/bin/bash",
          "termux-wake-lock || true",
          "exec ~/.local/bin/memcard-switch-sync --watch --watch-interval 5",
          "BOOT_EOF",
          'chmod +x "$HOME/.termux/boot/memcard-watch.sh"'
        );
      }
      previewLines.push(
        "",
        "echo '[5/5] Descobrindo jogos (emuladores + recomps) e executando 1ª sincronização...'",
        "~/.local/bin/memcard-switch-sync --scan || true",
        "~/.local/bin/memcard-switch-sync || true",
        "echo 'Tudo pronto e sincronizado no Android!'"
      );
      andPrev.value = previewLines.join("\n");
    }
  }

  function syncDownloadForms() {
    const { origin, username, rawPass, emulator } = currentValues();
    updateServerSummary();
    updateInstallerPreviews();
    document.querySelectorAll(".download-config-form").forEach(function (form) {
      const o = form.querySelector("input[name='origin']");
      const u = form.querySelector("input[name='username']");
      const p = form.querySelector("input[name='password']");
      const e = form.querySelector("input[name='emulator']");
      const envFlag = form.querySelector("input[name='use_env_password']");
      const customField = form.querySelector("input[name='custom_content']");
      const cfgJsonField = form.querySelector("input[name='config_json']");
      const sourceId = form.getAttribute("data-editor-source");
      const sourceEl = sourceId ? document.getElementById(sourceId) : null;

      if (o) o.value = origin;
      if (u) u.value = username;
      if (p) p.value = rawPass;
      if (e) e.value = emulator;
      if (envFlag) envFlag.value = (!rawPass && usingEnvPassword && HAS_ENV_PASS) || (usingEnvPassword && HAS_ENV_PASS) ? "1" : "0";
      if (customField && sourceEl) {
        // Only send custom_content if the user actually edited the snippet manually;
        // otherwise let the server inject the .env password cleanly via use_env_password=1.
        customField.value = sourceEl.dataset.dirty === "1" ? sourceEl.value : "";
      }
      if (cfgJsonField) {
        const swTa = document.getElementById("code-switch-sync-json");
        if (swTa) cfgJsonField.value = swTa.value;
      }
    });
  }

  function updateAllSnippets(forceKeys) {
    const { origin, emulator } = currentValues();
    const urlRa = document.getElementById("url-retroarch");
    if (urlRa) urlRa.textContent = origin + "/retroarch/";
    const urlPc = document.getElementById("url-pc");
    if (urlPc) urlPc.textContent = origin + "/pc/";
    const urlStandalone = document.getElementById("url-standalone");
    if (urlStandalone) urlStandalone.textContent = origin + "/standalone/" + emulator + "/";

    document.querySelectorAll("textarea.code-editor[data-editor-key]").forEach(function (ta) {
      const key = ta.getAttribute("data-editor-key");
      const shouldForce = Array.isArray(forceKeys) && forceKeys.indexOf(key) !== -1;
      if (shouldForce) {
        ta.value = generateSnippet(key);
        setDirtyState(ta, false);
      } else if (ta.dataset.dirty !== "1" && !(key in INITIAL_STATIC_DEFAULTS)) {
        ta.value = generateSnippet(key);
      }
    });

    validateJksvJson();
    syncDownloadForms();
  }

  // Silently fetch .env password on demand when copying snippets/commands
  function ensureEnvPasswordLoaded() {
    if (!HAS_ENV_PASS || !usingEnvPassword || envPasswordLoaded || (passInput && passInput.value)) {
      return Promise.resolve();
    }
    if (!REVEAL_URL) return Promise.resolve();
    return fetch(REVEAL_URL, {
      method: "POST",
      headers: {
        "X-CSRFToken": getCsrfToken(),
        "Accept": "application/json",
      },
      credentials: "same-origin",
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.configured && data.password) {
          if (passInput) passInput.value = data.password;
          envPasswordLoaded = true;
          usingEnvPassword = true;
          updateAllSnippets();
        }
      })
      .catch(() => null);
  }

  // ---------- Wizard State Machine ----------
  const TARGET_LABELS = {
    "switch-pc": "Switch ↔ PC",
    "switch-console": "Switch (JKSV)",
    "retroarch": "RetroArch",
    "pc-ludusavi": "PC (Jogos nativos)",
    "standalone": "Standalone",
    "switch-android": "Android (Termux)",
  };

  let wizardState = {
    step: 1,
    target: null,
    pcOs: "linux",
    ludusaviOs: "linux",
  };

  const step1El = document.getElementById("wizard-step-1");
  const step2El = document.getElementById("wizard-step-2");
  const step3El = document.getElementById("wizard-step-3");
  const stepperBtns = {
    1: document.getElementById("stepper-btn-1"),
    2: document.getElementById("stepper-btn-2"),
    3: document.getElementById("stepper-btn-3"),
  };
  const step1Label = document.getElementById("stepper-target-label");

  function hasStep2(target) {
    return target === "switch-pc" || target === "pc-ludusavi" || target === "standalone" || target === "switch-android";
  }

  function renderWizard() {
    if (step1El) step1El.hidden = wizardState.step !== 1;
    if (step2El) step2El.hidden = wizardState.step !== 2;
    if (step3El) step3El.hidden = wizardState.step !== 3;

    // Show matching sub-panels in step 2 and step 3
    document.querySelectorAll("[data-wizard-step2]").forEach((el) => {
      el.hidden = el.getAttribute("data-wizard-step2") !== wizardState.target;
    });
    document.querySelectorAll("[data-wizard-step3]").forEach((el) => {
      el.hidden = el.getAttribute("data-wizard-step3") !== wizardState.target;
    });

    // Update target selection cards
    document.querySelectorAll("[data-wizard-target]").forEach((btn) => {
      btn.classList.toggle("is-selected", btn.getAttribute("data-wizard-target") === wizardState.target);
    });

    // Update OS sub-views in Step 3 for Switch-PC and PC-Ludusavi
    document.querySelectorAll("[data-switch-pc-os-view]").forEach((el) => {
      el.hidden = el.getAttribute("data-switch-pc-os-view") !== wizardState.pcOs;
    });
    document.querySelectorAll("[data-ludusavi-os-view]").forEach((el) => {
      el.hidden = el.getAttribute("data-ludusavi-os-view") !== wizardState.ludusaviOs;
    });

    // Sync Stepper indicator
    if (step1Label) {
      step1Label.textContent = wizardState.target ? TARGET_LABELS[wizardState.target] : "O que conectar";
    }
    const needs2 = hasStep2(wizardState.target);
    if (stepperBtns[2]) {
      stepperBtns[2].hidden = wizardState.target ? !needs2 : false;
      const sep2 = document.getElementById("stepper-sep-2");
      if (sep2) sep2.hidden = wizardState.target ? !needs2 : false;
    }

    [1, 2, 3].forEach((n) => {
      const btn = stepperBtns[n];
      if (!btn) return;
      const isActive = wizardState.step === n;
      const isDone = wizardState.step > n && Boolean(wizardState.target);
      btn.classList.toggle("is-active", isActive);
      btn.classList.toggle("is-done", isDone);
      btn.disabled = n > 1 && !wizardState.target;
    });
  }

  function selectTarget(target, jumpToStep, updateHash) {
    if (!TARGET_LABELS[target]) return;
    wizardState.target = target;
    if (jumpToStep) {
      wizardState.step = jumpToStep;
    } else {
      wizardState.step = hasStep2(target) ? 2 : 3;
    }
    renderWizard();
    if (updateHash) {
      try { history.replaceState(null, "", "#" + target); } catch (err) {}
    }
  }

  document.querySelectorAll("[data-wizard-target]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectTarget(btn.getAttribute("data-wizard-target"), null, true);
    });
  });

  document.querySelectorAll("[data-wizard-goto]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetStep = Number(btn.getAttribute("data-wizard-goto"));
      if (targetStep === 1) {
        wizardState.step = 1;
        renderWizard();
      } else if (wizardState.target) {
        wizardState.step = targetStep;
        renderWizard();
      }
    });
  });

  // OS choosers (Step 2)
  document.querySelectorAll("[data-pick-switch-os]").forEach((btn) => {
    btn.addEventListener("click", () => {
      wizardState.pcOs = btn.getAttribute("data-pick-switch-os") || "linux";
      document.querySelectorAll("[data-pick-switch-os]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
      });
      renderWizard();
    });
  });

  document.querySelectorAll("[data-pick-ludusavi-os]").forEach((btn) => {
    btn.addEventListener("click", () => {
      wizardState.ludusaviOs = btn.getAttribute("data-pick-ludusavi-os") || "linux";
      document.querySelectorAll("[data-pick-ludusavi-os]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
      });
      renderWizard();
    });
  });

  // Emulator quick chips for Standalone
  document.querySelectorAll("[data-pick-standalone-emu]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (emuInput) {
        emuInput.value = btn.getAttribute("data-pick-standalone-emu") || DEFAULT_EMU;
        updateAllSnippets();
      }
      document.querySelectorAll("[data-pick-standalone-emu]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
      });
    });
  });

  // Modals (Server config & Diagnostics)
  function wireModal(openSelector, modalId) {
    const modal = document.getElementById(modalId);
    if (!modal) return { open: () => {}, close: () => {} };
    const open = () => { modal.hidden = false; };
    const close = () => { modal.hidden = true; };
    document.querySelectorAll(openSelector).forEach((b) => b.addEventListener("click", open));
    modal.querySelectorAll("[data-modal-close]").forEach((b) => b.addEventListener("click", close));
    modal.addEventListener("click", (ev) => {
      if (ev.target === modal) close();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !modal.hidden) close();
    });
    return { open, close };
  }

  const serverModal = wireModal("[data-open-server-modal]", "modal-server-config");
  const diagModal = wireModal("[data-open-diag-modal]", "modal-diagnostics");

  // Support deep links from Dashboard / Game Detail (#switch-pc, #jksv, #retroarch, #pc, #standalone, #diagnostics)
  if (window.location.hash) {
    const h = window.location.hash.replace(/^#/, "");
    if (h === "diagnostics") {
      diagModal.open();
    } else if (h === "jksv" || h === "switch-console") {
      selectTarget("switch-console", 3, false);
    } else if (h === "pc" || h === "pc-ludusavi") {
      selectTarget("pc-ludusavi", 2, false);
    } else if (h === "switch-pc") {
      selectTarget("switch-pc", 3, false);
    } else if (h === "switch-android") {
      selectTarget("switch-android", 3, false);
    } else if (TARGET_LABELS[h]) {
      selectTarget(h, null, false);
    }
  }
  renderWizard();

  // Auto-load password when user opens a "Ver/editar arquivo" disclosure
  document.querySelectorAll("details[data-load-env-on-open]").forEach((det) => {
    det.addEventListener("toggle", () => {
      if (det.open) ensureEnvPasswordLoaded();
    });
  });

  // Track direct edits in code editor textareas
  document.querySelectorAll("textarea.code-editor[data-editor-key]").forEach((ta) => {
    ta.dataset.dirty = "0";
    ta.addEventListener("input", () => {
      const key = ta.getAttribute("data-editor-key");
      const generated = generateSnippet(key);
      setDirtyState(ta, ta.value !== generated);
      if (key === "jksv" || key === "switch_sync_json") validateJksvJson();
      if (key === "ludusavi_service" || key === "ludusavi_timer") {
        const installTa = document.getElementById("code-ludusavi-install");
        if (installTa && installTa.dataset.dirty !== "1") {
          installTa.value = generateSnippet("ludusavi_install");
        }
      }
      if (key === "switch_sync_service" || key === "switch_sync_timer") {
        const installTa = document.getElementById("code-switch-sync-install");
        if (installTa && installTa.dataset.dirty !== "1") {
          installTa.value = generateSnippet("switch_sync_install");
        }
      }
      syncDownloadForms();
    });
  });

  document.querySelectorAll(".download-config-form").forEach((form) => {
    form.addEventListener("submit", syncDownloadForms);
  });

  document.querySelectorAll(".reset-editor-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-reset-target");
      const ta = targetId ? document.getElementById(targetId) : null;
      if (!ta) return;
      const key = ta.getAttribute("data-editor-key");
      ta.value = generateSnippet(key);
      setDirtyState(ta, false);
      if (key === "jksv" || key === "switch_sync_json") validateJksvJson();
      syncDownloadForms();
    });
  });

  // Origin presets
  const presetBtns = document.querySelectorAll(".preset-btn");
  presetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (originInput) originInput.value = btn.getAttribute("data-origin") || DEFAULT_ORIGIN;
      presetBtns.forEach((b) => b.classList.remove("btn-primary"));
      btn.classList.add("btn-primary");
      updateAllSnippets();
    });
  });

  [originInput, userInput, passInput, emuInput, curlFolderSelect].forEach((el) => {
    if (!el) return;
    el.addEventListener("input", () => {
      if (el === passInput) {
        usingEnvPassword = !passInput.value && HAS_ENV_PASS;
        envPasswordLoaded = false;
      }
      updateAllSnippets();
    });
    el.addEventListener("change", () => updateAllSnippets());
  });

  if (togglePassBtn && passInput) {
    togglePassBtn.addEventListener("click", () => {
      const hidden = passInput.type === "password";
      passInput.type = hidden ? "text" : "password";
      togglePassBtn.textContent = hidden ? "Ocultar" : "Mostrar";
    });
  }

  if (revealEnvBtn) {
    revealEnvBtn.addEventListener("click", () => {
      revealEnvBtn.disabled = true;
      if (revealStatus) revealStatus.textContent = "Carregando senha configurada no servidor...";
      usingEnvPassword = true;
      envPasswordLoaded = false;
      if (passInput) passInput.value = "";
      ensureEnvPasswordLoaded().then(() => {
        if (revealStatus) {
          revealStatus.textContent = envPasswordLoaded
            ? "Senha do .env preenchida nos arquivos e comandos."
            : "WEBDAV_PASS não está definida no ambiente do painel.";
        }
        revealEnvBtn.disabled = false;
      });
    });
  }

  // Copy buttons (auto-resolve .env password for commands/snippets that contain credentials)
  function fallbackCopy(text, onDone) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      onDone();
    } catch (err) {}
    document.body.removeChild(ta);
  }

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-copy-target");
      const needsCreds = btn.getAttribute("data-needs-creds") === "1";
      const originalLabel = btn.textContent;

      function doCopy() {
        const target = document.getElementById(targetId);
        if (!target) return;
        const text = "value" in target && target.tagName === "TEXTAREA"
          ? target.value
          : (target.textContent || "");

        function markCopied() {
          btn.textContent = "Copiado!";
          btn.classList.add("btn-ok");
          setTimeout(() => {
            btn.textContent = originalLabel;
            btn.classList.remove("btn-ok");
          }, 1500);
        }

        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(markCopied).catch(() => fallbackCopy(text, markCopied));
        } else {
          fallbackCopy(text, markCopied);
        }
      }

      if (needsCreds) {
        btn.disabled = true;
        ensureEnvPasswordLoaded().finally(() => {
          btn.disabled = false;
          doCopy();
        });
      } else {
        doCopy();
      }
    });
  });

  // ---------- Switch Visual Multi-Game & Emulator Root Builder ----------
  (function initSwitchVisualBuilder() {
    const jsonTa = document.getElementById("code-switch-sync-json");
    const gamesContainer = document.getElementById("switch-games-builder");
    const emusContainer = document.getElementById("switch-emu-roots-list");
    if (!jsonTa || !gamesContainer || !emusContainer) return;

    const PROFILES = {
      odyssey: {
        label: "Super Mario Odyssey Recomp",
        process_names: ["OdysseyRecomp", "SuperOdyssey"],
        required_files: ["Common.bin"],
        default_dir: "~/.local/share/super-odyssey-pc-recomp/save/save_0",
      },
      wonder: {
        label: "SuperWonders (Mario Wonder Recomp)",
        process_names: ["SuperWonders", "wonder"],
        required_files: ["game_data.sav"],
        default_dir: "~/.local/share/superwonders/user/save",
      },
      recomp: {
        label: "Recomp genérico (PC)",
        process_names: [],
        required_files: [],
        default_dir: "~/Games/MeuRecomp/save",
      },
      eden: {
        label: "Eden / Yuzu / Sudachi",
        process_names: ["eden", "yuzu", "sudachi", "citron"],
        required_files: [],
        default_dir: "~/.local/share/eden/nand/user/save/0000000000000000/<USER_ID>/<TITLE_ID>",
      },
      ryujinx: {
        label: "Ryujinx",
        process_names: ["Ryujinx"],
        required_files: [],
        default_dir: "~/.config/Ryujinx/bis/user/save/<ID>",
      },
    };

    let stateObj = {
      remote: "memcard-jksv:",
      state_dir: "~/.local/state/memcard/switch-sync",
      pc_prefix: "PC - ",
      jksv_profile: "",
      auto_discover_recomps: true,
      auto_scan_mounted_drives: true,
      recomp_scan_roots: ["~/.local/share", "~/.config", "~/Games", "~/.var/app"],
      recomp_exclude_dirs: [],
      initial_conflict_policy: "newest",
      remote_config_sync: true,
      auto_wrap_desktop: true,
      wrap_emulators: false,
      notify_on_sync: true,
      save_debounce_seconds: 3,
      emulator_save_roots: [],
      games: [],
    };

    try {
      const parsed = JSON.parse(jsonTa.value);
      if (parsed && typeof parsed === "object") {
        stateObj = Object.assign(stateObj, parsed);
        if (!Array.isArray(stateObj.recomp_scan_roots)) {
          stateObj.recomp_scan_roots = ["~/.local/share", "~/.config", "~/Games", "~/.var/app"];
        }
        if (!Array.isArray(stateObj.recomp_exclude_dirs)) stateObj.recomp_exclude_dirs = [];
        if (!Array.isArray(stateObj.emulator_save_roots)) stateObj.emulator_save_roots = [];
        if (!Array.isArray(stateObj.games)) stateObj.games = [];
      }
    } catch (err) {}

    const chkAutoRecomps = document.getElementById("chk-auto-discover-recomps");
    const chkAutoMountedDrives = document.getElementById("chk-auto-scan-mounted-drives");
    const chkRemoteCfg = document.getElementById("chk-remote-config-sync");
    const chkAutoWrap = document.getElementById("chk-auto-wrap-desktop");
    const chkWrapEmulators = document.getElementById("chk-wrap-emulators");
    const chkNotifyOnSync = document.getElementById("chk-notify-on-sync");
    const selInitPolicy = document.getElementById("sel-initial-conflict-policy");
    const inputJksvProfile = document.getElementById("input-jksv-profile");
    const profileChipBtns = document.querySelectorAll(".js-pick-jksv-profile");
    const scanRootsContainer = document.getElementById("switch-scan-roots-list");
    const inputAddScanRoot = document.getElementById("input-add-scan-root");
    const btnAddScanRoot = document.getElementById("btn-add-scan-root");
    const excludeDirsContainer = document.getElementById("switch-exclude-dirs-list");
    const inputAddExcludeDir = document.getElementById("input-add-exclude-dir");
    const btnAddExcludeDir = document.getElementById("btn-add-exclude-dir");
    const btnTriggerRemoteScan = document.getElementById("btn-trigger-remote-scan");
    const remoteScanStatus = document.getElementById("remote-scan-status");

    function updateProfileChipStyles() {
      const current = (stateObj.jksv_profile || "").trim().toLowerCase();
      profileChipBtns.forEach((btn) => {
        const val = (btn.getAttribute("data-profile") || "").trim().toLowerCase();
        btn.classList.toggle("btn-primary", val === current);
      });
    }

    function renderChipList(container, arr, emptyText, onRemove) {
      if (!container) return;
      container.innerHTML = "";
      if (!arr.length) {
        const empty = document.createElement("span");
        empty.className = "muted";
        empty.style.fontSize = "0.78rem";
        empty.textContent = emptyText;
        container.appendChild(empty);
        return;
      }
      arr.forEach((item, idx) => {
        const chip = document.createElement("span");
        chip.className = "badge";
        const text = document.createElement("span");
        text.className = "mono";
        text.textContent = item;
        chip.appendChild(text);

        const rm = document.createElement("button");
        rm.type = "button";
        rm.textContent = "×";
        rm.style.cssText = "background:none;border:none;color:inherit;cursor:pointer;padding:0;font-weight:700;";
        rm.addEventListener("click", () => onRemove(idx));
        chip.appendChild(rm);
        container.appendChild(chip);
      });
    }

    function renderScanRoots() {
      renderChipList(scanRootsContainer, stateObj.recomp_scan_roots, "Usando pastas padrão.", (idx) => {
        stateObj.recomp_scan_roots.splice(idx, 1);
        renderScanRoots();
        pushStateToJson();
      });
    }

    function renderExcludeDirs() {
      renderChipList(excludeDirsContainer, stateObj.recomp_exclude_dirs, "Nenhuma exclusão extra.", (idx) => {
        stateObj.recomp_exclude_dirs.splice(idx, 1);
        renderExcludeDirs();
        pushStateToJson();
      });
    }

    function addFromInput(inp, list, renderFn) {
      if (!inp) return;
      const val = inp.value.trim();
      if (!val) return;
      if (list.indexOf(val) === -1) {
        list.push(val);
        renderFn();
        pushStateToJson();
      }
      inp.value = "";
      inp.focus();
    }

    if (btnAddScanRoot) btnAddScanRoot.addEventListener("click", () => addFromInput(inputAddScanRoot, stateObj.recomp_scan_roots, renderScanRoots));
    if (inputAddScanRoot) inputAddScanRoot.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); addFromInput(inputAddScanRoot, stateObj.recomp_scan_roots, renderScanRoots); }
    });
    if (btnAddExcludeDir) btnAddExcludeDir.addEventListener("click", () => addFromInput(inputAddExcludeDir, stateObj.recomp_exclude_dirs, renderExcludeDirs));
    if (inputAddExcludeDir) inputAddExcludeDir.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); addFromInput(inputAddExcludeDir, stateObj.recomp_exclude_dirs, renderExcludeDirs); }
    });

    function syncAutoControlsFromState() {
      if (chkAutoRecomps) chkAutoRecomps.checked = stateObj.auto_discover_recomps !== false;
      if (chkAutoMountedDrives) chkAutoMountedDrives.checked = stateObj.auto_scan_mounted_drives !== false;
      if (chkRemoteCfg) chkRemoteCfg.checked = stateObj.remote_config_sync !== false;
      if (chkAutoWrap) chkAutoWrap.checked = stateObj.auto_wrap_desktop !== false;
      if (chkWrapEmulators) chkWrapEmulators.checked = Boolean(stateObj.wrap_emulators);
      if (chkNotifyOnSync) chkNotifyOnSync.checked = stateObj.notify_on_sync !== false;
      if (selInitPolicy) selInitPolicy.value = stateObj.initial_conflict_policy || "newest";
      if (inputJksvProfile) inputJksvProfile.value = stateObj.jksv_profile || "";
      updateProfileChipStyles();
      renderScanRoots();
      renderExcludeDirs();
    }

    [
      [chkAutoRecomps, "auto_discover_recomps"],
      [chkAutoMountedDrives, "auto_scan_mounted_drives"],
      [chkRemoteCfg, "remote_config_sync"],
      [chkAutoWrap, "auto_wrap_desktop"],
      [chkWrapEmulators, "wrap_emulators"],
      [chkNotifyOnSync, "notify_on_sync"],
    ].forEach(([el, key]) => {
      if (!el) return;
      el.addEventListener("change", () => {
        stateObj[key] = el.checked;
        pushStateToJson();
      });
    });

    if (selInitPolicy) {
      selInitPolicy.addEventListener("change", () => {
        stateObj.initial_conflict_policy = selInitPolicy.value;
        pushStateToJson();
      });
    }
    if (inputJksvProfile) {
      inputJksvProfile.addEventListener("input", () => {
        stateObj.jksv_profile = inputJksvProfile.value.trim();
        updateProfileChipStyles();
        pushStateToJson();
      });
    }
    profileChipBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = (btn.getAttribute("data-profile") || "").trim();
        stateObj.jksv_profile = chosen;
        if (inputJksvProfile) inputJksvProfile.value = chosen;
        updateProfileChipStyles();
        pushStateToJson();
      });
    });

    if (btnTriggerRemoteScan) {
      btnTriggerRemoteScan.addEventListener("click", () => {
        const url = btnTriggerRemoteScan.getAttribute("data-url");
        if (!url) return;
        btnTriggerRemoteScan.disabled = true;
        if (remoteScanStatus) remoteScanStatus.textContent = "Publicando sinal de --scan...";
        const fd = new FormData();
        const csrf = getCsrfToken();
        if (csrf) fd.append("csrfmiddlewaretoken", csrf);
        const vals = currentValues();
        fd.append("origin", vals.origin);
        fd.append("username", vals.username);
        if (vals.rawPass) fd.append("password", vals.rawPass);
        fetch(url, { method: "POST", body: fd, credentials: "same-origin" })
          .then((r) => r.json())
          .then((data) => {
            if (remoteScanStatus) remoteScanStatus.textContent = (data && data.detail) || "Sinal enviado.";
          })
          .catch(() => {
            if (remoteScanStatus) remoteScanStatus.textContent = "Erro ao enviar sinal de --scan.";
          })
          .finally(() => {
            btnTriggerRemoteScan.disabled = false;
          });
      });
    }

    document.querySelectorAll(".js-remap-discovered").forEach((btn) => {
      btn.addEventListener("click", () => {
        const folder = (btn.getAttribute("data-folder") || "").trim();
        const ldir = (btn.getAttribute("data-local-dir") || "").trim();
        if (!folder) return;
        const existing = stateObj.games.find((g) => (g.jksv_folder || "").toLowerCase() === folder.toLowerCase());
        if (existing) {
          existing.local_dir = ldir || existing.local_dir;
          existing.enabled = true;
        } else {
          stateObj.games.push({
            name: folder,
            jksv_folder: folder,
            local_dir: ldir || "~/Games/" + folder,
            process_names: [],
            required_files: [],
            slot_map: {},
            enabled: true,
          });
        }
        const detailsEl = document.getElementById("details-switch-manual-games");
        if (detailsEl) detailsEl.open = true;
        renderGames();
        pushStateToJson();
      });
    });

    document.querySelectorAll(".js-disable-discovered").forEach((btn) => {
      btn.addEventListener("click", () => {
        const folder = (btn.getAttribute("data-folder") || "").trim();
        const ldir = (btn.getAttribute("data-local-dir") || "").trim();
        if (!folder) return;
        const existing = stateObj.games.find((g) => (g.jksv_folder || "").toLowerCase() === folder.toLowerCase());
        if (existing) {
          existing.enabled = false;
        } else {
          stateObj.games.push({
            name: folder,
            jksv_folder: folder,
            local_dir: ldir || "~/Games/" + folder,
            process_names: [],
            required_files: [],
            slot_map: {},
            enabled: false,
          });
        }
        renderGames();
        pushStateToJson();
      });
    });

    function detectProfile(g) {
      const req = (g.required_files || []).map((x) => String(x).toLowerCase());
      const procs = (g.process_names || []).map((x) => String(x).toLowerCase());
      if (req.indexOf("common.bin") !== -1 || procs.indexOf("odysseyrecomp") !== -1) return "odyssey";
      if (req.indexOf("game_data.sav") !== -1 || procs.indexOf("superwonders") !== -1) return "wonder";
      if (procs.indexOf("ryujinx") !== -1 && procs.indexOf("eden") === -1) return "ryujinx";
      if (procs.indexOf("eden") !== -1 || procs.indexOf("yuzu") !== -1) return "eden";
      return "recomp";
    }

    function pushStateToJson() {
      jsonTa.value = JSON.stringify(stateObj, null, 2) + "\n";
      setDirtyState(jsonTa, true);
      validateJksvJson();
      syncDownloadForms();
    }

    function renderEmuRoots() {
      emusContainer.innerHTML = "";
      if (!stateObj.emulator_save_roots.length) {
        const empty = document.createElement("div");
        empty.className = "muted";
        empty.style.fontSize = "0.8rem";
        empty.textContent = "Opcional: adicione Eden ou Sudachi/Yuzu acima se usa emulador de Switch no PC.";
        emusContainer.appendChild(empty);
        return;
      }

      stateObj.emulator_save_roots.forEach((emu, idx) => {
        const row = document.createElement("div");
        row.className = "setting-row";
        row.style.cssText = "display:flex;flex-direction:column;gap:0.45rem;";

        const top = document.createElement("div");
        top.style.cssText = "display:flex;gap:0.5rem;flex-wrap:wrap;align-items:center;";

        const nameInput = document.createElement("input");
        nameInput.type = "text";
        nameInput.className = "input";
        nameInput.style.maxWidth = "155px";
        nameInput.value = emu.name || "";
        nameInput.placeholder = "Nome";
        nameInput.addEventListener("input", () => { emu.name = nameInput.value.trim() || "Emulador"; pushStateToJson(); });

        const dirInput = document.createElement("input");
        dirInput.type = "text";
        dirInput.className = "input mono";
        dirInput.style.flex = "1 1 240px";
        dirInput.value = emu.root_dir || "";
        dirInput.placeholder = "~/.local/share/eden/nand/user/save/0000000000000000";
        dirInput.addEventListener("input", () => { emu.root_dir = dirInput.value.trim(); pushStateToJson(); });

        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "btn btn-danger btn-sm";
        rmBtn.textContent = "Remover";
        rmBtn.addEventListener("click", () => { stateObj.emulator_save_roots.splice(idx, 1); renderEmuRoots(); pushStateToJson(); });

        top.append(nameInput, dirInput, rmBtn);
        row.appendChild(top);

        const opt = document.createElement("label");
        opt.style.cssText = "display:inline-flex;align-items:center;gap:0.35rem;font-size:0.78rem;color:var(--text-secondary);cursor:pointer;";
        const chk = document.createElement("input");
        chk.type = "checkbox";
        chk.checked = Boolean(emu.create_missing);
        chk.addEventListener("change", () => { emu.create_missing = chk.checked; pushStateToJson(); });
        opt.append(chk, document.createTextNode("Criar pasta automaticamente para jogos novos vindos do Switch"));
        row.appendChild(opt);
        emusContainer.appendChild(row);
      });
    }

    function renderGames() {
      gamesContainer.innerHTML = "";
      if (!stateObj.games.length) {
        const empty = document.createElement("div");
        empty.className = "muted";
        empty.style.fontSize = "0.8rem";
        empty.textContent = "Nenhuma regra manual configurada (recomps em pastas padrão são descobertos sozinhos).";
        gamesContainer.appendChild(empty);
        return;
      }

      stateObj.games.forEach((g, idx) => {
        const card = document.createElement("div");
        card.className = "setting-row";
        card.style.cssText = "display:flex;flex-direction:column;gap:0.5rem;";

        const row1 = document.createElement("div");
        row1.style.cssText = "display:flex;gap:0.5rem;flex-wrap:wrap;align-items:center;";

        const folderInput = document.createElement("input");
        folderInput.type = "text";
        folderInput.className = "input";
        folderInput.setAttribute("list", "jksv-folders-datalist");
        folderInput.style.flex = "1 1 200px";
        folderInput.placeholder = "Pasta no JKSV";
        folderInput.value = g.jksv_folder || g.name || "";
        folderInput.addEventListener("input", () => { g.jksv_folder = folderInput.value.trim(); g.name = g.jksv_folder || "Jogo"; pushStateToJson(); });

        const profSelect = document.createElement("select");
        profSelect.className = "select";
        const currentProf = detectProfile(g);
        Object.keys(PROFILES).forEach((key) => {
          const opt = document.createElement("option");
          opt.value = key;
          opt.textContent = PROFILES[key].label;
          if (key === currentProf) opt.selected = true;
          profSelect.appendChild(opt);
        });
        profSelect.addEventListener("change", () => {
          const spec = PROFILES[profSelect.value];
          if (spec) {
            g.process_names = spec.process_names.slice();
            g.required_files = spec.required_files.slice();
            if (!g.local_dir || g.local_dir.indexOf("~/Games/") === 0) {
              g.local_dir = spec.default_dir;
              dirInput.value = g.local_dir;
            }
            pushStateToJson();
          }
        });

        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "btn btn-danger btn-sm";
        rmBtn.textContent = "Remover";
        rmBtn.addEventListener("click", () => { stateObj.games.splice(idx, 1); renderGames(); pushStateToJson(); });

        row1.append(folderInput, profSelect, rmBtn);
        card.appendChild(row1);

        const dirInput = document.createElement("input");
        dirInput.type = "text";
        dirInput.className = "input mono";
        dirInput.style.width = "100%";
        dirInput.placeholder = "Pasta de saves no PC (ex.: ~/Games/MeuRecomp/save)";
        dirInput.value = g.local_dir || "";
        dirInput.addEventListener("input", () => { g.local_dir = dirInput.value.trim(); pushStateToJson(); });
        card.appendChild(dirInput);

        gamesContainer.appendChild(card);
      });
    }

    function addGameEntry(folderName) {
      const cleanName = (folderName || "").trim();
      if (cleanName && stateObj.games.some((g) => (g.jksv_folder || "").toLowerCase() === cleanName.toLowerCase())) {
        return;
      }
      const lowName = cleanName.toLowerCase();
      const isOdyssey = lowName.indexOf("odyssey") !== -1;
      const isWonder = lowName.indexOf("wonder") !== -1;
      stateObj.games.push({
        name: cleanName || "Novo Jogo",
        jksv_folder: cleanName,
        local_dir: isOdyssey
          ? "~/.local/share/super-odyssey-pc-recomp/save/save_0"
          : (isWonder ? "~/.local/share/superwonders/user/save" : (cleanName ? "~/Games/" + cleanName + "/save" : "~/Games/MeuRecomp/save")),
        process_names: isOdyssey ? ["OdysseyRecomp", "SuperOdyssey"] : (isWonder ? ["SuperWonders", "wonder"] : []),
        required_files: isOdyssey ? ["Common.bin"] : (isWonder ? ["game_data.sav"] : []),
        slot_map: {},
        enabled: true,
      });
      renderGames();
      pushStateToJson();
    }

    function addEmuRoot(name, rootDir, procs) {
      stateObj.emulator_save_roots.push({
        name,
        root_dir: rootDir,
        process_names: procs,
        create_missing: false,
        enabled: true,
      });
      renderEmuRoots();
      pushStateToJson();
    }

    const pickInput = document.getElementById("input-pick-jksv-game");
    const btnAddGame = document.getElementById("btn-add-switch-game");
    function handleAddFromPicker() {
      addGameEntry(pickInput ? pickInput.value.trim() : "");
      if (pickInput) { pickInput.value = ""; pickInput.focus(); }
    }
    if (btnAddGame) btnAddGame.addEventListener("click", handleAddFromPicker);
    if (pickInput) pickInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); handleAddFromPicker(); }
    });

    const btnSaveList = document.getElementById("btn-save-switch-list");
    const saveStatusEl = document.getElementById("switch-sync-save-status");
    if (btnSaveList && saveStatusEl) {
      btnSaveList.addEventListener("click", () => {
        btnSaveList.disabled = true;
        saveStatusEl.textContent = "Salvando configuração no painel...";
        saveStatusEl.style.color = "";
        const { origin, username, rawPass } = currentValues();
        const body = new URLSearchParams();
        body.set("config_json", jsonTa.value);
        body.set("origin", origin);
        body.set("username", username);
        if (rawPass) body.set("password", rawPass);
        fetch(SAVE_SWITCH_SYNC_URL, {
          method: "POST",
          headers: {
            "X-CSRFToken": getCsrfToken(),
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
          },
          credentials: "same-origin",
          body: body.toString(),
        })
          .then((r) => r.json())
          .then((data) => {
            saveStatusEl.textContent = data.detail || "Salvo!";
            saveStatusEl.style.color = data.ok ? "var(--ok)" : "var(--danger)";
          })
          .catch(() => {
            saveStatusEl.textContent = "Erro ao salvar configuração no painel.";
            saveStatusEl.style.color = "var(--danger)";
          })
          .finally(() => {
            btnSaveList.disabled = false;
          });
      });
    }

    const btnEden = document.getElementById("btn-add-emu-eden");
    if (btnEden) btnEden.addEventListener("click", () => addEmuRoot("Eden", "~/.local/share/eden/nand/user/save/0000000000000000", ["eden"]));
    const btnSudachi = document.getElementById("btn-add-emu-sudachi");
    if (btnSudachi) btnSudachi.addEventListener("click", () => addEmuRoot("Yuzu / Sudachi", "~/.local/share/sudachi/nand/user/save/0000000000000000", ["yuzu", "sudachi", "citron"]));
    const btnCustomEmu = document.getElementById("btn-add-emu-custom");
    if (btnCustomEmu) btnCustomEmu.addEventListener("click", () => addEmuRoot("Emulador Switch", "~/.local/share/emulador/nand/user/save/0000000000000000", []));

    syncAutoControlsFromState();
    renderEmuRoots();
    renderGames();
    syncDownloadForms();

    // Android (Termux) preset & form sync
    const andName = document.getElementById("input-android-emu-name");
    const andDir = document.getElementById("input-android-emu-dir");
    const andCreate = document.getElementById("chk-android-create-missing");
    const andAutoRecomps = document.getElementById("chk-android-auto-recomps");
    const andRecompRoots = document.getElementById("input-android-recomp-roots");
    const andEnableTasker = document.getElementById("chk-android-enable-tasker");
    const andEnableBoot = document.getElementById("chk-android-enable-boot");
    const hidAndName = document.getElementById("hid-android-emu-name");
    const hidAndDir = document.getElementById("hid-android-emu-dir");
    const hidAndEmus = document.getElementById("hid-android-emulators");
    const hidAndCreate = document.getElementById("hid-android-create-missing");
    const hidAndAutoRecomps = document.getElementById("hid-android-auto-recomps");
    const hidAndRecompRoots = document.getElementById("hid-android-recomp-roots");
    const hidAndTasker = document.getElementById("hid-android-enable-tasker");
    const hidAndBoot = document.getElementById("hid-android-enable-boot");

    const andNoneBtn = document.getElementById("btn-android-emu-none");

    function updateAndroidNoneState() {
      const hasPreset = document.querySelectorAll(".js-android-emu-preset.btn-primary").length > 0;
      const hasCustom = Boolean(andDir && andDir.value.trim());
      const isNone = !hasPreset && !hasCustom;
      if (andNoneBtn) {
        andNoneBtn.classList.toggle("btn-primary", isNone);
        andNoneBtn.setAttribute("aria-pressed", isNone ? "true" : "false");
      }
    }

    function syncAndroidHidden() {
      const createMissing = andCreate ? Boolean(andCreate.checked) : true;
      if (hidAndName && andName) hidAndName.value = andName.value.trim();
      if (hidAndDir && andDir) hidAndDir.value = andDir.value.trim();
      if (hidAndCreate && andCreate) hidAndCreate.value = createMissing ? "1" : "0";
      if (hidAndAutoRecomps && andAutoRecomps) {
        hidAndAutoRecomps.value = andAutoRecomps.checked ? "1" : "0";
      }
      if (hidAndRecompRoots && andRecompRoots) {
        hidAndRecompRoots.value = andRecompRoots.value.trim();
      }
      if (hidAndTasker && andEnableTasker) {
        hidAndTasker.value = andEnableTasker.checked ? "1" : "0";
      }
      if (hidAndBoot && andEnableBoot) {
        hidAndBoot.value = andEnableBoot.checked ? "1" : "0";
      }
      if (hidAndEmus) {
        const list = [];
        const seen = new Set();
        document.querySelectorAll(".js-android-emu-preset.btn-primary").forEach((btn) => {
          const rname = (btn.getAttribute("data-emu-name") || "").trim();
          const rdir = (btn.getAttribute("data-emu-dir") || "").trim();
          if (rdir && !seen.has(rdir)) {
            seen.add(rdir);
            list.push({ name: rname, root_dir: rdir, create_missing: createMissing });
          }
        });
        const customDir = andDir ? andDir.value.trim() : "";
        const customName = (andName ? andName.value.trim() : "") || "Emulador Android";
        if (customDir && !seen.has(customDir)) {
          list.unshift({ name: customName, root_dir: customDir, create_missing: createMissing });
        }
        hidAndEmus.value = JSON.stringify(list);
      }
      updateAndroidNoneState();
      updateInstallerPreviews();
    }
    if (andName) andName.addEventListener("input", syncAndroidHidden);
    if (andDir) andDir.addEventListener("input", syncAndroidHidden);
    if (andCreate) andCreate.addEventListener("change", syncAndroidHidden);
    if (andAutoRecomps) andAutoRecomps.addEventListener("change", syncAndroidHidden);
    if (andRecompRoots) andRecompRoots.addEventListener("input", syncAndroidHidden);
    if (andEnableTasker) andEnableTasker.addEventListener("change", syncAndroidHidden);
    if (andEnableBoot) andEnableBoot.addEventListener("change", syncAndroidHidden);
    if (andNoneBtn) {
      andNoneBtn.addEventListener("click", () => {
        document.querySelectorAll(".js-android-emu-preset").forEach((b) => {
          b.classList.remove("btn-primary");
          b.setAttribute("aria-pressed", "false");
        });
        if (andName) andName.value = "";
        if (andDir) andDir.value = "";
        if (andAutoRecomps) andAutoRecomps.checked = true;
        syncAndroidHidden();
      });
    }
    document.querySelectorAll(".js-android-emu-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        const isActive = btn.classList.toggle("btn-primary");
        btn.setAttribute("aria-pressed", isActive ? "true" : "false");
        const activeBtns = Array.from(
          document.querySelectorAll(".js-android-emu-preset.btn-primary")
        );
        if (activeBtns.length > 0) {
          const primary = isActive ? btn : activeBtns[0];
          if (andName) andName.value = primary.getAttribute("data-emu-name") || "";
          if (andDir) andDir.value = primary.getAttribute("data-emu-dir") || "";
        } else {
          if (andName) andName.value = "";
          if (andDir) andDir.value = "";
        }
        syncAndroidHidden();
      });
    });
    syncAndroidHidden();
  })();

  // Active WebDAV diagnostic test
  const testWebdavBtn = document.getElementById("btn-test-webdav");
  const testWebdavRes = document.getElementById("webdav-test-result");
  if (testWebdavBtn && testWebdavRes) {
    testWebdavBtn.addEventListener("click", () => {
      const { origin, username, rawPass, curlFolder } = currentValues();
      testWebdavBtn.disabled = true;
      testWebdavRes.textContent = "Testando PROPFIND em " + origin + "/" + curlFolder + "/...";
      testWebdavRes.style.color = "";
      const body = new URLSearchParams();
      body.set("origin", origin);
      body.set("username", username);
      body.set("password", rawPass);
      body.set("use_env_password", usingEnvPassword && HAS_ENV_PASS ? "1" : "0");
      body.set("folder", curlFolder);
      fetch(TEST_WEBDAV_URL, {
        method: "POST",
        headers: {
          "X-CSRFToken": getCsrfToken(),
          "Accept": "application/json",
          "Content-Type": "application/x-www-form-urlencoded",
        },
        credentials: "same-origin",
        body: body.toString(),
      })
        .then((r) => r.json())
        .then((data) => {
          testWebdavRes.textContent = data.detail || "Teste concluído.";
          testWebdavRes.style.color = data.ok ? "var(--ok)" : "var(--danger)";
        })
        .catch(() => {
          testWebdavRes.textContent = "Erro ao executar teste no servidor.";
          testWebdavRes.style.color = "var(--danger)";
        })
        .finally(() => {
          testWebdavBtn.disabled = false;
        });
    });
  }

  // App Pairing (QR / One-time code) modal
  const PAIRING_CREATE_URL = root.getAttribute("data-pairing-create-url") || "";
  const openPairingBtn = document.getElementById("btn-open-pairing-modal");
  const pairingModal = document.getElementById("modal-app-pairing");
  const genPairingBtn = document.getElementById("btn-generate-pairing");
  const pairingStatus = document.getElementById("pairing-status");
  const pairingResultBox = document.getElementById("pairing-result-box");
  const pairingCodeOut = document.getElementById("pairing-code-output");
  const pairingQrJson = document.getElementById("pairing-qr-json");

  function requestNewPairingCode() {
    if (!PAIRING_CREATE_URL || !genPairingBtn) return;
    genPairingBtn.disabled = true;
    if (pairingStatus) {
      pairingStatus.textContent = "Gerando código efêmero...";
      pairingStatus.style.color = "";
    }
    fetch(PAIRING_CREATE_URL, {
      method: "POST",
      headers: {
        "X-CSRFToken": getCsrfToken(),
        "Accept": "application/json",
      },
      credentials: "same-origin",
    })
      .then((res) => res.json().then((d) => ({ ok: res.ok, data: d })))
      .then(({ ok, data }) => {
        if (!ok || !data || !data.ok) {
          throw new Error((data && data.detail) || "Erro ao gerar código.");
        }
        if (pairingCodeOut) pairingCodeOut.value = data.code || "";
        if (pairingQrJson) {
          pairingQrJson.value = JSON.stringify(data.qr_payload || {}, null, 2);
        }
        if (pairingResultBox) pairingResultBox.hidden = false;
        if (pairingStatus) {
          pairingStatus.textContent = "✓ Código ativo por 5 minutos (uso único).";
          pairingStatus.style.color = "var(--ok)";
        }
      })
      .catch((err) => {
        if (pairingStatus) {
          pairingStatus.textContent = "✗ " + (err && err.message ? err.message : "Falha ao gerar código.");
          pairingStatus.style.color = "var(--danger)";
        }
      })
      .finally(() => {
        genPairingBtn.disabled = false;
      });
  }

  if (openPairingBtn && pairingModal) {
    openPairingBtn.addEventListener("click", () => {
      pairingModal.hidden = false;
      if (pairingCodeOut && !pairingCodeOut.value) {
        requestNewPairingCode();
      }
    });
  }
  if (genPairingBtn) {
    genPairingBtn.addEventListener("click", requestNewPairingCode);
  }

  validateJksvJson();
  syncDownloadForms();
})();
