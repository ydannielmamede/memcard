use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use crate::domain::errors::{AppResult, DomainError};
use crate::infrastructure::local::pc_agent::sanitize_std_command;
use crate::infrastructure::local::proton_health::discover_steam_libraries;
use crate::infrastructure::local::srm::write_file_atomic;

pub const VCREDIST_X64_URL: &str = "https://aka.ms/vs/17/release/vc_redist.x64.exe";
const VCREDIST_CACHE_FILENAME: &str = "VC_redist.x64.exe";
const MIN_PE_BYTES: u64 = 1024 * 1024; // 1 MiB
const MAX_DOWNLOAD_BYTES: usize = 64 * 1024 * 1024; // 64 MiB
const PE_VERSION_PROBE_BYTES: usize = 4 * 1024 * 1024; // 4 MiB
const VS_VERSION_INFO_UTF16LE: &[u8] = b"V\0S\0_\0V\0E\0R\0S\0I\0O\0N\0_\0I\0N\0F\0O\0\0\0";
const VS_FFI_SIGNATURE: [u8; 4] = [0xBD, 0x04, 0xEF, 0xFE]; // 0xFEEF04BD LE
const VS_FFI_STRUC_VERSION: u32 = 0x0001_0000;
const VCRUN14_MAJOR_VERSION: u16 = 14;
const LEGACY_VCREDIST_DIRS: &[&str] = &["2005", "2008", "2010", "2012", "2013"];
const INSTALL_TIMEOUT: Duration = Duration::from_secs(120);
const WINESERVER_WAIT_TIMEOUT: Duration = Duration::from_secs(45);
const DLL_PROBE_BYTES: usize = 4096;
const WINE_BUILTIN_MARKER: &[u8] = b"Wine builtin DLL";
static STASH_COUNTER: AtomicU64 = AtomicU64::new(0);

const VCRUN140_SYSTEM32_DLLS: &[&str] = &[
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "concrt140.dll",
    "vccorlib140.dll",
    "vcomp140.dll",
];

fn resolve_pfx_dir(prefix_root: &Path) -> PathBuf {
    let nested = prefix_root.join("pfx");
    if nested.is_dir() {
        nested
    } else {
        prefix_root.to_path_buf()
    }
}

fn read_dll_header(path: &Path) -> Option<Vec<u8>> {
    let meta = fs::metadata(path).ok()?;
    if !meta.is_file() || meta.len() == 0 {
        return None;
    }
    let mut file = File::open(path).ok()?;
    let to_read = (meta.len() as usize).min(DLL_PROBE_BYTES);
    let mut buf = vec![0u8; to_read];
    let n = file.read(&mut buf).ok()?;
    buf.truncate(n);
    Some(buf)
}

fn contains_subslice(haystack: &[u8], needle: &[u8]) -> bool {
    if needle.is_empty() || haystack.len() < needle.len() {
        return false;
    }
    haystack.windows(needle.len()).any(|w| w == needle)
}

/// Retorna `true` se o arquivo (seguindo symlink) for uma DLL stub builtin do Wine/Proton.
pub fn is_wine_builtin_dll(path: &Path) -> bool {
    let Some(header) = read_dll_header(path) else {
        return false;
    };
    contains_subslice(&header, WINE_BUILTIN_MARKER)
}

/// Retorna `true` somente se a DLL for um PE nativo da Microsoft (não stub do Wine/Proton).
pub fn is_native_windows_dll(path: &Path) -> bool {
    let Some(header) = read_dll_header(path) else {
        return false;
    };
    header.starts_with(b"MZ") && !contains_subslice(&header, WINE_BUILTIN_MARKER)
}

fn has_valid_pe_header(path: &Path) -> bool {
    let Ok(meta) = fs::metadata(path) else {
        return false;
    };
    if !meta.is_file() || meta.len() < MIN_PE_BYTES {
        return false;
    }
    let Ok(mut file) = File::open(path) else {
        return false;
    };
    let mut magic = [0u8; 2];
    file.read_exact(&mut magic).is_ok() && magic == *b"MZ"
}

fn parse_pe_file_version_from_bytes(bytes: &[u8]) -> Option<(u16, u16, u16, u16)> {
    if !bytes.starts_with(b"MZ") {
        return None;
    }
    let marker_len = VS_VERSION_INFO_UTF16LE.len();
    if bytes.len() < marker_len + 24 {
        return None;
    }
    let mut search_start = 0usize;
    while let Some(rel) = bytes[search_start..]
        .windows(marker_len)
        .position(|w| w == VS_VERSION_INFO_UTF16LE)
    {
        let pos = search_start + rel;
        let after = pos + marker_len;
        let sig_window_end = (after + 16).min(bytes.len());
        if sig_window_end >= after + VS_FFI_SIGNATURE.len() {
            if let Some(sig_rel) = bytes[after..sig_window_end]
                .windows(VS_FFI_SIGNATURE.len())
                .position(|w| w == VS_FFI_SIGNATURE)
            {
                let sig_abs = after + sig_rel;
                if sig_abs + 24 <= bytes.len() {
                    let struc_ver =
                        u32::from_le_bytes(bytes[sig_abs + 4..sig_abs + 8].try_into().ok()?);
                    if struc_ver == VS_FFI_STRUC_VERSION {
                        let file_ver_ms =
                            u32::from_le_bytes(bytes[sig_abs + 8..sig_abs + 12].try_into().ok()?);
                        let file_ver_ls =
                            u32::from_le_bytes(bytes[sig_abs + 12..sig_abs + 16].try_into().ok()?);
                        let major = (file_ver_ms >> 16) as u16;
                        let minor = (file_ver_ms & 0xffff) as u16;
                        let build = (file_ver_ls >> 16) as u16;
                        let rev = (file_ver_ls & 0xffff) as u16;
                        return Some((major, minor, build, rev));
                    }
                }
            }
        }
        search_start = after;
    }
    None
}

/// Lê a versão `VS_FIXEDFILEINFO` (major, minor, build, rev) de um executável PE.
pub fn read_pe_file_version(path: &Path) -> Option<(u16, u16, u16, u16)> {
    let file = File::open(path).ok()?;
    let mut buf = Vec::new();
    file.take(PE_VERSION_PROBE_BYTES as u64)
        .read_to_end(&mut buf)
        .ok()?;
    parse_pe_file_version_from_bytes(&buf)
}

/// Retorna `true` somente se `path` for um PE válido (≥ 1 MiB) do Visual C++ 2015-2022 (v14.x).
pub fn is_valid_vcrun14_x64_installer(path: &Path) -> bool {
    has_valid_pe_header(path)
        && matches!(
            read_pe_file_version(path),
            Some((VCRUN14_MAJOR_VERSION, _, _, _))
        )
}

fn is_vcrun_x64_reg_header(line: &str) -> bool {
    let low = line.to_ascii_lowercase();
    low.starts_with('[')
        && low.contains(']')
        && (low.contains(r"microsoft\\visualstudio\\14.0\\vc\\runtimes\\x64")
            || low.contains(r"microsoft\visualstudio\14.0\vc\runtimes\x64"))
}

fn system_reg_has_vcrun2022_x64(system_reg_path: &Path) -> bool {
    let Ok(content) = fs::read_to_string(system_reg_path) else {
        return false;
    };
    let mut in_target_section = false;
    for raw_line in content.lines() {
        let line = raw_line.trim();
        if line.starts_with('[') && line.contains(']') {
            in_target_section = is_vcrun_x64_reg_header(line);
            continue;
        }
        if in_target_section {
            let low = line.to_ascii_lowercase().replace(' ', "");
            if low == "\"installed\"=dword:00000001" {
                return true;
            }
        }
    }
    false
}

/// Remove seções stub `VC\Runtimes\x64` do `system.reg` preservando o restante (incluindo x86).
pub fn strip_fake_vcrun_x64_reg_entries(system_reg_path: &Path) -> AppResult<bool> {
    if !system_reg_path.is_file() {
        return Ok(false);
    }
    let content = fs::read_to_string(system_reg_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler system.reg ({}): {err}",
            system_reg_path.display()
        ))
    })?;

    let mut out = String::with_capacity(content.len());
    let mut skipping = false;
    let mut removed = false;

    for segment in content.split_inclusive('\n') {
        let trimmed = segment.trim();
        if trimmed.starts_with('[') && trimmed.contains(']') {
            if is_vcrun_x64_reg_header(trimmed) {
                skipping = true;
                removed = true;
                continue;
            }
            skipping = false;
        }
        if !skipping {
            out.push_str(segment);
        }
    }

    if removed {
        write_file_atomic(system_reg_path, out.as_bytes(), Some(0o644))?;
    }
    Ok(removed)
}

/// Remove apenas DLLs VC++ 140 que sejam symlinks ou stubs `Wine builtin DLL` (nunca nativas).
pub fn remove_wine_builtin_vcrun_dlls(pfx_dir: &Path) -> usize {
    let system32 = pfx_dir.join("drive_c/windows/system32");
    if !system32.is_dir() {
        return 0;
    }
    let mut removed = 0usize;
    for dll in VCRUN140_SYSTEM32_DLLS {
        let path = system32.join(dll);
        let Ok(meta) = fs::symlink_metadata(&path) else {
            continue;
        };
        let is_stub = meta.file_type().is_symlink() || is_wine_builtin_dll(&path);
        if is_stub && fs::remove_file(&path).is_ok() {
            removed += 1;
        }
    }
    removed
}

/// Verifica se o Microsoft Visual C++ 2015-2022 Redistributable (x64) **nativo** está instalado.
pub fn is_vcrun2022_installed(prefix_root: &Path) -> bool {
    let pfx_dir = resolve_pfx_dir(prefix_root);
    let system32 = pfx_dir.join("drive_c/windows/system32");
    let has_native_dlls = is_native_windows_dll(&system32.join("vcruntime140.dll"))
        && is_native_windows_dll(&system32.join("vcruntime140_1.dll"))
        && is_native_windows_dll(&system32.join("msvcp140.dll"));
    if !has_native_dlls {
        return false;
    }
    system_reg_has_vcrun2022_x64(&pfx_dir.join("system.reg"))
}

enum StashedDllKind {
    Symlink(PathBuf),
    File(PathBuf),
}

struct BuiltinDllStash {
    stash_dir: PathBuf,
    entries: Vec<(PathBuf, StashedDllKind)>,
}

impl BuiltinDllStash {
    fn restore_missing(&self) {
        for (orig_path, kind) in &self.entries {
            // Nunca sobrescreve DLL nativa recém-instalada.
            if fs::symlink_metadata(orig_path).is_ok() {
                continue;
            }
            if let Some(parent) = orig_path.parent() {
                let _ = fs::create_dir_all(parent);
            }
            match kind {
                StashedDllKind::Symlink(target) => {
                    #[cfg(unix)]
                    {
                        let _ = std::os::unix::fs::symlink(target, orig_path);
                    }
                    #[cfg(not(unix))]
                    {
                        let _ = target;
                    }
                }
                StashedDllKind::File(stashed_path) => {
                    let _ = fs::copy(stashed_path, orig_path);
                }
            }
        }
    }

    fn cleanup(self) {
        let _ = fs::remove_dir_all(&self.stash_dir);
    }
}

impl Drop for BuiltinDllStash {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.stash_dir);
    }
}

fn stash_wine_builtin_vcrun_dlls(pfx_dir: &Path) -> BuiltinDllStash {
    let seq = STASH_COUNTER.fetch_add(1, Ordering::Relaxed);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let stash_dir = std::env::temp_dir().join(format!(
        "memcard-vcrun-stash-{}-{nanos}-{seq}",
        std::process::id()
    ));
    let mut entries = Vec::new();
    let system32 = pfx_dir.join("drive_c/windows/system32");
    if !system32.is_dir() {
        return BuiltinDllStash { stash_dir, entries };
    }
    for dll in VCRUN140_SYSTEM32_DLLS {
        let path = system32.join(dll);
        let Ok(meta) = fs::symlink_metadata(&path) else {
            continue;
        };
        if meta.file_type().is_symlink() {
            if let Ok(target) = fs::read_link(&path) {
                if fs::remove_file(&path).is_ok() {
                    entries.push((path, StashedDllKind::Symlink(target)));
                }
            }
        } else if is_wine_builtin_dll(&path) {
            if fs::create_dir_all(&stash_dir).is_ok() {
                let stashed_path = stash_dir.join(dll);
                if fs::copy(&path, &stashed_path).is_ok() && fs::remove_file(&path).is_ok() {
                    entries.push((path, StashedDllKind::File(stashed_path)));
                }
            }
        }
    }
    BuiltinDllStash { stash_dir, entries }
}

fn filter_meaningful_proton_stderr_lines(stderr: &str) -> Vec<&str> {
    stderr
        .lines()
        .map(str::trim)
        .filter(|line| {
            !line.is_empty()
                && *line != "ntsync: up and running."
                && !(line.contains("Proton: Error while copying to ")
                    && line.contains("amdxcffx64.dll"))
        })
        .collect()
}

fn scan_dir_for_vcredist(root: &Path, max_depth: usize) -> Vec<PathBuf> {
    if !root.is_dir() {
        return Vec::new();
    }
    let mut found: Vec<((u16, u16, u16, u16), PathBuf)> = Vec::new();
    let mut stack = vec![(root.to_path_buf(), 0usize)];
    while let Some((dir, depth)) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            let name_low = entry.file_name().to_string_lossy().to_ascii_lowercase();
            if meta.is_dir() {
                if depth < max_depth && !LEGACY_VCREDIST_DIRS.contains(&name_low.as_str()) {
                    stack.push((path, depth + 1));
                }
                continue;
            }
            if !meta.is_file() {
                continue;
            }
            let is_match = name_low == "vc_redist.x64.exe"
                || name_low == "vcredist_x64.exe"
                || (name_low.contains("vc_redist")
                    && name_low.contains("x64")
                    && name_low.ends_with(".exe"));
            if is_match && has_valid_pe_header(&path) {
                if let Some(ver) = read_pe_file_version(&path) {
                    if ver.0 == VCRUN14_MAJOR_VERSION {
                        found.push((ver, path));
                    }
                }
            }
        }
    }
    found.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    found.into_iter().map(|(_, p)| p).collect()
}

/// Procura um instalador local válido de `VC_redist.x64.exe`:
/// 1. Cache gerenciado em `<data_dir>/redist/VC_redist.x64.exe`
/// 2. Pasta do jogo (`_Redist`, `_CommonRedist`, `Engine/Extras/Redist`, `Redist`)
/// 3. Bibliotecas Steam (`Steamworks Shared/_CommonRedist/vcredist/*`, priorizando 2022 > 2019 > 2017 > 2015)
pub fn find_local_vcredist_x64_installer(
    data_dir: &Path,
    steam_roots: &[PathBuf],
    game_dir: Option<&Path>,
) -> Option<PathBuf> {
    // 1. Cache gerenciado
    let cached = data_dir.join("redist").join(VCREDIST_CACHE_FILENAME);
    if is_valid_vcrun14_x64_installer(&cached) {
        return Some(cached);
    }

    // 2. Pasta do jogo
    if let Some(gdir) = game_dir {
        for sub in ["_Redist", "_CommonRedist", "Engine/Extras/Redist", "Redist", ""] {
            let candidate_root = if sub.is_empty() {
                gdir.to_path_buf()
            } else {
                gdir.join(sub)
            };
            let matches = scan_dir_for_vcredist(&candidate_root, 4);
            if let Some(first) = matches.into_iter().next() {
                return Some(first);
            }
        }
    }

    // 3. Steamworks Shared em todas as bibliotecas Steam
    let libraries = discover_steam_libraries(steam_roots);
    for year in ["2022", "2019", "2017", "2015"] {
        for lib in &libraries {
            let year_dir = lib
                .join("steamapps/common/Steamworks Shared/_CommonRedist/vcredist")
                .join(year);
            if let Some(first) = scan_dir_for_vcredist(&year_dir, 1).into_iter().next() {
                return Some(first);
            }
        }
    }
    for lib in &libraries {
        let base_dir = lib.join("steamapps/common/Steamworks Shared/_CommonRedist/vcredist");
        if let Some(newest) = scan_dir_for_vcredist(&base_dir, 2).into_iter().next() {
            return Some(newest);
        }
    }

    None
}

/// Garante um instalador válido de `VC_redist.x64.exe` (local ou baixado da Microsoft com cache).
pub async fn ensure_vcredist_x64_installer_async(
    data_dir: &Path,
    steam_roots: &[PathBuf],
    game_dir: Option<&Path>,
) -> AppResult<PathBuf> {
    if let Some(local) = find_local_vcredist_x64_installer(data_dir, steam_roots, game_dir) {
        return Ok(local);
    }

    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(90))
        .build()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao inicializar download: {err}")))?;

    let resp = client.get(VCREDIST_X64_URL).send().await.map_err(|err| {
        DomainError::Network(format!(
            "Não foi possível baixar o Visual C++ 2015-2022 Redistributable: {err}"
        ))
    })?;

    if !resp.status().is_success() {
        return Err(DomainError::Network(format!(
            "Download do Visual C++ Redistributable retornou status {}.",
            resp.status()
        )));
    }

    let bytes = resp.bytes().await.map_err(|err| {
        DomainError::Network(format!(
            "Falha ao ler instalador do Visual C++ Redistributable: {err}"
        ))
    })?;

    if (bytes.len() as u64) < MIN_PE_BYTES
        || bytes.len() > MAX_DOWNLOAD_BYTES
        || !bytes.starts_with(b"MZ")
        || !matches!(
            parse_pe_file_version_from_bytes(&bytes),
            Some((VCRUN14_MAJOR_VERSION, _, _, _))
        )
    {
        return Err(DomainError::Validation(
            "O arquivo baixado do Visual C++ Redistributable falhou na validação PE v14.x (2015-2022)."
                .to_string(),
        ));
    }

    let cache_dir = data_dir.join("redist");
    fs::create_dir_all(&cache_dir).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao criar cache de runtimes ({}): {err}",
            cache_dir.display()
        ))
    })?;
    let dest = cache_dir.join(VCREDIST_CACHE_FILENAME);
    write_file_atomic(&dest, &bytes, Some(0o644))?;
    Ok(dest)
}

fn wait_with_timeout(
    child: &mut std::process::Child,
    timeout: Duration,
    label: &str,
) -> AppResult<std::process::ExitStatus> {
    let deadline = Instant::now() + timeout;
    loop {
        match child.try_wait() {
            Ok(Some(s)) => return Ok(s),
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(DomainError::Unexpected(format!(
                        "Tempo limite excedido ao {label}."
                    )));
                }
                std::thread::sleep(Duration::from_millis(250));
            }
            Err(err) => {
                return Err(DomainError::Unexpected(format!(
                    "Falha ao aguardar {label}: {err}"
                )));
            }
        }
    }
}

fn wait_for_wineserver(proton_dir: &Path, pfx_dir: &Path) {
    let wineserver = proton_dir.join("files/bin/wineserver");
    if !wineserver.is_file() {
        return;
    }
    let mut cmd = Command::new(&wineserver);
    sanitize_std_command(&mut cmd);
    cmd.arg("-w")
        .env("WINEPREFIX", pfx_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if let Ok(mut child) = cmd.spawn() {
        let _ = wait_with_timeout(&mut child, WINESERVER_WAIT_TIMEOUT, "encerrar wineserver");
    }
}

fn prefix_needs_proton_update(prefix_root: &Path, proton_dir: &Path) -> bool {
    let pfx_reg = prefix_root.join("pfx/system.reg");
    if !pfx_reg.is_file() {
        return true;
    }
    let target_ver = fs::read_to_string(proton_dir.join("version"))
        .ok()
        .map(|s| s.split_whitespace().next().unwrap_or("").to_string());
    let current_ver = fs::read_to_string(prefix_root.join("version"))
        .ok()
        .map(|s| s.split_whitespace().next().unwrap_or("").to_string());
    match (target_ver, current_ver) {
        (Some(t), Some(c)) if !t.is_empty() => t != c,
        _ => false,
    }
}

/// Instala o `VC_redist.x64.exe` nativo da Microsoft de forma silenciosa no prefixo com o Proton alvo:
/// 1. Atualiza o prefixo para a versão do Proton alvo antes de instalar as DLLs nativas.
/// 2. Remove apenas os stubs `Wine builtin DLL` e as chaves falsas `VC\Runtimes\x64` do `system.reg`.
/// 3. Executa o instalador com `waitforexitandrun` + `WINEDLLOVERRIDES=...=n,b` e aguarda `wineserver -w`.
/// 4. Confirma `is_vcrun2022_installed` real em disco.
pub fn install_vcredist_with_proton(
    prefix_root: &Path,
    proton_dir: &Path,
    steam_client_root: &Path,
    app_id: Option<&str>,
    installer_path: &Path,
) -> AppResult<bool> {
    let proton_script = proton_dir.join("proton");
    if !proton_script.is_file() {
        return Err(DomainError::NotFound(format!(
            "Script do Proton não encontrado em {}.",
            proton_script.display()
        )));
    }
    if !installer_path.is_file() {
        return Err(DomainError::NotFound(format!(
            "Instalador VC++ não encontrado em {}.",
            installer_path.display()
        )));
    }
    if !is_valid_vcrun14_x64_installer(installer_path) {
        let detected = read_pe_file_version(installer_path)
            .map(|(maj, min, build, rev)| format!("{maj}.{min}.{build}.{rev}"))
            .unwrap_or_else(|| "desconhecida".to_string());
        return Err(DomainError::Validation(format!(
            "O instalador {} não é Visual C++ 2015-2022 (versão PE detectada: {detected}).",
            installer_path.display()
        )));
    }
    fs::create_dir_all(prefix_root).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao preparar pasta do prefixo ({}): {err}",
            prefix_root.display()
        ))
    })?;

    let pfx_dir = prefix_root.join("pfx");

    // Passo 1: garantir que o update_prefix() do Proton alvo já rodou antes de instalar nativas.
    if prefix_needs_proton_update(prefix_root, proton_dir) {
        let mut init_cmd = Command::new("python3");
        sanitize_std_command(&mut init_cmd);
        init_cmd
            .arg(&proton_script)
            .arg("waitforexitandrun")
            .arg("cmd")
            .arg("/c")
            .arg("exit")
            .arg("0")
            .env("STEAM_COMPAT_DATA_PATH", prefix_root)
            .env("STEAM_COMPAT_CLIENT_INSTALL_PATH", steam_client_root)
            .env("STEAM_COMPAT_APP_ID", app_id.unwrap_or("0"))
            .env("WINEDEBUG", "-all")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Ok(mut init_child) = init_cmd.spawn() {
            let _ = wait_with_timeout(
                &mut init_child,
                INSTALL_TIMEOUT,
                "atualizar prefixo para o Proton alvo",
            );
            wait_for_wineserver(proton_dir, &pfx_dir);
        }
    }

    if is_vcrun2022_installed(prefix_root) {
        return Ok(true);
    }

    // Passo 2: guardar e remover stubs do Proton para que o WiX Burn instale as DLLs nativas da Microsoft.
    let active_pfx = resolve_pfx_dir(prefix_root);
    let stash = stash_wine_builtin_vcrun_dlls(&active_pfx);
    let _ = strip_fake_vcrun_x64_reg_entries(&active_pfx.join("system.reg"));

    // Passo 3: executar VC_redist.x64.exe silenciosamente e aguardar wineserver -w.
    let stderr_log = std::env::temp_dir().join(format!(
        "memcard-vcredist-{}.stderr",
        std::process::id()
    ));
    let stderr_file = File::create(&stderr_log).ok();

    let mut cmd = Command::new("python3");
    sanitize_std_command(&mut cmd);
    cmd.arg(&proton_script)
        .arg("waitforexitandrun")
        .arg(installer_path)
        .arg("/install")
        .arg("/quiet")
        .arg("/norestart")
        .env("STEAM_COMPAT_DATA_PATH", prefix_root)
        .env("STEAM_COMPAT_CLIENT_INSTALL_PATH", steam_client_root)
        .env("STEAM_COMPAT_APP_ID", app_id.unwrap_or("0"))
        .env("WINEDEBUG", "-all")
        .env(
            "WINEDLLOVERRIDES",
            "vcruntime140,vcruntime140_1,msvcp140,msvcp140_1,msvcp140_2,msvcp140_atomic_wait,msvcp140_codecvt_ids,concrt140,vcomp140=n,b",
        )
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(match stderr_file {
            Some(f) => Stdio::from(f),
            None => Stdio::null(),
        });

    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(err) => {
            let _ = fs::remove_file(&stderr_log);
            stash.restore_missing();
            stash.cleanup();
            return Err(DomainError::Unexpected(format!(
                "Falha ao iniciar instalação automática do Visual C++ via Proton: {err}"
            )));
        }
    };

    let status = match wait_with_timeout(
        &mut child,
        INSTALL_TIMEOUT,
        "instalar Visual C++ 2015-2022 no prefixo",
    ) {
        Ok(s) => s,
        Err(err) => {
            wait_for_wineserver(proton_dir, &active_pfx);
            let _ = fs::remove_file(&stderr_log);
            stash.restore_missing();
            stash.cleanup();
            return Err(err);
        }
    };
    wait_for_wineserver(proton_dir, &active_pfx);

    let stderr_tail = fs::read_to_string(&stderr_log).unwrap_or_default();
    let _ = fs::remove_file(&stderr_log);

    // Passo 4: verificação real das DLLs nativas Microsoft + registro.
    if is_vcrun2022_installed(prefix_root) {
        stash.cleanup();
        return Ok(true);
    }

    stash.restore_missing();
    stash.cleanup();

    let code = status.code().unwrap_or(-1);
    let meaningful = filter_meaningful_proton_stderr_lines(&stderr_tail);
    let snippet: String = meaningful
        .into_iter()
        .rev()
        .take(4)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect::<Vec<_>>()
        .join(" | ");
    let installer_name = installer_path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("VC_redist.x64.exe");
    let extra = if snippet.is_empty() {
        String::new()
    } else {
        format!(" Detalhe: {snippet}")
    };
    Err(DomainError::Unexpected(format!(
        "Visual C++ 2015-2022 nativo não foi confirmado após executar {installer_name} (código {code}).{extra}"
    )))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write_fake_pe(path: &Path, total_bytes: usize) {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).unwrap();
        }
        let mut buf = vec![0u8; total_bytes];
        buf[0] = b'M';
        buf[1] = b'Z';
        fs::write(path, buf).unwrap();
    }

    fn write_fake_wine_builtin(path: &Path) {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).unwrap();
        }
        let mut buf = b"MZ\x90\x00Wine builtin DLL\x00".to_vec();
        buf.resize(128, 0);
        fs::write(path, buf).unwrap();
    }

    #[test]
    fn detects_only_native_vcrun2022_and_rejects_wine_builtin_stubs() {
        let tmp = tempfile::tempdir().unwrap();
        let prefix = tmp.path().join("my-prefix");
        let sys32 = prefix.join("pfx/drive_c/windows/system32");
        fs::create_dir_all(&sys32).unwrap();

        fs::write(
            prefix.join("pfx/system.reg"),
            "WINE REGISTRY Version 2\n\n[Software\\\\Microsoft\\\\VisualStudio\\\\14.0\\\\VC\\\\Runtimes\\\\x64] 1700000000\n\"Installed\"=dword:00000001\n\"Version\"=\"14.51.36247.00\"\n",
        )
        .unwrap();

        // Stubs do Wine/Proton NÃO podem ser aceitos como VC++ nativo instalado.
        write_fake_wine_builtin(&sys32.join("vcruntime140.dll"));
        write_fake_wine_builtin(&sys32.join("vcruntime140_1.dll"));
        write_fake_wine_builtin(&sys32.join("msvcp140.dll"));
        assert!(is_wine_builtin_dll(&sys32.join("vcruntime140.dll")));
        assert!(!is_vcrun2022_installed(&prefix));

        // Substituir por DLLs PE nativas da Microsoft -> agora verdadeiro.
        write_fake_pe(&sys32.join("vcruntime140.dll"), 256);
        write_fake_pe(&sys32.join("vcruntime140_1.dll"), 256);
        write_fake_pe(&sys32.join("msvcp140.dll"), 256);
        assert!(is_native_windows_dll(&sys32.join("vcruntime140.dll")));
        assert!(is_vcrun2022_installed(&prefix));
    }

    #[test]
    fn strips_fake_x64_reg_entries_and_removes_only_wine_builtin_dlls() {
        let tmp = tempfile::tempdir().unwrap();
        let pfx = tmp.path().join("pfx");
        let reg = pfx.join("system.reg");
        fs::create_dir_all(pfx.join("drive_c/windows/system32")).unwrap();
        fs::write(
            &reg,
            "WINE REGISTRY Version 2\n\n\
[Software\\\\Microsoft\\\\VisualStudio\\\\14.0\\\\VC\\\\Runtimes\\\\x64] 1\n\
\"Installed\"=dword:00000001\n\
\"Version\"=\"14.51.36247.00\"\n\n\
[Software\\\\Wow6432Node\\\\Microsoft\\\\VisualStudio\\\\14.0\\\\VC\\\\Runtimes\\\\x64] 2\n\
\"Installed\"=dword:00000001\n\n\
[Software\\\\Wow6432Node\\\\Microsoft\\\\VisualStudio\\\\14.0\\\\VC\\\\Runtimes\\\\x86] 3\n\
\"Installed\"=dword:00000001\n\n\
[Software\\\\Other] 4\n\
\"Keep\"=\"yes\"\n",
        )
        .unwrap();

        assert!(strip_fake_vcrun_x64_reg_entries(&reg).unwrap());
        let after = fs::read_to_string(&reg).unwrap();
        assert!(!after.contains("VC\\\\Runtimes\\\\x64"));
        assert!(after.contains("VC\\\\Runtimes\\\\x86"));
        assert!(after.contains("\"Keep\"=\"yes\""));

        let sys32 = pfx.join("drive_c/windows/system32");
        write_fake_wine_builtin(&sys32.join("vcruntime140.dll"));
        write_fake_pe(&sys32.join("msvcp140.dll"), 256);
        let removed = remove_wine_builtin_vcrun_dlls(&pfx);
        assert_eq!(removed, 1);
        assert!(!sys32.join("vcruntime140.dll").exists());
        assert!(sys32.join("msvcp140.dll").exists());
    }

    fn write_fake_vcredist_pe(
        path: &Path,
        total_bytes: usize,
        major: u16,
        minor: u16,
        build: u16,
        rev: u16,
    ) {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).unwrap();
        }
        let mut buf = vec![0u8; total_bytes.max(512)];
        buf[0] = b'M';
        buf[1] = b'Z';
        let off = 256usize;
        let marker_end = off + VS_VERSION_INFO_UTF16LE.len();
        buf[off..marker_end].copy_from_slice(VS_VERSION_INFO_UTF16LE);
        // 2-byte alignment pad like real VC_redist.x64.exe / vcredist_x64.exe
        let sig_off = marker_end + 2;
        buf[sig_off..sig_off + 4].copy_from_slice(&VS_FFI_SIGNATURE);
        buf[sig_off + 4..sig_off + 8].copy_from_slice(&VS_FFI_STRUC_VERSION.to_le_bytes());
        let ver_ms = ((major as u32) << 16) | (minor as u32);
        let ver_ls = ((build as u32) << 16) | (rev as u32);
        buf[sig_off + 8..sig_off + 12].copy_from_slice(&ver_ms.to_le_bytes());
        buf[sig_off + 12..sig_off + 16].copy_from_slice(&ver_ls.to_le_bytes());
        buf[sig_off + 16..sig_off + 20].copy_from_slice(&ver_ms.to_le_bytes());
        buf[sig_off + 20..sig_off + 24].copy_from_slice(&ver_ls.to_le_bytes());
        fs::write(path, buf).unwrap();
    }

    #[test]
    fn finds_local_vcredist_by_priority_including_underscore_redist() {
        let tmp = tempfile::tempdir().unwrap();
        let data_dir = tmp.path().join("data");
        let steam_root = tmp.path().join("Steam");
        let game_dir = tmp.path().join("game");

        // Arquivo inválido no cache deve ser ignorado
        let bad_cache = data_dir.join("redist/VC_redist.x64.exe");
        fs::create_dir_all(bad_cache.parent().unwrap()).unwrap();
        fs::write(&bad_cache, b"not-a-pe").unwrap();

        // Steamworks Shared 2022 válido
        let sw_2022 = steam_root
            .join("steamapps/common/Steamworks Shared/_CommonRedist/vcredist/2022/VC_redist.x64.exe");
        write_fake_vcredist_pe(&sw_2022, MIN_PE_BYTES as usize + 16, 14, 44, 35211, 0);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root.clone()], Some(&game_dir)),
            Some(sw_2022.clone())
        );

        // Pasta do jogo (_Redist) tem prioridade sobre Steamworks Shared
        let game_vc = game_dir.join("_Redist/vc_redist.x64.exe");
        write_fake_vcredist_pe(&game_vc, MIN_PE_BYTES as usize + 16, 14, 44, 35211, 0);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root.clone()], Some(&game_dir)),
            Some(game_vc.clone())
        );

        // Cache válido tem prioridade máxima
        write_fake_vcredist_pe(&bad_cache, MIN_PE_BYTES as usize + 16, 14, 44, 35211, 0);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root], Some(&game_dir)),
            Some(bad_cache)
        );
    }

    #[test]
    fn parses_pe_file_version_correctly() {
        let tmp = tempfile::tempdir().unwrap();
        let v10 = tmp.path().join("v10.exe");
        write_fake_vcredist_pe(&v10, 1024, 10, 0, 40219, 325);
        assert_eq!(read_pe_file_version(&v10), Some((10, 0, 40219, 325)));

        let v14 = tmp.path().join("v14.exe");
        write_fake_vcredist_pe(&v14, 1024, 14, 44, 35211, 0);
        assert_eq!(read_pe_file_version(&v14), Some((14, 44, 35211, 0)));

        // Non-MZ rejected
        let mut non_mz = fs::read(&v14).unwrap();
        non_mz[0] = b'X';
        assert_eq!(parse_pe_file_version_from_bytes(&non_mz), None);

        // Invalid dwStrucVersion rejected
        let mut bad_struc = fs::read(&v14).unwrap();
        let sig_off = 256 + VS_VERSION_INFO_UTF16LE.len() + 2;
        bad_struc[sig_off + 4..sig_off + 8].copy_from_slice(&0x0002_0000u32.to_le_bytes());
        assert_eq!(parse_pe_file_version_from_bytes(&bad_struc), None);
    }

    #[test]
    fn rejects_legacy_vcredist_2010_and_selects_highest_v14() {
        let tmp = tempfile::tempdir().unwrap();
        let data_dir = tmp.path().join("data");
        let steam_root = tmp.path().join("Steam");
        let game_dir = tmp.path().join("game");

        // Somente VC++ 2010 em Steamworks Shared -> None
        let sw_2010 = steam_root
            .join("steamapps/common/Steamworks Shared/_CommonRedist/vcredist/2010/vcredist_x64.exe");
        write_fake_vcredist_pe(&sw_2010, MIN_PE_BYTES as usize + 16, 10, 0, 40219, 325);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root.clone()], Some(&game_dir)),
            None
        );

        // Pasta do jogo com 2013 (v12.0) e _Redist (v10.0) -> ainda None
        let game_2013 = game_dir.join("_CommonRedist/vcredist/2013/vcredist_x64.exe");
        write_fake_vcredist_pe(&game_2013, MIN_PE_BYTES as usize + 16, 12, 0, 30501, 0);
        let game_2010 = game_dir.join("_Redist/vcredist_x64.exe");
        write_fake_vcredist_pe(&game_2010, MIN_PE_BYTES as usize + 16, 10, 0, 40219, 325);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root.clone()], Some(&game_dir)),
            None
        );

        // Cache com MZ sem VS_VERSION_INFO -> ainda None
        let cache = data_dir.join("redist/VC_redist.x64.exe");
        write_fake_pe(&cache, MIN_PE_BYTES as usize + 16);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root.clone()], Some(&game_dir)),
            None
        );

        // Pasta do jogo com v14.0 e v14.44 -> escolhe v14.44
        let game_v14_old = game_dir.join("_Redist/vcredist_x64.exe");
        write_fake_vcredist_pe(&game_v14_old, MIN_PE_BYTES as usize + 16, 14, 0, 23026, 0);
        let game_v14_new = game_dir.join("_Redist/vc_redist.x64.exe");
        write_fake_vcredist_pe(&game_v14_new, MIN_PE_BYTES as usize + 16, 14, 44, 35211, 0);
        assert_eq!(
            find_local_vcredist_x64_installer(&data_dir, &[steam_root], Some(&game_dir)),
            Some(game_v14_new)
        );
    }

    #[test]
    fn stashes_and_restores_wine_builtin_dlls_without_overwriting_native() {
        let tmp = tempfile::tempdir().unwrap();
        let pfx = tmp.path().join("pfx");
        let sys32 = pfx.join("drive_c/windows/system32");
        fs::create_dir_all(&sys32).unwrap();

        let target = tmp.path().join("proton-msvcp140.dll");
        write_fake_wine_builtin(&target);
        let vcrun = sys32.join("vcruntime140.dll");
        let msvcp = sys32.join("msvcp140.dll");
        let vcomp = sys32.join("vcomp140.dll");
        write_fake_wine_builtin(&vcrun);
        #[cfg(unix)]
        std::os::unix::fs::symlink(&target, &msvcp).unwrap();
        write_fake_pe(&vcomp, 256);

        let stash = stash_wine_builtin_vcrun_dlls(&pfx);
        assert!(!vcrun.exists());
        assert!(fs::symlink_metadata(&msvcp).is_err());
        assert!(vcomp.exists());

        // Simula DLL nativa instalada parcialmente
        write_fake_pe(&vcrun, 512);
        stash.restore_missing();

        assert!(is_native_windows_dll(&vcrun));
        assert_eq!(fs::metadata(&vcrun).unwrap().len(), 512);
        #[cfg(unix)]
        {
            assert!(fs::symlink_metadata(&msvcp)
                .unwrap()
                .file_type()
                .is_symlink());
            assert_eq!(fs::read_link(&msvcp).unwrap(), target);
        }
        assert!(vcomp.exists());
        let stash_dir = stash.stash_dir.clone();
        stash.cleanup();
        assert!(!stash_dir.exists());
    }

    #[test]
    fn filters_benign_proton_stderr_lines() {
        let stderr = "\
ntsync: up and running.\n\
Proton: Error while copying to \"/home/user/pfx/drive_c/windows/system32/amdxcffx64.dll\": No such file or directory\n\
err:module:load_builtin_dll failed to load something\n\
   \n\
FATAL: installer aborted\n";
        let lines = filter_meaningful_proton_stderr_lines(stderr);
        assert_eq!(
            lines,
            vec![
                "err:module:load_builtin_dll failed to load something",
                "FATAL: installer aborted"
            ]
        );
    }
}
