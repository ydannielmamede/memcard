use std::fs;
use std::io::{Read, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::process::Stdio;
use std::sync::{Arc, Mutex, OnceLock};

use tauri::{AppHandle, Emitter, Runtime};
use url::Url;

use crate::domain::models::DeepLinkPairPayloadDto;
use crate::infrastructure::filesystem::atomic::atomic_write_bytes;
use crate::infrastructure::local::pc_agent::{home_dir, sanitize_std_command};
use crate::infrastructure::local::tray::show_main_window;

pub const DEEP_LINK_PAIR_EVENT: &str = "memcard://deep-link-pair";

static PENDING_DEEP_LINK: OnceLock<Mutex<Option<DeepLinkPairPayloadDto>>> = OnceLock::new();

fn pending_slot() -> &'static Mutex<Option<DeepLinkPairPayloadDto>> {
    PENDING_DEEP_LINK.get_or_init(|| Mutex::new(None))
}

pub fn set_pending_deep_link(payload: DeepLinkPairPayloadDto) {
    if let Ok(mut guard) = pending_slot().lock() {
        *guard = Some(payload);
    }
}

pub fn consume_pending_deep_link() -> Option<DeepLinkPairPayloadDto> {
    pending_slot().lock().ok().and_then(|mut g| g.take())
}

/// Strictly parses `memcard://pair?server=<origin>&code=<8chars>`.
/// Rejects any URI carrying token/secret parameters.
pub fn parse_memcard_pair_uri(raw: &str) -> Option<DeepLinkPairPayloadDto> {
    let parsed = Url::parse(raw.trim()).ok()?;
    if parsed.scheme() != "memcard" {
        return None;
    }
    let host = parsed.host_str().unwrap_or("");
    let path = parsed.path().trim_matches('/');
    if host != "pair" && path != "pair" {
        return None;
    }
    let mut server: Option<String> = None;
    let mut code: Option<String> = None;
    for (k, v) in parsed.query_pairs() {
        let key = k.to_ascii_lowercase();
        if key.contains("token") || key.contains("secret") || key.contains("pass") {
            return None;
        }
        match key.as_str() {
            "server" => server = Some(v.trim().trim_end_matches('/').to_string()),
            "code" => code = Some(v.trim().to_ascii_uppercase().replace('-', "")),
            _ => {}
        }
    }
    let srv = server?;
    let srv_url = Url::parse(&srv).ok()?;
    if !matches!(srv_url.scheme(), "http" | "https")
        || srv_url.host_str().is_none()
        || !srv_url.username().is_empty()
        || srv_url.password().is_some()
    {
        return None;
    }
    let c = code?;
    if c.len() != 8 || !c.bytes().all(|b| b.is_ascii_alphanumeric()) {
        return None;
    }
    Some(DeepLinkPairPayloadDto { server: srv, code: c })
}

pub fn extract_pair_uri_from_args() -> Option<String> {
    std::env::args()
        .skip(1)
        .find(|a| a.trim_start().starts_with("memcard://"))
}

fn instance_socket_path() -> PathBuf {
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR").filter(|v| !v.is_empty()) {
        return PathBuf::from(dir).join("memcard-desktop.sock");
    }
    let uid = unsafe { libc::getuid() };
    PathBuf::from(format!("/tmp/memcard-desktop-{uid}.sock"))
}

/// Returns `true` if an existing instance accepted the forwarded command/URI (caller should exit).
pub fn try_forward_to_existing_instance(arg: &str) -> bool {
    let sock = instance_socket_path();
    let Ok(mut stream) = UnixStream::connect(&sock) else {
        return false;
    };
    let _ = stream.write_all(arg.as_bytes());
    let _ = stream.flush();
    true
}

/// Starts a background listener for single-instance focus & `memcard://` deep-link forwarding.
pub fn start_single_instance_listener<R: Runtime>(app: AppHandle<R>) {
    let sock = instance_socket_path();
    let _ = fs::remove_file(&sock);
    let Ok(listener) = UnixListener::bind(&sock) else {
        return;
    };
    let app_arc = Arc::new(app);
    std::thread::Builder::new()
        .name("memcard-ipc-sock".to_string())
        .spawn(move || {
            for conn in listener.incoming() {
                let Ok(mut stream) = conn else { continue };
                let mut buf = String::new();
                if stream.read_to_string(&mut buf).is_ok() {
                    let msg = buf.trim();
                    show_main_window(&app_arc);
                    if let Some(payload) = parse_memcard_pair_uri(msg) {
                        set_pending_deep_link(payload.clone());
                        let _ = app_arc.emit(DEEP_LINK_PAIR_EVENT, &payload);
                    }
                }
            }
        })
        .ok();
}

/// Registers `~/.local/share/applications/memcard-desktop.desktop` for `x-scheme-handler/memcard`
/// when running as an AppImage (`APPIMAGE` env var set).
pub fn ensure_linux_desktop_entry() {
    let Ok(appimage) = std::env::var("APPIMAGE") else {
        return;
    };
    let appimage = appimage.trim();
    if appimage.is_empty() || !PathBuf::from(appimage).is_file() {
        return;
    }
    let data_home = std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/share"));
    let desktop_path = data_home.join("applications/memcard-desktop.desktop");
    let expected = format!(
        "[Desktop Entry]\nType=Application\nName=MemCard Desktop\nComment=Sincronização automática de saves\nExec=\"{appimage}\" %u\nIcon=memcard-desktop\nTerminal=false\nCategories=Game;Utility;\nMimeType=x-scheme-handler/memcard;\nStartupWMClass=memcard-desktop\n"
    );
    if let Ok(existing) = fs::read_to_string(&desktop_path) {
        if existing == expected {
            return;
        }
    }
    if atomic_write_bytes(&desktop_path, expected.as_bytes(), false).is_ok() {
        let mut cmd = std::process::Command::new("xdg-mime");
        cmd.args(["default", "memcard-desktop.desktop", "x-scheme-handler/memcard"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        sanitize_std_command(&mut cmd);
        let _ = cmd.status();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_valid_memcard_pair_uri_and_rejects_secrets() {
        let ok = parse_memcard_pair_uri("memcard://pair?server=https%3A%2F%2Fmemcard.home.arpa&code=AB12CD34");
        assert_eq!(
            ok,
            Some(DeepLinkPairPayloadDto {
                server: "https://memcard.home.arpa".to_string(),
                code: "AB12CD34".to_string(),
            })
        );
        // Reject URIs carrying secrets/tokens
        assert!(parse_memcard_pair_uri("memcard://pair?server=https://x.test&code=AB12CD34&token=leak").is_none());
        assert!(parse_memcard_pair_uri("memcard://pair?server=https://x.test&code=AB12CD34&secret=leak").is_none());
        // Reject invalid codes or schemes
        assert!(parse_memcard_pair_uri("https://pair?server=https://x.test&code=AB12CD34").is_none());
        assert!(parse_memcard_pair_uri("memcard://pair?server=https://x.test&code=SHORT").is_none());
        assert!(parse_memcard_pair_uri("memcard://pair?server=ftp://x.test&code=AB12CD34").is_none());
    }
}
