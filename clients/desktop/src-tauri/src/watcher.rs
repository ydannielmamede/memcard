use std::path::Path;
use std::sync::mpsc;
use std::time::{Duration, Instant};

use memcard_core::orchestrator::sync_all_games;
use memcard_core::storage::LocalFsAdapter;
use notify::{Config as NotifyConfig, RecommendedWatcher, RecursiveMode, Watcher};
use sysinfo::System;

use crate::config::{load_config, to_core_sync_config};

/// Verifica se algum processo de jogo/emulador está em execução para evitar leitura durante gravação.
pub fn is_any_process_running(targets: &[String]) -> bool {
    if targets.is_empty() {
        return false;
    }
    let mut sys = System::new();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let wanted: Vec<String> = targets.iter().map(|t| t.to_ascii_lowercase()).collect();

    for proc in sys.processes().values() {
        let pname = proc.name().to_string_lossy().to_ascii_lowercase();
        if wanted.iter().any(|w| !w.is_empty() && pname.contains(w)) {
            return true;
        }
    }
    false
}

/// Inicia watcher em segundo plano (`notify`) com debounce de 3s para sincronizar saves automaticamente.
pub fn spawn_background_watcher() {
    std::thread::spawn(|| {
        let (tx, rx) = mpsc::channel();
        let Ok(mut watcher) = RecommendedWatcher::new(tx, NotifyConfig::default()) else {
            return;
        };

        let cfg = load_config();
        for game in &cfg.games {
            let p = Path::new(&game.local_dir);
            if p.is_dir() {
                let _ = watcher.watch(p, RecursiveMode::Recursive);
            }
        }

        let mut pending_since: Option<Instant> = None;
        loop {
            match rx.recv_timeout(Duration::from_secs(1)) {
                Ok(Ok(_event)) => {
                    pending_since = Some(Instant::now());
                }
                Ok(Err(_)) => {}
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    if let Some(since) = pending_since {
                        if since.elapsed() >= Duration::from_secs(3) {
                            pending_since = None;
                            let current = load_config();
                            if current.paused || current.webdav_urls.is_empty() {
                                continue;
                            }
                            let all_procs: Vec<String> = current
                                .games
                                .iter()
                                .flat_map(|g| g.process_names.clone())
                                .collect();
                            if is_any_process_running(&all_procs) {
                                continue;
                            }
                            let core_cfg = to_core_sync_config(&current);
                            if let Ok(rt) = tokio::runtime::Runtime::new() {
                                let _ = rt.block_on(sync_all_games(&core_cfg, &LocalFsAdapter));
                            }
                        }
                    }
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
            }
        }
    });
}
