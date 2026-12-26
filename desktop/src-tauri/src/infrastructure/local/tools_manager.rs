use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tokio_util::sync::CancellationToken;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::ToolDiagnosticDto;
use crate::infrastructure::filesystem::atomic::atomic_write_bytes;
use crate::infrastructure::local::pc_agent::{home_dir, is_executable, sanitize_std_command};

const TOOLS_MANIFEST_JSON: &str = include_str!("../../../resources/tools-manifest.json");

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolManifest {
    pub schema: u32,
    pub arch: String,
    pub tools: Vec<ToolManifestEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolManifestEntry {
    pub name: String,
    pub version: String,
    pub license: String,
    pub homepage: String,
    pub url: String,
    pub archive_type: String,
    pub archive_member: String,
    pub archive_sha256: String,
    pub binary_sha256: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ToolOrigin {
    Bundled,
    Managed,
    HostPath,
    Missing,
}

impl ToolOrigin {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Bundled => "bundled",
            Self::Managed => "managed",
            Self::HostPath => "host_path",
            Self::Missing => "missing",
        }
    }
}

#[derive(Debug, Clone)]
pub struct ResolvedTool {
    pub origin: ToolOrigin,
    pub path: Option<PathBuf>,
}

pub fn load_tools_manifest(resource_dir: Option<&Path>) -> ToolManifest {
    if let Some(dir) = resource_dir {
        for candidate in [
            dir.join("resources").join("tools-manifest.json"),
            dir.join("tools-manifest.json"),
        ] {
            if let Ok(raw) = fs::read_to_string(&candidate) {
                if let Ok(parsed) = serde_json::from_str::<ToolManifest>(&raw) {
                    return parsed;
                }
            }
        }
    }
    serde_json::from_str(TOOLS_MANIFEST_JSON).expect("embedded tools-manifest.json must be valid")
}

pub fn managed_tools_dir() -> PathBuf {
    let base = std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/share"));
    base.join("memcard-desktop/tools")
}

fn is_safe_executable(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o022 != 0 {
            return false;
        }
    }
    is_executable(path)
}

pub fn find_bundled_tool(bin_name: &str, resource_dir: Option<&Path>) -> Option<PathBuf> {
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Some(dir) = resource_dir {
        roots.push(dir.to_path_buf());
    }
    if let Some(env_dir) = std::env::var_os("MEMCARD_RESOURCE_DIR") {
        let p = PathBuf::from(env_dir);
        if !roots.contains(&p) {
            roots.push(p);
        }
    }
    for root in roots {
        // Check both Tauri v2 layouts: <res>/resources/tools/<bin> and <res>/tools/<bin>.
        for candidate in [
            root.join("resources").join("tools").join(bin_name),
            root.join("tools").join(bin_name),
        ] {
            if is_safe_executable(&candidate) {
                return Some(candidate);
            }
        }
    }
    None
}

pub fn find_managed_tool(bin_name: &str) -> Option<PathBuf> {
    let candidate = managed_tools_dir().join(bin_name);
    if is_safe_executable(&candidate) {
        Some(candidate)
    } else {
        None
    }
}

pub fn find_in_sanitized_host_path(bin_name: &str) -> Option<PathBuf> {
    let appdir = std::env::var("APPDIR").ok();
    let clean_appdir = appdir
        .as_deref()
        .map(|s| s.trim_end_matches('/'))
        .filter(|s| !s.is_empty());
    let venv_bin = std::env::var("VIRTUAL_ENV")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(|v| Path::new(&v).join("bin"));
    if let Some(path_val) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&path_val) {
            let s = dir.to_string_lossy();
            if s.contains("/.mount_") {
                continue;
            }
            if let Some(ad) = clean_appdir {
                let norm = s.trim_end_matches('/');
                if norm == ad || norm.starts_with(&format!("{ad}/")) {
                    continue;
                }
            }
            if let Some(vb) = venv_bin.as_deref() {
                if dir == vb {
                    continue;
                }
            }
            let candidate = dir.join(bin_name);
            if is_executable(&candidate) {
                return Some(candidate);
            }
        }
    }
    for fixed_dir in ["/usr/bin", "/usr/sbin"] {
        let candidate = Path::new(fixed_dir).join(bin_name);
        if is_executable(&candidate) {
            return Some(candidate);
        }
    }
    None
}

pub fn resolve_tool(bin_name: &str, resource_dir: Option<&Path>) -> ResolvedTool {
    if let Some(p) = find_bundled_tool(bin_name, resource_dir) {
        return ResolvedTool {
            origin: ToolOrigin::Bundled,
            path: Some(p),
        };
    }
    if let Some(p) = find_managed_tool(bin_name) {
        return ResolvedTool {
            origin: ToolOrigin::Managed,
            path: Some(p),
        };
    }
    if let Some(p) = find_in_sanitized_host_path(bin_name) {
        return ResolvedTool {
            origin: ToolOrigin::HostPath,
            path: Some(p),
        };
    }
    ResolvedTool {
        origin: ToolOrigin::Missing,
        path: None,
    }
}

/// Resolve a tool strictly at a persistent path (never returning ephemeral `/tmp/.mount_*` paths).
/// Used when spawning background agents whose config or subprocesses must outlive the AppImage mount.
pub fn resolve_persistent_tool(bin_name: &str, resource_dir: Option<&Path>) -> ResolvedTool {
    if let Some(p) = find_managed_tool(bin_name) {
        return ResolvedTool {
            origin: ToolOrigin::Managed,
            path: Some(p),
        };
    }
    if resource_dir.is_some() || std::env::var_os("MEMCARD_RESOURCE_DIR").is_some() {
        let _ = sync_bundled_tools_to_managed(resource_dir);
        if let Some(p) = find_managed_tool(bin_name) {
            return ResolvedTool {
                origin: ToolOrigin::Managed,
                path: Some(p),
            };
        }
    }
    if let Some(p) = find_in_sanitized_host_path(bin_name) {
        if !p.to_string_lossy().contains("/.mount_") {
            return ResolvedTool {
                origin: ToolOrigin::HostPath,
                path: Some(p),
            };
        }
    }
    ResolvedTool {
        origin: ToolOrigin::Missing,
        path: None,
    }
}

pub fn file_sha256_hex(path: &Path) -> AppResult<String> {
    let mut file = fs::File::open(path)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao abrir {}: {e}", path.display())))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 64 * 1024];
    loop {
        let n = file
            .read(&mut buf)
            .map_err(|e| DomainError::Unexpected(format!("Falha ao ler {}: {e}", path.display())))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hex::encode(hasher.finalize()))
}

fn is_trusted_bundled_binary(src: &Path, entry: &ToolManifestEntry) -> bool {
    if !is_safe_executable(src) {
        return false;
    }
    if let Ok(digest) = file_sha256_hex(src) {
        if digest.eq_ignore_ascii_case(&entry.binary_sha256) {
            return true;
        }
    }
    // Dynamic ELF binaries inside an AppImage (e.g. ludusavi) get RUNPATH=$ORIGIN
    // added by linuxdeploy during bundling, changing their SHA-256 vs upstream archive.
    read_tool_version(src)
        .map(|ver| ver.contains(&entry.version))
        .unwrap_or(false)
}

pub fn sync_bundled_tools_to_managed(resource_dir: Option<&Path>) -> Vec<String> {
    let manifest = load_tools_manifest(resource_dir);
    let target_dir = managed_tools_dir();
    let mut synced = Vec::new();
    for entry in &manifest.tools {
        let Some(src) = find_bundled_tool(&entry.name, resource_dir) else {
            continue;
        };
        if !is_trusted_bundled_binary(&src, entry) {
            continue;
        }
        let Ok(src_hash) = file_sha256_hex(&src) else {
            continue;
        };
        let dst = target_dir.join(&entry.name);
        if is_safe_executable(&dst) {
            if let Ok(existing_hash) = file_sha256_hex(&dst) {
                if existing_hash.eq_ignore_ascii_case(&src_hash) {
                    continue;
                }
            }
        }
        if let Ok(bytes) = fs::read(&src) {
            if atomic_write_bytes(&dst, &bytes, false).is_ok() {
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    let _ = fs::set_permissions(&dst, fs::Permissions::from_mode(0o755));
                }
                synced.push(entry.name.clone());
            }
        }
    }
    if !synced.is_empty() {
        invalidate_tools_diagnostics_cache();
    }
    synced
}

fn read_tool_version(path: &Path) -> Option<String> {
    let mut cmd = std::process::Command::new(path);
    cmd.arg("--version")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    sanitize_std_command(&mut cmd);
    let output = cmd.output().ok()?;
    if !output.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&output.stdout);
    text.lines()
        .map(str::trim)
        .find(|l| !l.is_empty())
        .map(|l| l.chars().take(80).collect())
}

const TOOLS_DIAGNOSTICS_TTL: Duration = Duration::from_secs(10);

struct ToolsDiagnosticsCacheEntry {
    resource_dir: Option<PathBuf>,
    captured_at: Instant,
    diagnostics: Vec<ToolDiagnosticDto>,
}

fn tools_diagnostics_cache() -> &'static Mutex<Option<ToolsDiagnosticsCacheEntry>> {
    static CACHE: OnceLock<Mutex<Option<ToolsDiagnosticsCacheEntry>>> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(None))
}

pub fn invalidate_tools_diagnostics_cache() {
    if let Ok(mut guard) = tools_diagnostics_cache().lock() {
        *guard = None;
    }
}

pub fn inspect_tools_diagnostics(resource_dir: Option<&Path>) -> Vec<ToolDiagnosticDto> {
    let key = resource_dir.map(Path::to_path_buf);
    if let Ok(guard) = tools_diagnostics_cache().lock() {
        if let Some(entry) = guard.as_ref() {
            if entry.resource_dir == key && entry.captured_at.elapsed() < TOOLS_DIAGNOSTICS_TTL {
                return entry.diagnostics.clone();
            }
        }
    }

    let manifest = load_tools_manifest(resource_dir);
    let mut out = Vec::new();
    for entry in manifest.tools {
        let resolved = resolve_tool(&entry.name, resource_dir);
        let version = resolved.path.as_deref().and_then(read_tool_version);
        out.push(ToolDiagnosticDto {
            name: entry.name,
            available: resolved.path.is_some(),
            origin: resolved.origin.as_str().to_string(),
            version,
            expected_version: Some(entry.version),
            license: Some(entry.license),
            path: resolved.path.map(|p| p.to_string_lossy().into_owned()),
            installable: true,
        });
    }
    let py = resolve_tool("python3", resource_dir);
    let py_ver = py.path.as_deref().and_then(read_tool_version);
    out.push(ToolDiagnosticDto {
        name: "python3".to_string(),
        available: py.path.is_some(),
        origin: py.origin.as_str().to_string(),
        version: py_ver,
        expected_version: None,
        license: Some("PSF".to_string()),
        path: py.path.map(|p| p.to_string_lossy().into_owned()),
        installable: false,
    });

    if let Ok(mut guard) = tools_diagnostics_cache().lock() {
        *guard = Some(ToolsDiagnosticsCacheEntry {
            resource_dir: key,
            captured_at: Instant::now(),
            diagnostics: out.clone(),
        });
    }
    out
}

fn validate_safe_member_path(member: &str) -> AppResult<()> {
    let trimmed = member.trim();
    if trimmed.is_empty()
        || trimmed.starts_with('/')
        || trimmed.contains('\\')
        || trimmed
            .split('/')
            .any(|seg| seg.is_empty() || seg == "." || seg == "..")
    {
        return Err(DomainError::IntegrityMismatch(
            "Caminho de extração inválido no manifesto de ferramentas.".to_string(),
        ));
    }
    Ok(())
}

pub(crate) fn extract_zip_member_safe(
    archive_path: &Path,
    member: &str,
    dest_path: &Path,
) -> AppResult<()> {
    validate_safe_member_path(member)?;
    let file = fs::File::open(archive_path)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao abrir ZIP: {e}")))?;
    let mut zip = zip::ZipArchive::new(file)
        .map_err(|e| DomainError::IntegrityMismatch(format!("Arquivo ZIP inválido: {e}")))?;
    let mut entry = zip
        .by_name(member)
        .map_err(|_| DomainError::IntegrityMismatch("Binário esperado ausente no ZIP.".into()))?;
    if entry.name().contains("..") || entry.name().starts_with('/') {
        return Err(DomainError::IntegrityMismatch(
            "Entrada ZIP insegura detectada.".to_string(),
        ));
    }
    let mut buf = Vec::new();
    entry
        .read_to_end(&mut buf)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao extrair ZIP: {e}")))?;
    atomic_write_bytes(dest_path, &buf, false)
}

fn extract_targz_member_safe(
    archive_path: &Path,
    member: &str,
    dest_dir: &Path,
) -> AppResult<PathBuf> {
    validate_safe_member_path(member)?;
    let tar_bin = find_in_sanitized_host_path("tar").ok_or_else(|| {
        DomainError::Unexpected("Comando 'tar' não encontrado para extrair o pacote.".to_string())
    })?;
    let mut cmd = std::process::Command::new(tar_bin);
    cmd.arg("-xzf")
        .arg(archive_path)
        .arg("--no-same-owner")
        .arg("-C")
        .arg(dest_dir)
        .arg("--")
        .arg(member)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    sanitize_std_command(&mut cmd);
    let output = cmd
        .output()
        .map_err(|e| DomainError::Unexpected(format!("Falha ao executar tar: {e}")))?;
    if !output.status.success() {
        return Err(DomainError::IntegrityMismatch(
            "Falha ao extrair arquivo .tar.gz da ferramenta.".to_string(),
        ));
    }
    let extracted = dest_dir.join(member);
    if !extracted.is_file() {
        return Err(DomainError::IntegrityMismatch(
            "Binário esperado não encontrado após extração.".to_string(),
        ));
    }
    Ok(extracted)
}

pub async fn install_or_repair_tool<F>(
    tool_name: &str,
    resource_dir: Option<&Path>,
    mut on_progress: F,
    cancel: CancellationToken,
) -> AppResult<ToolDiagnosticDto>
where
    F: FnMut(u8, &str),
{
    let manifest = load_tools_manifest(resource_dir);
    let entry = manifest
        .tools
        .into_iter()
        .find(|t| t.name == tool_name)
        .ok_or_else(|| {
            DomainError::Validation(format!(
                "Ferramenta '{tool_name}' não pode ser instalada automaticamente."
            ))
        })?;

    let target_dir = managed_tools_dir();
    let dest = target_dir.join(&entry.name);

    // 1. Prefer verified bundled copy if available (allows linuxdeploy RUNPATH-patched ELFs)
    if let Some(bundled) = find_bundled_tool(&entry.name, resource_dir) {
        on_progress(25, &format!("Verificando cópia embutida de {}…", entry.name));
        if is_trusted_bundled_binary(&bundled, &entry) {
            on_progress(75, &format!("Instalando {} verificado…", entry.name));
            let bytes = fs::read(&bundled)
                .map_err(|e| DomainError::Unexpected(format!("Falha ao ler bundle: {e}")))?;
            atomic_write_bytes(&dest, &bytes, false)?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = fs::set_permissions(&dest, fs::Permissions::from_mode(0o755));
            }
            on_progress(100, &format!("{} v{} pronto.", entry.name, entry.version));
            invalidate_tools_diagnostics_cache();
            return Ok(ToolDiagnosticDto {
                name: entry.name,
                available: true,
                origin: ToolOrigin::Managed.as_str().to_string(),
                version: read_tool_version(&dest),
                expected_version: Some(entry.version),
                license: Some(entry.license),
                path: Some(dest.to_string_lossy().into_owned()),
                installable: true,
            });
        }
    }

    // 2. Download from pinned official release URL with streaming SHA-256 verification
    if !entry.url.starts_with("https://") {
        return Err(DomainError::TlsRequired(
            "URL de ferramenta não usa HTTPS.".to_string(),
        ));
    }
    let tmp_path = std::env::temp_dir().join(format!("memcard-tool-{}", uuid::Uuid::new_v4()));
    fs::create_dir_all(&tmp_path)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao criar pasta temporária: {e}")))?;
    struct TempDirGuard(PathBuf);
    impl Drop for TempDirGuard {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let tmp = TempDirGuard(tmp_path);
    let archive_path = tmp.0.join(format!("{}.{}", entry.name, entry.archive_type));

    on_progress(5, &format!("Baixando {} v{}…", entry.name, entry.version));
    let client = reqwest::Client::builder()
        .connect_timeout(Duration::from_secs(15))
        .timeout(Duration::from_secs(180))
        .build()
        .map_err(|e| DomainError::Unexpected(format!("Falha HTTP: {e}")))?;

    let mut resp = client
        .get(&entry.url)
        .send()
        .await
        .map_err(|e| DomainError::Network(format!("Falha ao baixar {}: {e}", entry.name)))?;
    if !resp.status().is_success() {
        return Err(DomainError::Network(format!(
            "Download de {} falhou (HTTP {}).",
            entry.name,
            resp.status().as_u16()
        )));
    }
    let total = resp.content_length().unwrap_or(0);
    let mut downloaded: u64 = 0;
    let mut hasher = Sha256::new();
    let mut out_file = fs::File::create(&archive_path)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao gravar arquivo temporário: {e}")))?;

    use std::io::Write;
    loop {
        if cancel.is_cancelled() {
            return Err(DomainError::Cancelled(format!(
                "Instalação de {} cancelada.",
                entry.name
            )));
        }
        let next = tokio::select! {
            _ = cancel.cancelled() => {
                return Err(DomainError::Cancelled(format!("Instalação de {} cancelada.", entry.name)));
            }
            c = resp.chunk() => c,
        }
        .map_err(|e| DomainError::Network(format!("Erro durante download: {e}")))?;

        let Some(chunk) = next else {
            break;
        };
        hasher.update(&chunk);
        out_file
            .write_all(&chunk)
            .map_err(|e| DomainError::Unexpected(format!("Erro ao salvar download: {e}")))?;
        downloaded += chunk.len() as u64;
        if total > 0 {
            let pct = 5 + ((downloaded.saturating_mul(65)) / total).min(65) as u8;
            on_progress(pct, &format!("Baixando {} v{}…", entry.name, entry.version));
        }
    }
    drop(out_file);

    on_progress(75, "Verificando integridade SHA-256…");
    let got_archive_sha = hex::encode(hasher.finalize());
    if !got_archive_sha.eq_ignore_ascii_case(&entry.archive_sha256) {
        return Err(DomainError::IntegrityMismatch(format!(
            "SHA-256 do arquivo de {} não confere. Instalação abortada.",
            entry.name
        )));
    }

    if cancel.is_cancelled() {
        return Err(DomainError::Cancelled("Instalação cancelada.".to_string()));
    }

    on_progress(85, "Extraindo binário verificado…");
    let extracted = match entry.archive_type.as_str() {
        "zip" => {
            let out_bin = tmp.0.join(&entry.name);
            extract_zip_member_safe(&archive_path, &entry.archive_member, &out_bin)?;
            out_bin
        }
        "tar.gz" => extract_targz_member_safe(&archive_path, &entry.archive_member, &tmp.0)?,
        other => {
            return Err(DomainError::Validation(format!(
                "Formato não suportado: {other}"
            )));
        }
    };

    let got_bin_sha = file_sha256_hex(&extracted)?;
    if !got_bin_sha.eq_ignore_ascii_case(&entry.binary_sha256) {
        return Err(DomainError::IntegrityMismatch(format!(
            "SHA-256 do binário {} não confere. Arquivo descartado.",
            entry.name
        )));
    }

    let bytes = fs::read(&extracted)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao ler binário extraído: {e}")))?;
    atomic_write_bytes(&dest, &bytes, false)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&dest, fs::Permissions::from_mode(0o755));
    }
    on_progress(100, &format!("{} v{} instalado com sucesso.", entry.name, entry.version));
    invalidate_tools_diagnostics_cache();

    Ok(ToolDiagnosticDto {
        name: entry.name,
        available: true,
        origin: ToolOrigin::Managed.as_str().to_string(),
        version: read_tool_version(&dest),
        expected_version: Some(entry.version),
        license: Some(entry.license),
        path: Some(dest.to_string_lossy().into_owned()),
        installable: true,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::write::SimpleFileOptions;

    #[test]
    fn manifest_loads_pinned_tools() {
        let m = load_tools_manifest(None);
        assert_eq!(m.schema, 1);
        assert!(m.tools.iter().any(|t| t.name == "rclone" && t.binary_sha256.len() == 64));
        assert!(m.tools.iter().any(|t| t.name == "ludusavi" && t.binary_sha256.len() == 64));
    }

    #[test]
    fn bundled_tool_resolves_both_tauri_layouts() {
        let tmp = tempfile::tempdir().expect("tmp");
        let tauri_layout = tmp.path().join("resources").join("tools").join("rclone");
        fs::create_dir_all(tauri_layout.parent().unwrap()).expect("mkdir");
        fs::write(&tauri_layout, b"#!/bin/sh\necho ok\n").expect("write");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&tauri_layout, fs::Permissions::from_mode(0o755)).expect("chmod");
        }
        let found = find_bundled_tool("rclone", Some(tmp.path()));
        assert_eq!(found, Some(tauri_layout));

        let direct = tmp.path().join("tools").join("ludusavi");
        fs::create_dir_all(direct.parent().unwrap()).expect("mkdir");
        fs::write(&direct, b"#!/bin/sh\necho ok\n").expect("write");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&direct, fs::Permissions::from_mode(0o755)).expect("chmod");
        }
        assert_eq!(find_bundled_tool("ludusavi", Some(tmp.path())), Some(direct));
    }

    #[test]
    fn zip_extraction_blocks_traversal_and_extracts_valid_member() {
        let tmp = tempfile::tempdir().expect("tmp");
        let zip_path = tmp.path().join("test.zip");
        let file = fs::File::create(&zip_path).expect("create");
        let mut writer = zip::ZipWriter::new(file);
        writer
            .start_file("pkg/bin", SimpleFileOptions::default())
            .expect("start");
        writer.write_all(b"hello-bin").expect("write");
        writer.finish().expect("finish");

        let dest = tmp.path().join("out-bin");
        assert!(extract_zip_member_safe(&zip_path, "../evil", &dest).is_err());
        assert!(!dest.exists());

        extract_zip_member_safe(&zip_path, "pkg/bin", &dest).expect("extract");
        assert_eq!(fs::read(&dest).expect("read"), b"hello-bin");
    }

    #[test]
    fn diagnostics_cache_reuses_and_invalidates_entry() {
        invalidate_tools_diagnostics_cache();
        let first = inspect_tools_diagnostics(None);
        assert!(!first.is_empty());
        {
            let guard = tools_diagnostics_cache().lock().expect("lock");
            assert!(guard.is_some());
        }
        let cached = inspect_tools_diagnostics(None);
        assert_eq!(cached, first);
        invalidate_tools_diagnostics_cache();
        {
            let guard = tools_diagnostics_cache().lock().expect("lock");
            assert!(guard.is_none());
        }
    }
}
