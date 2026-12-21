use std::fs;
use std::path::{Path, PathBuf};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    LibraryStatus, SrmLibrarySuggestionDto, StorageLibraryDto, StorageLibraryRecord,
};
use crate::infrastructure::filesystem::path_safety::{ensure_within_root, slugify};

use super::disks::MountEntry;
use super::{inspect_library_status, SUBDIR_PC_GAMES, SUBDIR_PREFIXES, SUBDIR_RECOMPS};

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
                config_title: format!("MemCard — {} (PC Games)", lib.label),
                rom_directory: root.join(SUBDIR_PC_GAMES).to_string_lossy().into_owned(),
                parser_kind: "windows".to_string(),
            });
        }
        if lib.subdirs.recomps {
            suggestions.push(SrmLibrarySuggestionDto {
                library_id: lib.id.clone(),
                library_label: lib.label.clone(),
                config_title: format!("MemCard — {} (Recomps)", lib.label),
                rom_directory: root.join(SUBDIR_RECOMPS).to_string_lossy().into_owned(),
                parser_kind: "switch_recomp".to_string(),
            });
        }
    }
    suggestions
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
}
