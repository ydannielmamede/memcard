use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    LegacyGameDirDto, LibraryStatus, SrmLibrarySuggestionDto, StorageLibraryDto,
    StorageLibraryRecord,
};
use crate::infrastructure::filesystem::path_safety::{ensure_within_root, slugify};

use super::disks::{should_include_mount, MountEntry};
use super::{
    inspect_library_status, LIBRARY_DIR_NAME, SUBDIR_PC_GAMES, SUBDIR_PREFIXES, SUBDIR_RECOMPS,
};

const MAX_LEGACY_SAMPLES: usize = 8;

/// Cria `<root>/prefixes/<slug>/pfx` em biblioteca online POSIX com `prefixes/` habilitado.
pub fn provision_isolated_prefix(
    record: &StorageLibraryRecord,
    game_name: &str,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> AppResult<(String, PathBuf, PathBuf, bool)> {
    let clean_name = game_name.trim();
    if clean_name.is_empty() {
        return Err(DomainError::Validation(
            "Informe o nome do jogo para criar o prefixo isolado.".to_string(),
        ));
    }
    let status = inspect_library_status(record, mounts, sys_block_root);
    if status.status == LibraryStatus::Offline {
        return Err(DomainError::NotFound(format!(
            "Biblioteca '{}' está offline ou inacessível ({}).",
            record.label, record.root_path
        )));
    }
    if !record.subdirs.prefixes {
        return Err(DomainError::Validation(format!(
            "A subpasta prefixes/ não está habilitada na biblioteca '{}'.",
            record.label
        )));
    }
    if !status.supports_linux_prefixes {
        let fs_name = status.filesystem.as_deref().unwrap_or("não-POSIX");
        return Err(DomainError::Validation(format!(
            "A biblioteca '{}' usa filesystem '{fs_name}', incompatível com prefixos Proton/Wine isolados.",
            record.label
        )));
    }

    let root = Path::new(&record.root_path);
    let slug = slugify(clean_name);
    let prefixes_root = ensure_within_root(root, &root.join(SUBDIR_PREFIXES))?;
    fs::create_dir_all(&prefixes_root).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao preparar pasta prefixes/ ({}): {err}",
            prefixes_root.display()
        ))
    })?;
    let prefix_path = ensure_within_root(root, &prefixes_root.join(&slug))?;
    let pfx_path = ensure_within_root(root, &prefix_path.join("pfx"))?;
    let existed = pfx_path.is_dir();

    fs::create_dir_all(&pfx_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao criar prefixo isolado ({}): {err}",
            pfx_path.display()
        ))
    })?;

    Ok((slug, prefix_path, pfx_path, !existed))
}

/// Gera sugestões de parsers SRM (`windows` e `switch_recomp`) a partir das bibliotecas online.
pub fn build_srm_library_suggestions(
    libraries: &[StorageLibraryDto],
) -> Vec<SrmLibrarySuggestionDto> {
    let mut suggestions = Vec::new();
    for lib in libraries {
        if lib.status != LibraryStatus::Online {
            continue;
        }
        let root = Path::new(&lib.root_path);
        if lib.subdirs.pc_games {
            suggestions.push(SrmLibrarySuggestionDto {
                library_id: lib.id.clone(),
                library_label: lib.label.clone(),
                config_title: format!("MemCard — {} (Windows · Proton)", lib.label),
                rom_directory: root.join(SUBDIR_PC_GAMES).to_string_lossy().into_owned(),
                parser_kind: "windows".to_string(),
            });
        }
        if lib.subdirs.recomps {
            suggestions.push(SrmLibrarySuggestionDto {
                library_id: lib.id.clone(),
                library_label: lib.label.clone(),
                config_title: format!("MemCard — {} (Nativos / Recompilados)", lib.label),
                rom_directory: root.join(SUBDIR_RECOMPS).to_string_lossy().into_owned(),
                parser_kind: "switch_recomp".to_string(),
            });
        }
    }
    suggestions
}

fn is_inside_any_library(candidate: &Path, library_roots: &[PathBuf]) -> bool {
    let canon = fs::canonicalize(candidate).unwrap_or_else(|_| candidate.to_path_buf());
    library_roots.iter().any(|root| {
        let canon_root = fs::canonicalize(root).unwrap_or_else(|_| root.clone());
        canon == canon_root || canon.starts_with(&canon_root)
    })
}

fn inspect_legacy_candidate(
    candidate: &Path,
    suggested_subdir: &str,
    reason: &str,
    library_roots: &[PathBuf],
    seen: &mut BTreeSet<PathBuf>,
) -> Option<LegacyGameDirDto> {
    if !candidate.is_dir() {
        return None;
    }
    let canon = fs::canonicalize(candidate).unwrap_or_else(|_| candidate.to_path_buf());
    if is_inside_any_library(&canon, library_roots) || !seen.insert(canon.clone()) {
        return None;
    }
    let entries_iter = fs::read_dir(&canon).ok()?;
    let mut names = Vec::new();
    for entry in entries_iter.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') || name == LIBRARY_DIR_NAME || name == "SteamLibrary" {
            continue;
        }
        names.push(name);
    }
    if names.is_empty() {
        return None;
    }
    names.sort();
    let entry_count = names.len();
    let sample_entries = names.into_iter().take(MAX_LEGACY_SAMPLES).collect();
    Some(LegacyGameDirDto {
        path: candidate.to_string_lossy().into_owned(),
        suggested_subdir: suggested_subdir.to_string(),
        entry_count,
        sample_entries,
        reason: reason.to_string(),
    })
}

/// Detecta pastas legadas de jogos/recomps fora das bibliotecas cadastradas (somente leitura).
pub fn detect_legacy_game_dirs(
    home_dir: &Path,
    mounts: &[MountEntry],
    libraries: &[StorageLibraryRecord],
) -> Vec<LegacyGameDirDto> {
    let library_roots: Vec<PathBuf> = libraries
        .iter()
        .map(|l| PathBuf::from(&l.root_path))
        .collect();
    let mut seen = BTreeSet::new();
    let mut found = Vec::new();

    for (rel, subdir, reason) in [
        (
            "hydra-games",
            SUBDIR_PC_GAMES,
            "Pasta padrão legada de jogos Hydra fora de MemCardLibrary/",
        ),
        (
            "Games",
            SUBDIR_PC_GAMES,
            "Pasta ~/Games fora de MemCardLibrary/",
        ),
    ] {
        if let Some(dto) = inspect_legacy_candidate(
            &home_dir.join(rel),
            subdir,
            reason,
            &library_roots,
            &mut seen,
        ) {
            found.push(dto);
        }
    }

    for mount in mounts.iter().filter(|m| should_include_mount(m)) {
        if mount.mount_point == "/" || mount.mount_point == "/home" {
            continue;
        }
        collect_mount_legacy_dirs(Path::new(&mount.mount_point), &library_roots, &mut seen, &mut found);
    }

    found
}

fn collect_mount_legacy_dirs(
    mp: &Path,
    library_roots: &[PathBuf],
    seen: &mut BTreeSet<PathBuf>,
    found: &mut Vec<LegacyGameDirDto>,
) {
    for (rel, subdir, reason) in [
        ("Games", SUBDIR_PC_GAMES, "Pasta Games/ na raiz do disco"),
        ("pc-games", SUBDIR_PC_GAMES, "Pasta pc-games/ fora de MemCardLibrary/"),
        ("PC-Games", SUBDIR_PC_GAMES, "Pasta PC-Games/ fora de MemCardLibrary/"),
        ("recomps", SUBDIR_RECOMPS, "Pasta recomps/ fora de MemCardLibrary/"),
        ("Recomps", SUBDIR_RECOMPS, "Pasta Recomps/ fora de MemCardLibrary/"),
    ] {
        if let Some(dto) = inspect_legacy_candidate(
            &mp.join(rel),
            subdir,
            reason,
            library_roots,
            seen,
        ) {
            found.push(dto);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::models::{
        DiskKind, StorageLibraryCreateInputDto, StorageLibrarySubdirsDto,
    };
    use crate::infrastructure::local::storage_libraries::create_or_adopt_library_with;

    fn make_mount(path: &Path, fs_type: &str) -> Vec<MountEntry> {
        vec![MountEntry {
            device: "/dev/nvme0n1p1".into(),
            mount_point: path.to_string_lossy().into_owned(),
            filesystem: fs_type.into(),
            options: "rw".into(),
        }]
    }

    #[test]
    fn provision_isolated_prefix_creates_idempotently_and_guards_ntfs_and_offline() {
        let tmp = tempfile::tempdir().unwrap();
        let mounts = make_mount(tmp.path(), "ext4");
        let sys_block = tmp.path().join("sys_block");
        let (record, _) = create_or_adopt_library_with(
            &StorageLibraryCreateInputDto {
                parent_path: tmp.path().to_string_lossy().into_owned(),
                label: Some("SSD Jogos".into()),
                is_default: Some(true),
                subdirs: StorageLibrarySubdirsDto::default(),
                allow_incompatible_prefixes: None,
            },
            &mounts,
            &sys_block,
        )
        .unwrap();

        let (slug, prefix_path, pfx_path, created1) =
            provision_isolated_prefix(&record, "Hades II: Demo!", &mounts, &sys_block).unwrap();
        assert_eq!(slug, "hades-ii-demo");
        assert!(created1);
        assert!(prefix_path.is_dir());
        assert!(pfx_path.is_dir());

        // Idempotente na segunda chamada.
        let (_, _, _, created2) =
            provision_isolated_prefix(&record, "Hades II: Demo!", &mounts, &sys_block).unwrap();
        assert!(!created2);

        // Nome vazio falha.
        assert!(provision_isolated_prefix(&record, "   ", &mounts, &sys_block).is_err());

        // NTFS falha.
        let ntfs_mounts = make_mount(tmp.path(), "ntfs3");
        let err = provision_isolated_prefix(&record, "Elden Ring", &ntfs_mounts, &sys_block)
            .unwrap_err();
        assert!(err.to_string().contains("ntfs3"));

        // Offline falha.
        let mut offline = record.clone();
        offline.root_path = tmp.path().join("offline").to_string_lossy().into_owned();
        assert!(provision_isolated_prefix(&offline, "Elden Ring", &mounts, &sys_block).is_err());
    }

    #[test]
    fn build_srm_library_suggestions_returns_only_online_enabled_subdirs() {
        let libs = vec![
            StorageLibraryDto {
                id: "1".into(),
                label: "SSD".into(),
                root_path: "/mnt/ssd/MemCardLibrary".into(),
                mount_point: Some("/mnt/ssd".into()),
                filesystem: Some("ext4".into()),
                disk_kind: DiskKind::Ssd,
                status: LibraryStatus::Online,
                is_default: true,
                subdirs: StorageLibrarySubdirsDto {
                    pc_games: true,
                    recomps: true,
                    prefixes: true,
                    roms: false,
                    staging: false,
                },
                total_bytes: None,
                free_bytes: None,
                used_pct: None,
                supports_linux_prefixes: true,
                low_space_warning: false,
                issues: vec![],
                created_at: "".into(),
                updated_at: "".into(),
                last_scanned_at: None,
            },
            StorageLibraryDto {
                id: "2".into(),
                label: "Offline Disk".into(),
                root_path: "/mnt/off/MemCardLibrary".into(),
                mount_point: Some("/mnt/off".into()),
                filesystem: Some("ext4".into()),
                disk_kind: DiskKind::Hdd,
                status: LibraryStatus::Offline,
                is_default: false,
                subdirs: StorageLibrarySubdirsDto::default(),
                total_bytes: None,
                free_bytes: None,
                used_pct: None,
                supports_linux_prefixes: true,
                low_space_warning: false,
                issues: vec![],
                created_at: "".into(),
                updated_at: "".into(),
                last_scanned_at: None,
            },
        ];

        let suggestions = build_srm_library_suggestions(&libs);
        assert_eq!(suggestions.len(), 2);
        assert_eq!(suggestions[0].parser_kind, "windows");
        assert_eq!(suggestions[0].rom_directory, "/mnt/ssd/MemCardLibrary/pc-games");
        assert_eq!(suggestions[1].parser_kind, "switch_recomp");
        assert_eq!(suggestions[1].rom_directory, "/mnt/ssd/MemCardLibrary/recomps");
    }

    #[test]
    fn detect_legacy_game_dirs_is_read_only_and_excludes_managed_libraries() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let hd = tmp.path().join("hd500");

        let hydra = home.join("hydra-games/Hades II");
        let legacy_recomps = hd.join("recomps/TotK");
        let managed = hd.join("MemCardLibrary/pc-games/ManagedGame");
        fs::create_dir_all(&hydra).unwrap();
        fs::create_dir_all(&legacy_recomps).unwrap();
        fs::create_dir_all(&managed).unwrap();
        fs::create_dir_all(home.join("Games/SteamLibrary")).unwrap();

        let mounts = vec![MountEntry {
            device: "/dev/sdb1".into(),
            mount_point: hd.to_string_lossy().into_owned(),
            filesystem: "ext4".into(),
            options: "rw".into(),
        }];
        let libs = vec![StorageLibraryRecord {
            id: "lib-1".into(),
            label: "HD".into(),
            root_path: hd.join("MemCardLibrary").to_string_lossy().into_owned(),
            mount_point: Some(hd.to_string_lossy().into_owned()),
            filesystem: Some("ext4".into()),
            disk_kind: DiskKind::Hdd,
            is_default: true,
            subdirs: StorageLibrarySubdirsDto::default(),
            created_at: "".into(),
            updated_at: "".into(),
            last_scanned_at: None,
        }];

        // Verifica detecção em ~/hydra-games e exclusão de ~/Games que só contém SteamLibrary.
        let mut found = detect_legacy_game_dirs(&home, &mounts, &libs);
        // Em testes Linux, /tmp é filtrado por should_include_mount; testa o scanner de disco diretamente.
        let lib_roots = vec![PathBuf::from(&libs[0].root_path)];
        let mut seen = BTreeSet::new();
        collect_mount_legacy_dirs(&hd, &lib_roots, &mut seen, &mut found);
        assert_eq!(found.len(), 2);
        assert!(found
            .iter()
            .any(|d| d.path.ends_with("hydra-games") && d.suggested_subdir == "pc-games"));
        assert!(found
            .iter()
            .any(|d| d.path.ends_with("hd500/recomps") && d.suggested_subdir == "recomps"));
        // Pasta contendo apenas SteamLibrary não entra na lista, e arquivos não são alterados.
        assert!(!found.iter().any(|d| d.path.ends_with("home/Games")));
        assert!(hydra.is_dir());
        assert!(legacy_recomps.is_dir());
        assert!(managed.is_dir());
    }
}
