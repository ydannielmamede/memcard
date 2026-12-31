pub mod agent_sync;
pub mod disks;
pub mod workflows;

use std::collections::BTreeMap;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::Instant;

use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    DiskKind, LibraryStatus, StorageLibraryCreateInputDto, StorageLibraryDto,
    StorageLibraryRecord, StorageLibraryScanResultDto, StorageLibrarySubdirsDto,
    StorageLibraryUpdateInputDto,
};
use crate::infrastructure::filesystem::atomic::atomic_write_bytes;
use crate::infrastructure::filesystem::path_safety::ensure_within_root;
use crate::infrastructure::local::pc_agent::expand_tilde;

use disks::{
    compute_space_metrics, is_path_writable, resolve_mount_info_for_path, stat_disk_space,
    supports_linux_prefixes, MountEntry,
};

pub const LIBRARY_DIR_NAME: &str = "MemCardLibrary";
pub const MANIFEST_FILENAME: &str = ".memcard-library.json";
pub const MANIFEST_SCHEMA_VERSION: u32 = 1;
pub const MANAGED_BY: &str = "memcard-desktop";

pub const SUBDIR_PC_GAMES: &str = "pc-games";
pub const SUBDIR_HEROIC: &str = "heroic";
pub const SUBDIR_RECOMPS: &str = "recomps";
pub const SUBDIR_PREFIXES: &str = "prefixes";
pub const SUBDIR_ROMS: &str = "roms";
pub const SUBDIR_STAGING: &str = "staging";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ManifestSubdirs {
    pub pc_games: bool,
    pub recomps: bool,
    pub prefixes: bool,
    pub roms: bool,
    pub staging: bool,
}

impl From<&StorageLibrarySubdirsDto> for ManifestSubdirs {
    fn from(s: &StorageLibrarySubdirsDto) -> Self {
        Self {
            pc_games: s.pc_games,
            recomps: s.recomps,
            prefixes: s.prefixes,
            roms: s.roms,
            staging: s.staging,
        }
    }
}

impl From<&ManifestSubdirs> for StorageLibrarySubdirsDto {
    fn from(s: &ManifestSubdirs) -> Self {
        Self {
            pc_games: s.pc_games,
            recomps: s.recomps,
            prefixes: s.prefixes,
            roms: s.roms,
            staging: s.staging,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LibraryManifest {
    pub schema_version: u32,
    pub library_id: String,
    pub label: String,
    pub created_at: String,
    pub managed_by: String,
    pub subdirs: ManifestSubdirs,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

pub fn validate_parent_path(raw: &str) -> AppResult<PathBuf> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Informe o caminho do disco ou pasta base.".to_string(),
        ));
    }
    if trimmed.contains('\0') || trimmed.chars().any(char::is_control) {
        return Err(DomainError::Validation(
            "O caminho informado contém caracteres inválidos.".to_string(),
        ));
    }
    let expanded = expand_tilde(trimmed);
    if expanded
        .components()
        .any(|c| matches!(c, Component::ParentDir))
    {
        return Err(DomainError::Validation(
            "O caminho da biblioteca não pode conter '..'.".to_string(),
        ));
    }
    if !expanded.is_absolute() {
        return Err(DomainError::Validation(
            "Informe um caminho absoluto (ou iniciado por '~/').".to_string(),
        ));
    }
    let meta = fs::symlink_metadata(&expanded).map_err(|err| {
        DomainError::Validation(format!(
            "Diretório selecionado não existe ou não está acessível ({}): {err}",
            expanded.display()
        ))
    })?;
    if meta.file_type().is_symlink() {
        let canon = fs::canonicalize(&expanded).map_err(|err| {
            DomainError::Validation(format!(
                "Link simbólico inválido ou quebrado ({}): {err}",
                expanded.display()
            ))
        })?;
        if !canon.is_dir() {
            return Err(DomainError::Validation(
                "O destino selecionado não é um diretório.".to_string(),
            ));
        }
        return Ok(canon);
    }
    if !meta.is_dir() {
        return Err(DomainError::Validation(
            "O caminho selecionado precisa ser um diretório.".to_string(),
        ));
    }
    fs::canonicalize(&expanded).map_err(|err| {
        DomainError::Validation(format!(
            "Não foi possível resolver o diretório ({}): {err}",
            expanded.display()
        ))
    })
}

pub fn read_manifest(root_path: &Path) -> AppResult<LibraryManifest> {
    let manifest_path = root_path.join(MANIFEST_FILENAME);
    let raw = fs::read_to_string(&manifest_path).map_err(|err| {
        DomainError::Validation(format!(
            "Falha ao ler manifesto {}: {err}",
            manifest_path.display()
        ))
    })?;
    let manifest: LibraryManifest = serde_json::from_str(&raw).map_err(|err| {
        DomainError::Validation(format!(
            "Manifesto {} inválido: {err}",
            manifest_path.display()
        ))
    })?;
    if manifest.schema_version > MANIFEST_SCHEMA_VERSION {
        return Err(DomainError::Validation(format!(
            "Manifesto {} usa schema v{} não suportado por esta versão do app.",
            manifest_path.display(),
            manifest.schema_version
        )));
    }
    if manifest.library_id.trim().is_empty() {
        return Err(DomainError::Validation(
            "Manifesto da biblioteca não possui library_id válido.".to_string(),
        ));
    }
    Ok(manifest)
}

fn write_manifest(root_path: &Path, manifest: &LibraryManifest) -> AppResult<()> {
    let manifest_path = root_path.join(MANIFEST_FILENAME);
    let json = serde_json::to_vec_pretty(manifest)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao serializar manifesto: {err}")))?;
    atomic_write_bytes(&manifest_path, &json, true)
}

fn enabled_subdir_names(subdirs: &StorageLibrarySubdirsDto) -> Vec<&'static str> {
    let mut names = Vec::new();
    if subdirs.pc_games {
        names.push(SUBDIR_PC_GAMES);
        names.push(SUBDIR_HEROIC);
    }
    if subdirs.recomps {
        names.push(SUBDIR_RECOMPS);
    }
    if subdirs.prefixes {
        names.push(SUBDIR_PREFIXES);
    }
    if subdirs.roms {
        names.push(SUBDIR_ROMS);
    }
    if subdirs.staging {
        names.push(SUBDIR_STAGING);
    }
    names
}

fn map_fs_create_err(path: &Path, err: std::io::Error) -> DomainError {
    if err.kind() == std::io::ErrorKind::PermissionDenied {
        DomainError::PermissionDenied(format!(
            "Não foi possível criar a biblioteca em {} (sem permissão de escrita). Escolha sua pasta pessoal ou outra pasta gravável.",
            path.display()
        ))
    } else {
        DomainError::Unexpected(format!(
            "Falha ao criar pasta {}: {err}",
            path.display()
        ))
    }
}

fn ensure_enabled_subdirs(root_path: &Path, subdirs: &StorageLibrarySubdirsDto) -> AppResult<()> {
    for name in enabled_subdir_names(subdirs) {
        if name == SUBDIR_HEROIC && root_path.join(name).is_symlink() {
            return Err(DomainError::Validation(
                "A pasta heroic/ não pode ser um link simbólico.".into(),
            ));
        }
        let dir = ensure_within_root(root_path, &root_path.join(name))?;
        fs::create_dir_all(&dir).map_err(|err| map_fs_create_err(&dir, err))?;
    }
    Ok(())
}

/// Upgrade existing PC libraries without recreating missing mounts or following a redirected folder.
pub(super) fn ensure_heroic_dir(record: &StorageLibraryRecord) -> AppResult<Option<PathBuf>> {
    let root = Path::new(&record.root_path);
    if !record.subdirs.pc_games || !root.join(MANIFEST_FILENAME).is_file() {
        return Ok(None);
    }
    let manifest = read_manifest(root)?;
    if manifest.library_id != record.id || manifest.managed_by != MANAGED_BY {
        return Ok(None);
    }
    let dir = root.join(SUBDIR_HEROIC);
    if dir.is_symlink() {
        return Err(DomainError::Validation(format!(
            "A pasta {} é um link simbólico.",
            dir.display()
        )));
    }
    if !dir.is_dir() {
        fs::create_dir(&dir).map_err(|err| map_fs_create_err(&dir, err))?;
    }
    Ok(is_path_writable(&dir).then_some(dir))
}

fn default_label_for_path(parent: &Path, mount_point: Option<&str>) -> String {
    if let Some(mp) = mount_point {
        if mp == "/" {
            return "Sistema (/)".to_string();
        }
        if let Some(name) = Path::new(mp).file_name() {
            let s = name.to_string_lossy().trim().to_string();
            if !s.is_empty() {
                return s;
            }
        }
    }
    parent
        .file_name()
        .map(|n| n.to_string_lossy().trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "Biblioteca Local".to_string())
}

fn check_prefix_fs_policy(
    subdirs: &StorageLibrarySubdirsDto,
    filesystem: Option<&str>,
    allow_incompatible: bool,
) -> AppResult<()> {
    if !subdirs.prefixes || allow_incompatible {
        return Ok(());
    }
    if let Some(fs_type) = filesystem {
        if !supports_linux_prefixes(fs_type) {
            return Err(DomainError::Validation(format!(
                "O sistema de arquivos '{fs_type}' não suporta permissões/symlinks POSIX necessários para prefixos Proton/Wine. Desmarque 'prefixes/' ou confirme explicitamente para prosseguir."
            )));
        }
    }
    Ok(())
}

pub fn create_or_adopt_library_with(
    input: &StorageLibraryCreateInputDto,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> AppResult<(StorageLibraryRecord, bool /* adopted */)> {
    let parent = validate_parent_path(&input.parent_path)?;
    let (mount_point, filesystem, disk_kind) =
        resolve_mount_info_for_path(&parent, mounts, sys_block_root);

    let adopting_direct = parent
        .file_name()
        .map(|n| n == LIBRARY_DIR_NAME)
        .unwrap_or(false)
        && parent.join(MANIFEST_FILENAME).is_file();

    let root_path = if adopting_direct {
        parent.clone()
    } else {
        ensure_within_root(&parent, &parent.join(LIBRARY_DIR_NAME))?
    };

    let manifest_exists = root_path.join(MANIFEST_FILENAME).is_file();
    let allow_incompat = input.allow_incompatible_prefixes.unwrap_or(false);
    let now = Utc::now().to_rfc3339();

    if manifest_exists {
        let mut manifest = read_manifest(&root_path)?;
        let effective_subdirs = StorageLibrarySubdirsDto::from(&manifest.subdirs);
        check_prefix_fs_policy(&effective_subdirs, filesystem.as_deref(), allow_incompat)?;

        let desired_label = input
            .label
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(ToString::to_string)
            .unwrap_or_else(|| manifest.label.clone());

        let mut changed = false;
        if manifest.label != desired_label {
            manifest.label = desired_label;
            changed = true;
        }
        ensure_enabled_subdirs(&root_path, &effective_subdirs)?;
        if changed {
            write_manifest(&root_path, &manifest)?;
        }

        let record = StorageLibraryRecord {
            id: manifest.library_id,
            label: manifest.label,
            root_path: root_path.to_string_lossy().into_owned(),
            mount_point,
            filesystem,
            disk_kind,
            is_default: input.is_default.unwrap_or(false),
            subdirs: effective_subdirs,
            created_at: manifest.created_at,
            updated_at: now,
            last_scanned_at: None,
        };
        return Ok((record, true));
    }

    check_prefix_fs_policy(&input.subdirs, filesystem.as_deref(), allow_incompat)?;
    fs::create_dir_all(&root_path).map_err(|err| map_fs_create_err(&root_path, err))?;
    ensure_enabled_subdirs(&root_path, &input.subdirs)?;

    let label = input
        .label
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .unwrap_or_else(|| default_label_for_path(&parent, mount_point.as_deref()));

    let manifest = LibraryManifest {
        schema_version: MANIFEST_SCHEMA_VERSION,
        library_id: Uuid::new_v4().to_string(),
        label: label.clone(),
        created_at: now.clone(),
        managed_by: MANAGED_BY.to_string(),
        subdirs: ManifestSubdirs::from(&input.subdirs),
        extra: BTreeMap::new(),
    };
    write_manifest(&root_path, &manifest)?;

    let record = StorageLibraryRecord {
        id: manifest.library_id,
        label,
        root_path: root_path.to_string_lossy().into_owned(),
        mount_point,
        filesystem,
        disk_kind,
        is_default: input.is_default.unwrap_or(false),
        subdirs: input.subdirs.clone(),
        created_at: now.clone(),
        updated_at: now,
        last_scanned_at: None,
    };
    Ok((record, false))
}

pub fn update_library_manifest_with(
    existing: &StorageLibraryRecord,
    input: &StorageLibraryUpdateInputDto,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> AppResult<StorageLibraryRecord> {
    let clean_label = input.label.trim();
    if clean_label.is_empty() {
        return Err(DomainError::Validation(
            "O rótulo da biblioteca não pode ser vazio.".to_string(),
        ));
    }
    let root_path = Path::new(&existing.root_path);
    let (mount_point, filesystem, disk_kind) = if root_path.is_dir() {
        resolve_mount_info_for_path(root_path, mounts, sys_block_root)
    } else {
        (
            existing.mount_point.clone(),
            existing.filesystem.clone(),
            existing.disk_kind,
        )
    };
    let effective_fs = filesystem.as_deref().or(existing.filesystem.as_deref());
    check_prefix_fs_policy(
        &input.subdirs,
        effective_fs,
        input.allow_incompatible_prefixes.unwrap_or(false),
    )?;

    if root_path.is_dir() {
        ensure_enabled_subdirs(root_path, &input.subdirs)?;
        let mut manifest = if root_path.join(MANIFEST_FILENAME).is_file() {
            read_manifest(root_path)?
        } else {
            LibraryManifest {
                schema_version: MANIFEST_SCHEMA_VERSION,
                library_id: existing.id.clone(),
                label: clean_label.to_string(),
                created_at: existing.created_at.clone(),
                managed_by: MANAGED_BY.to_string(),
                subdirs: ManifestSubdirs::from(&input.subdirs),
                extra: BTreeMap::new(),
            }
        };
        manifest.label = clean_label.to_string();
        manifest.subdirs = ManifestSubdirs::from(&input.subdirs);
        write_manifest(root_path, &manifest)?;
    }

    Ok(StorageLibraryRecord {
        id: existing.id.clone(),
        label: clean_label.to_string(),
        root_path: existing.root_path.clone(),
        mount_point,
        filesystem,
        disk_kind: if disk_kind == DiskKind::Unknown {
            existing.disk_kind
        } else {
            disk_kind
        },
        is_default: existing.is_default,
        subdirs: input.subdirs.clone(),
        created_at: existing.created_at.clone(),
        updated_at: Utc::now().to_rfc3339(),
        last_scanned_at: existing.last_scanned_at.clone(),
    })
}

pub fn inspect_library_status(
    record: &StorageLibraryRecord,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> StorageLibraryDto {
    let root = Path::new(&record.root_path);
    let mut issues = Vec::new();

    if !root.exists() || !root.is_dir() {
        issues.push(
            "Diretório da biblioteca inacessível (disco desconectado ou desmontado).".to_string(),
        );
        let supports_prefixes = record
            .filesystem
            .as_deref()
            .map(supports_linux_prefixes)
            .unwrap_or(false);
        return StorageLibraryDto {
            id: record.id.clone(),
            label: record.label.clone(),
            root_path: record.root_path.clone(),
            mount_point: record.mount_point.clone(),
            filesystem: record.filesystem.clone(),
            disk_kind: record.disk_kind,
            status: LibraryStatus::Offline,
            is_default: record.is_default,
            subdirs: record.subdirs.clone(),
            total_bytes: None,
            free_bytes: None,
            used_pct: None,
            supports_linux_prefixes: supports_prefixes,
            low_space_warning: false,
            issues,
            created_at: record.created_at.clone(),
            updated_at: record.updated_at.clone(),
            last_scanned_at: record.last_scanned_at.clone(),
        };
    }

    let (mount_point, filesystem, disk_kind) =
        resolve_mount_info_for_path(root, mounts, sys_block_root);
    let eff_mount = mount_point.or_else(|| record.mount_point.clone());
    let eff_fs = filesystem.or_else(|| record.filesystem.clone());
    let eff_kind = if disk_kind == DiskKind::Unknown {
        record.disk_kind
    } else {
        disk_kind
    };
    let supports_prefixes = eff_fs
        .as_deref()
        .map(supports_linux_prefixes)
        .unwrap_or(false);

    let (total_bytes, free_bytes, used_pct, low_space_warning) = match stat_disk_space(root) {
        Some((t, f)) => {
            let (pct, warn) = compute_space_metrics(t, f);
            (Some(t), Some(f), Some(pct), warn)
        }
        None => (None, None, None, false),
    };

    let manifest_path = root.join(MANIFEST_FILENAME);
    if !manifest_path.is_file() {
        issues.push(format!("Manifesto {MANIFEST_FILENAME} ausente."));
    } else if let Err(err) = read_manifest(root) {
        issues.push(format!("Manifesto inválido: {err}"));
    }

    if !is_path_writable(root) {
        issues.push("Sem permissão de escrita na pasta da biblioteca.".to_string());
    }

    for sub in enabled_subdir_names(&record.subdirs) {
        if !root.join(sub).is_dir() {
            issues.push(format!("Subpasta habilitada ausente: {sub}/"));
        }
    }

    let status = if issues.is_empty() {
        LibraryStatus::Online
    } else {
        LibraryStatus::Degraded
    };

    StorageLibraryDto {
        id: record.id.clone(),
        label: record.label.clone(),
        root_path: record.root_path.clone(),
        mount_point: eff_mount,
        filesystem: eff_fs,
        disk_kind: eff_kind,
        status,
        is_default: record.is_default,
        subdirs: record.subdirs.clone(),
        total_bytes,
        free_bytes,
        used_pct,
        supports_linux_prefixes: supports_prefixes,
        low_space_warning,
        issues,
        created_at: record.created_at.clone(),
        updated_at: record.updated_at.clone(),
        last_scanned_at: record.last_scanned_at.clone(),
    }
}

fn read_level1_subdirs(dir: &Path, require_pfx: bool) -> Vec<String> {
    let Ok(entries) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut names = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') {
            continue;
        }
        let path = entry.path();
        if !path.is_dir() {
            continue;
        }
        if require_pfx && !path.join("pfx").is_dir() {
            continue;
        }
        names.push(name);
    }
    names.sort();
    names
}

pub fn scan_library_shallow(record: &StorageLibraryRecord) -> AppResult<StorageLibraryScanResultDto> {
    let root = Path::new(&record.root_path);
    if !root.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Biblioteca '{}' está offline ou inacessível ({}).",
            record.label, record.root_path
        )));
    }
    let started = Instant::now();
    let pc_games_found = if record.subdirs.pc_games {
        read_level1_subdirs(&root.join(SUBDIR_PC_GAMES), false)
    } else {
        Vec::new()
    };
    let heroic_games_found = if record.subdirs.pc_games && !root.join(SUBDIR_HEROIC).is_symlink() {
        read_level1_subdirs(&root.join(SUBDIR_HEROIC), false)
    } else {
        Vec::new()
    };
    let recomps_found = if record.subdirs.recomps {
        read_level1_subdirs(&root.join(SUBDIR_RECOMPS), false)
    } else {
        Vec::new()
    };
    let prefixes_found = if record.subdirs.prefixes {
        read_level1_subdirs(&root.join(SUBDIR_PREFIXES), true)
    } else {
        Vec::new()
    };
    let rom_folders_found = if record.subdirs.roms {
        read_level1_subdirs(&root.join(SUBDIR_ROMS), false)
    } else {
        Vec::new()
    };

    Ok(StorageLibraryScanResultDto {
        library_id: record.id.clone(),
        pc_games_found,
        heroic_games_found,
        recomps_found,
        prefixes_found,
        rom_folders_found,
        duration_ms: started.elapsed().as_millis() as u64,
        scanned_at: Utc::now().to_rfc3339(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ext4_mount(mount_point: &Path) -> Vec<MountEntry> {
        vec![MountEntry {
            device: "/dev/nvme0n1p1".into(),
            mount_point: mount_point.to_string_lossy().into_owned(),
            filesystem: "ext4".into(),
            options: "rw".into(),
        }]
    }

    fn ntfs_mount(mount_point: &Path) -> Vec<MountEntry> {
        vec![MountEntry {
            device: "/dev/sdc1".into(),
            mount_point: mount_point.to_string_lossy().into_owned(),
            filesystem: "ntfs3".into(),
            options: "rw".into(),
        }]
    }

    #[test]
    fn creates_new_library_and_adopts_existing_preserving_id_and_extra_fields() {
        let tmp = tempfile::tempdir().unwrap();
        let mounts = ext4_mount(tmp.path());
        let sys_block = tmp.path().join("sys_block");

        let input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: Some("SSD Jogos".into()),
            is_default: Some(true),
            subdirs: StorageLibrarySubdirsDto {
                pc_games: true,
                recomps: true,
                prefixes: true,
                roms: false,
                staging: true,
            },
            allow_incompatible_prefixes: None,
        };
        let (created, adopted) = create_or_adopt_library_with(&input, &mounts, &sys_block).unwrap();
        assert!(!adopted);
        let root = PathBuf::from(&created.root_path);
        assert!(root.join(MANIFEST_FILENAME).is_file());
        assert!(root.join(SUBDIR_PC_GAMES).is_dir());
        assert!(root.join(SUBDIR_HEROIC).is_dir());
        assert!(root.join(SUBDIR_RECOMPS).is_dir());
        assert!(root.join(SUBDIR_PREFIXES).is_dir());
        assert!(root.join(SUBDIR_STAGING).is_dir());
        assert!(!root.join(SUBDIR_ROMS).exists());

        // Injeta campo desconhecido no manifesto e re-adota com novo label.
        let manifest_path = root.join(MANIFEST_FILENAME);
        let mut val: Value = serde_json::from_str(&fs::read_to_string(&manifest_path).unwrap()).unwrap();
        val["future_field"] = Value::String("preserve-me".into());
        fs::write(&manifest_path, serde_json::to_vec_pretty(&val).unwrap()).unwrap();

        let adopt_input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: Some("SSD Renomeado".into()),
            is_default: Some(false),
            subdirs: StorageLibrarySubdirsDto::default(),
            allow_incompatible_prefixes: None,
        };
        let (re_adopted, was_adopted) =
            create_or_adopt_library_with(&adopt_input, &mounts, &sys_block).unwrap();
        assert!(was_adopted);
        assert_eq!(re_adopted.id, created.id);
        assert_eq!(re_adopted.label, "SSD Renomeado");

        let reread: Value = serde_json::from_str(&fs::read_to_string(&manifest_path).unwrap()).unwrap();
        assert_eq!(reread["future_field"], "preserve-me");
    }

    #[test]
    fn heroic_upgrades_only_matching_mounted_pc_libraries() {
        let tmp = tempfile::tempdir().unwrap();
        let input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: None,
            is_default: Some(true),
            subdirs: StorageLibrarySubdirsDto::default(),
            allow_incompatible_prefixes: None,
        };
        let (mut library, _) =
            create_or_adopt_library_with(&input, &ext4_mount(tmp.path()), tmp.path()).unwrap();
        let dir = Path::new(&library.root_path).join(SUBDIR_HEROIC);
        fs::remove_dir(&dir).unwrap();
        library.subdirs.pc_games = false;
        assert!(ensure_heroic_dir(&library).unwrap().is_none());
        library.subdirs.pc_games = true;
        assert_eq!(ensure_heroic_dir(&library).unwrap().as_ref(), Some(&dir));
        assert!(dir.is_dir());
        fs::remove_dir(&dir).unwrap();
        std::os::unix::fs::symlink(tmp.path(), &dir).unwrap();
        assert!(ensure_heroic_dir(&library).is_err());
        fs::remove_file(&dir).unwrap();
        library.id = "another-library".into();
        assert!(ensure_heroic_dir(&library).unwrap().is_none());
        assert!(!dir.exists());
        library.root_path = tmp.path().join("unmounted").to_string_lossy().into_owned();
        assert!(ensure_heroic_dir(&library).unwrap().is_none());
        assert!(!Path::new(&library.root_path).exists());
    }

    #[test]
    fn rejects_future_manifest_schema_version() {
        let tmp = tempfile::tempdir().unwrap();
        let lib = tmp.path().join(LIBRARY_DIR_NAME);
        fs::create_dir_all(&lib).unwrap();
        fs::write(
            lib.join(MANIFEST_FILENAME),
            r#"{"schema_version":99,"library_id":"abc","label":"X","created_at":"2026-01-01T00:00:00Z","managed_by":"memcard-desktop","subdirs":{"pc_games":true,"recomps":false,"prefixes":false,"roms":false,"staging":false}}"#,
        )
        .unwrap();
        let err = read_manifest(&lib).unwrap_err();
        assert!(err.to_string().contains("schema v99"));
    }

    #[test]
    fn rejects_prefixes_on_ntfs_without_explicit_confirmation() {
        let tmp = tempfile::tempdir().unwrap();
        let mounts = ntfs_mount(tmp.path());
        let sys_block = tmp.path().join("sys_block");

        let mut input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: Some("HD NTFS".into()),
            is_default: Some(false),
            subdirs: StorageLibrarySubdirsDto::default(),
            allow_incompatible_prefixes: Some(false),
        };
        let err = create_or_adopt_library_with(&input, &mounts, &sys_block).unwrap_err();
        assert!(err.to_string().contains("ntfs3"));

        input.allow_incompatible_prefixes = Some(true);
        let (record, _) = create_or_adopt_library_with(&input, &mounts, &sys_block).unwrap();
        assert_eq!(record.filesystem.as_deref(), Some("ntfs3"));
    }

    #[test]
    fn rejects_path_traversal_and_null_bytes() {
        assert!(validate_parent_path("/tmp/../etc").is_err());
        assert!(validate_parent_path("/tmp/bad\0path").is_err());
        assert!(validate_parent_path("relative/path").is_err());
        assert!(validate_parent_path("").is_err());
    }

    #[test]
    fn inspects_online_offline_and_degraded_states() {
        let tmp = tempfile::tempdir().unwrap();
        let mounts = ext4_mount(tmp.path());
        let sys_block = tmp.path().join("sys_block");

        let input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: Some("Lib Test".into()),
            is_default: Some(true),
            subdirs: StorageLibrarySubdirsDto::default(),
            allow_incompatible_prefixes: None,
        };
        let (record, _) = create_or_adopt_library_with(&input, &mounts, &sys_block).unwrap();

        let online = inspect_library_status(&record, &mounts, &sys_block);
        assert_eq!(online.status, LibraryStatus::Online);
        assert!(online.issues.is_empty());
        assert!(online.supports_linux_prefixes);

        // Remove uma subpasta habilitada -> degraded
        fs::remove_dir(Path::new(&record.root_path).join(SUBDIR_RECOMPS)).unwrap();
        let degraded = inspect_library_status(&record, &mounts, &sys_block);
        assert_eq!(degraded.status, LibraryStatus::Degraded);
        assert!(degraded.issues.iter().any(|i| i.contains("recomps/")));

        // Caminho inexistente -> offline
        let mut missing = record.clone();
        missing.root_path = tmp.path().join("does-not-exist").to_string_lossy().into_owned();
        let offline = inspect_library_status(&missing, &mounts, &sys_block);
        assert_eq!(offline.status, LibraryStatus::Offline);
    }

    #[test]
    fn scan_library_shallow_lists_only_level_one() {
        let tmp = tempfile::tempdir().unwrap();
        let mounts = ext4_mount(tmp.path());
        let sys_block = tmp.path().join("sys_block");

        let input = StorageLibraryCreateInputDto {
            parent_path: tmp.path().to_string_lossy().into_owned(),
            label: Some("Shallow Lib".into()),
            is_default: Some(false),
            subdirs: StorageLibrarySubdirsDto {
                pc_games: true,
                recomps: true,
                prefixes: true,
                roms: true,
                staging: false,
            },
            allow_incompatible_prefixes: None,
        };
        let (record, _) = create_or_adopt_library_with(&input, &mounts, &sys_block).unwrap();
        let root = Path::new(&record.root_path);

        fs::create_dir_all(root.join("pc-games/Hades II/deep/nested")).unwrap();
        fs::create_dir_all(root.join("pc-games/.hidden")).unwrap();
        fs::create_dir_all(root.join("heroic/Example/bin")).unwrap();
        fs::create_dir_all(root.join("recomps/TotK/mods")).unwrap();
        fs::create_dir_all(root.join("prefixes/hades-ii/pfx")).unwrap();
        fs::create_dir_all(root.join("prefixes/incomplete-no-pfx")).unwrap();
        fs::create_dir_all(root.join("roms/snes/sub")).unwrap();

        let scan = scan_library_shallow(&record).unwrap();
        assert_eq!(scan.pc_games_found, vec!["Hades II"]);
        assert_eq!(scan.heroic_games_found, vec!["Example"]);
        assert_eq!(scan.recomps_found, vec!["TotK"]);
        assert_eq!(scan.prefixes_found, vec!["hades-ii"]);
        assert_eq!(scan.rom_folders_found, vec!["snes"]);
    }

    #[test]
    fn maps_permission_denied_to_domain_error() {
        let io_err = std::io::Error::new(std::io::ErrorKind::PermissionDenied, "permission denied");
        let dom_err = map_fs_create_err(Path::new("/home/MemCardLibrary"), io_err);
        let dto = dom_err.to_dto();
        assert_eq!(dto.code, crate::domain::errors::ErrorCode::PermissionDenied);
        assert!(dto.message.contains("/home/MemCardLibrary"));
        assert!(dto.message.contains("sem permissão de escrita"));
    }
}
