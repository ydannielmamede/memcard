use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::domain::models::{DiskKind, SystemDiskDto};

use super::{LIBRARY_DIR_NAME, MANIFEST_FILENAME};

const GIB: u64 = 1024 * 1024 * 1024;
const LOW_SPACE_PCT_THRESHOLD: f64 = 90.0;
const LOW_SPACE_FREE_BYTES_THRESHOLD: u64 = 10 * GIB;

const PSEUDO_FS_TYPES: &[&str] = &[
    "proc",
    "sysfs",
    "tmpfs",
    "devtmpfs",
    "devpts",
    "cgroup",
    "cgroup2",
    "squashfs",
    "overlay",
    "efivarfs",
    "fuse.portal",
    "fuse.gvfsd-fuse",
    "fuse.doc",
    "fuse.appimage",
    "fuse.lxcfs",
    "fusectl",
    "tracefs",
    "securityfs",
    "debugfs",
    "binfmt_misc",
    "mqueue",
    "hugetlbfs",
    "pstore",
    "autofs",
    "configfs",
    "ramfs",
    "rpc_pipefs",
    "nsfs",
    "bpf",
    "selinuxfs",
    "pipefs",
    "sockfs",
];

const POSIX_PREFIX_FS_TYPES: &[&str] = &[
    "ext4", "ext3", "ext2", "btrfs", "xfs", "f2fs", "zfs", "jfs", "reiserfs", "bcachefs",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MountEntry {
    pub device: String,
    pub mount_point: String,
    pub filesystem: String,
    pub options: String,
}

fn unescape_mount_field(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    let bytes = raw.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\\' && i + 3 < bytes.len() {
            let oct = &raw[i + 1..i + 4];
            if oct.bytes().all(|b| (b'0'..=b'7').contains(&b)) {
                if let Ok(code) = u8::from_str_radix(oct, 8) {
                    out.push(code as char);
                    i += 4;
                    continue;
                }
            }
        }
        let ch = raw[i..].chars().next().unwrap_or('\0');
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

pub fn parse_proc_mounts(content: &str) -> Vec<MountEntry> {
    let mut entries = Vec::new();
    for line in content.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let mut parts = trimmed.split_whitespace();
        let (Some(dev), Some(mount), Some(fs_type)) = (parts.next(), parts.next(), parts.next())
        else {
            continue;
        };
        let options = parts.next().unwrap_or_default();
        entries.push(MountEntry {
            device: unescape_mount_field(dev),
            mount_point: unescape_mount_field(mount),
            filesystem: unescape_mount_field(fs_type),
            options: options.to_string(),
        });
    }
    entries
}

pub fn should_include_mount(entry: &MountEntry) -> bool {
    let fs_low = entry.filesystem.to_ascii_lowercase();
    if PSEUDO_FS_TYPES.contains(&fs_low.as_str()) {
        return false;
    }
    if !entry.device.starts_with("/dev/") {
        return false;
    }
    if entry.device.starts_with("/dev/loop") {
        return false;
    }
    let mp = entry.mount_point.as_str();
    if mp == "/boot"
        || mp.starts_with("/boot/")
        || mp == "/snap"
        || mp.starts_with("/snap/")
        || mp == "/sys"
        || mp.starts_with("/sys/")
        || mp == "/proc"
        || mp.starts_with("/proc/")
        || mp == "/dev"
        || mp.starts_with("/dev/")
        || mp == "/tmp"
        || mp.starts_with("/tmp/")
        || mp.starts_with("/var/lib/docker")
        || mp.starts_with("/var/lib/containers")
        || mp.starts_with("/var/lib/flatpak")
        || mp.starts_with("/var/lib/lxc")
    {
        return false;
    }
    if (mp == "/run" || mp.starts_with("/run/")) && !mp.starts_with("/run/media/") {
        return false;
    }
    true
}

pub fn read_system_mounts() -> Vec<MountEntry> {
    let Ok(content) = fs::read_to_string("/proc/mounts") else {
        return Vec::new();
    };
    parse_proc_mounts(&content)
}

pub fn supports_linux_prefixes(filesystem: &str) -> bool {
    let low = filesystem.trim().to_ascii_lowercase();
    POSIX_PREFIX_FS_TYPES.contains(&low.as_str())
}

pub fn compute_space_metrics(total_bytes: u64, free_bytes: u64) -> (f64, bool) {
    if total_bytes == 0 {
        return (0.0, false);
    }
    let used = total_bytes.saturating_sub(free_bytes);
    let raw_pct = (used as f64 / total_bytes as f64) * 100.0;
    let rounded_pct = (raw_pct * 10.0).round() / 10.0;
    let warning =
        rounded_pct >= LOW_SPACE_PCT_THRESHOLD || free_bytes < LOW_SPACE_FREE_BYTES_THRESHOLD;
    (rounded_pct, warning)
}

fn strip_partition_suffix(name: &str) -> String {
    if name.starts_with("nvme") || name.starts_with("mmcblk") || name.starts_with("loop") {
        if let Some(pos) = name.rfind('p') {
            if pos > 0 && name[pos + 1..].bytes().all(|b| b.is_ascii_digit()) {
                return name[..pos].to_string();
            }
        }
        return name.to_string();
    }
    let trimmed = name.trim_end_matches(|c: char| c.is_ascii_digit());
    if trimmed.is_empty() {
        name.to_string()
    } else {
        trimmed.to_string()
    }
}

fn resolve_dm_slave(dev_name: &str, sys_block_root: &Path, depth: usize) -> Option<String> {
    if depth > 4 {
        return None;
    }
    let slaves_dir = sys_block_root.join(dev_name).join("slaves");
    let entries = fs::read_dir(slaves_dir).ok()?;
    for entry in entries.flatten() {
        let slave_name = entry.file_name().to_string_lossy().into_owned();
        if slave_name.starts_with("dm-") {
            if let Some(inner) = resolve_dm_slave(&slave_name, sys_block_root, depth + 1) {
                return Some(inner);
            }
        }
        let base = strip_partition_suffix(&slave_name);
        if sys_block_root.join(&base).exists() {
            return Some(base);
        }
        return Some(slave_name);
    }
    None
}

pub fn resolve_base_block_device(device: &str, sys_block_root: &Path) -> Option<String> {
    let raw_path = Path::new(device);
    let resolved_path = fs::canonicalize(raw_path).unwrap_or_else(|_| raw_path.to_path_buf());
    let dev_name = resolved_path.file_name()?.to_string_lossy().into_owned();

    if dev_name.starts_with("dm-") {
        if let Some(slave) = resolve_dm_slave(&dev_name, sys_block_root, 0) {
            return Some(slave);
        }
        return Some(dev_name);
    }

    let base = strip_partition_suffix(&dev_name);
    if sys_block_root.join(&base).exists() {
        return Some(base);
    }
    if sys_block_root.join(&dev_name).exists() {
        return Some(dev_name);
    }
    Some(base)
}

pub fn classify_disk_kind(device: &str, sys_block_root: &Path) -> DiskKind {
    let Some(base) = resolve_base_block_device(device, sys_block_root) else {
        return DiskKind::Unknown;
    };
    let dev_dir = sys_block_root.join(&base);
    if let Ok(removable) = fs::read_to_string(dev_dir.join("removable")) {
        if removable.trim() == "1" {
            return DiskKind::Removable;
        }
    }
    if let Ok(rotational) = fs::read_to_string(dev_dir.join("queue/rotational")) {
        return match rotational.trim() {
            "0" => DiskKind::Ssd,
            "1" => DiskKind::Hdd,
            _ => DiskKind::Unknown,
        };
    }
    DiskKind::Unknown
}

#[cfg(unix)]
pub fn stat_disk_space(path: &Path) -> Option<(u64, u64)> {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;

    let c_path = CString::new(path.as_os_str().as_bytes()).ok()?;
    let mut stat: libc::statvfs = unsafe { std::mem::zeroed() };
    let rc = unsafe { libc::statvfs(c_path.as_ptr(), &mut stat) };
    if rc != 0 {
        return None;
    }
    let block_size = if stat.f_frsize > 0 {
        stat.f_frsize
    } else {
        stat.f_bsize
    } as u64;
    let total = (stat.f_blocks as u64).saturating_mul(block_size);
    let free = (stat.f_bavail as u64).saturating_mul(block_size);
    Some((total, free))
}

#[cfg(not(unix))]
pub fn stat_disk_space(_path: &Path) -> Option<(u64, u64)> {
    None
}

#[cfg(unix)]
pub fn is_path_writable(path: &Path) -> bool {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;

    let Ok(c_path) = CString::new(path.as_os_str().as_bytes()) else {
        return false;
    };
    unsafe { libc::access(c_path.as_ptr(), libc::W_OK | libc::X_OK) == 0 }
}

#[cfg(not(unix))]
pub fn is_path_writable(path: &Path) -> bool {
    path.is_dir()
}

pub fn parse_steam_library_folders_vdf(content: &str) -> Vec<String> {
    let mut paths = Vec::new();
    let mut seen = HashSet::new();
    for line in content.lines() {
        let trimmed = line.trim();
        let mut tokens = Vec::new();
        let mut chars = trimmed.chars().peekable();
        while let Some(ch) = chars.next() {
            if ch == '"' {
                let mut val = String::new();
                while let Some(c) = chars.next() {
                    if c == '\\' {
                        if let Some(esc) = chars.next() {
                            val.push(esc);
                        }
                    } else if c == '"' {
                        break;
                    } else {
                        val.push(c);
                    }
                }
                tokens.push(val);
            }
        }
        if tokens.len() == 2 && tokens[0].eq_ignore_ascii_case("path") {
            let p = tokens[1].trim();
            if !p.is_empty() && seen.insert(p.to_string()) {
                paths.push(p.to_string());
            }
        }
    }
    paths
}

pub fn discover_steam_library_paths() -> Vec<String> {
    let Some(home) = dirs::home_dir() else {
        return Vec::new();
    };
    let vdf_candidates = [
        home.join(".local/share/Steam/steamapps/libraryfolders.vdf"),
        home.join(".steam/steam/steamapps/libraryfolders.vdf"),
        home.join(".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/libraryfolders.vdf"),
    ];
    let mut result = Vec::new();
    let mut seen = HashSet::new();
    for vdf in vdf_candidates {
        let Ok(content) = fs::read_to_string(&vdf) else {
            continue;
        };
        for raw in parse_steam_library_folders_vdf(&content) {
            let norm = fs::canonicalize(&raw)
                .map(|p| p.to_string_lossy().into_owned())
                .unwrap_or(raw);
            if seen.insert(norm.clone()) {
                result.push(norm);
            }
        }
    }
    result
}

fn friendly_mount_label(mount_point: &str) -> String {
    if mount_point == "/" {
        return "Sistema (/)".to_string();
    }
    if let Some(name) = Path::new(mount_point).file_name() {
        let s = name.to_string_lossy().into_owned();
        if !s.is_empty() {
            return s;
        }
    }
    mount_point.to_string()
}

pub fn find_best_mount<'a>(path: &Path, mounts: &'a [MountEntry]) -> Option<&'a MountEntry> {
    let target = fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    mounts
        .iter()
        .filter(|m| {
            let mp = Path::new(&m.mount_point);
            target == mp || target.starts_with(mp)
        })
        .max_by_key(|m| m.mount_point.len())
}

pub fn resolve_mount_info_for_path(
    path: &Path,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> (Option<String>, Option<String>, DiskKind) {
    let Some(best) = find_best_mount(path, mounts) else {
        return (None, None, DiskKind::Unknown);
    };
    let kind = classify_disk_kind(&best.device, sys_block_root);
    (
        Some(best.mount_point.clone()),
        Some(best.filesystem.clone()),
        kind,
    )
}

fn steam_paths_for_mount(
    mount_point: &str,
    steam_paths: &[String],
    all_mounts: &[MountEntry],
) -> Vec<String> {
    steam_paths
        .iter()
        .filter(|sp| {
            find_best_mount(Path::new(sp), all_mounts)
                .map(|m| m.mount_point == mount_point)
                .unwrap_or(false)
        })
        .cloned()
        .collect()
}

pub fn resolve_suggested_writable_path(
    mount_point: &str,
    mounts: &[MountEntry],
    home_dir: Option<&Path>,
) -> Option<String> {
    let home = home_dir?;
    if !home.is_dir() || !is_path_writable(home) {
        return None;
    }
    let mp = Path::new(mount_point);
    if home == mp {
        return None;
    }
    let best = find_best_mount(home, mounts)?;
    if best.mount_point == mount_point {
        Some(home.to_string_lossy().into_owned())
    } else {
        None
    }
}

pub fn list_system_disks_with_home(
    mounts: &[MountEntry],
    sys_block_root: &Path,
    steam_paths: &[String],
    home_dir: Option<&Path>,
) -> Vec<SystemDiskDto> {
    let filtered: Vec<&MountEntry> = mounts.iter().filter(|m| should_include_mount(m)).collect();
    let mut seen_mounts = HashSet::new();
    let mut disks = Vec::new();

    for entry in filtered {
        if !seen_mounts.insert(entry.mount_point.clone()) {
            continue;
        }
        let mp_path = Path::new(&entry.mount_point);
        if !mp_path.exists() {
            continue;
        }
        let (total_bytes, free_bytes) = stat_disk_space(mp_path).unwrap_or((0, 0));
        let (used_pct, low_space_warning) = compute_space_metrics(total_bytes, free_bytes);
        let writable = is_path_writable(mp_path);
        let suggested_path = if !writable {
            resolve_suggested_writable_path(&entry.mount_point, mounts, home_dir)
        } else {
            None
        };

        let candidate_lib = mp_path.join(LIBRARY_DIR_NAME);
        let existing_library_path = candidate_lib
            .join(MANIFEST_FILENAME)
            .is_file()
            .then(|| candidate_lib.to_string_lossy().into_owned())
            .or_else(|| {
                suggested_path.as_deref().and_then(|sp| {
                    let sp_lib = Path::new(sp).join(LIBRARY_DIR_NAME);
                    sp_lib
                        .join(MANIFEST_FILENAME)
                        .is_file()
                        .then(|| sp_lib.to_string_lossy().into_owned())
                })
            });

        let steam_library_paths =
            steam_paths_for_mount(&entry.mount_point, steam_paths, mounts);

        disks.push(SystemDiskDto {
            device: entry.device.clone(),
            mount_point: entry.mount_point.clone(),
            label: friendly_mount_label(&entry.mount_point),
            filesystem: entry.filesystem.clone(),
            disk_kind: classify_disk_kind(&entry.device, sys_block_root),
            total_bytes,
            free_bytes,
            used_pct,
            writable,
            suggested_path,
            supports_linux_prefixes: supports_linux_prefixes(&entry.filesystem),
            low_space_warning,
            existing_library_path,
            steam_library_paths,
        });
    }

    disks.sort_by(|a, b| {
        if a.mount_point == "/" {
            std::cmp::Ordering::Greater
        } else if b.mount_point == "/" {
            std::cmp::Ordering::Less
        } else {
            a.mount_point.cmp(&b.mount_point)
        }
    });
    disks
}

pub fn list_system_disks_with(
    mounts: &[MountEntry],
    sys_block_root: &Path,
    steam_paths: &[String],
) -> Vec<SystemDiskDto> {
    let home = dirs::home_dir();
    list_system_disks_with_home(mounts, sys_block_root, steam_paths, home.as_deref())
}

pub fn list_system_disks() -> Vec<SystemDiskDto> {
    let mounts = read_system_mounts();
    let sys_block = PathBuf::from("/sys/block");
    let steam_paths = discover_steam_library_paths();
    list_system_disks_with(&mounts, &sys_block, &steam_paths)
}

#[cfg(test)]
mod tests {
    use super::*;

    const MOUNTS_FIXTURE: &str = "\
proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0
sysfs /sys sysfs rw,nosuid,nodev,noexec,relatime 0 0
tmpfs /run tmpfs rw,nosuid,nodev,size=1600000k 0 0
/dev/nvme0n1p2 / ext4 rw,relatime 0 0
/dev/nvme0n1p1 /boot/efi vfat rw,relatime 0 0
/dev/sdb1 /home/user/hd500 ext4 rw,relatime 0 0
/dev/sdc1 /run/media/user/Jogos\\040NTFS ntfs3 rw,relatime 0 0
/dev/loop0 /snap/core22/100 squashfs ro,nodev,relatime 0 0
overlay /var/lib/docker/overlay2/abc/merged overlay rw,relatime 0 0
portal /run/user/1000/doc fuse.portal rw,nosuid,nodev 0 0
/dev/sdd1 /mnt/backup btrfs rw,relatime 0 0
";

    #[test]
    fn parses_and_filters_proc_mounts_fixture() {
        let parsed = parse_proc_mounts(MOUNTS_FIXTURE);
        assert_eq!(parsed.len(), 11);
        let ntfs = parsed
            .iter()
            .find(|m| m.device == "/dev/sdc1")
            .expect("sdc1 present");
        assert_eq!(ntfs.mount_point, "/run/media/user/Jogos NTFS");

        let included: Vec<&str> = parsed
            .iter()
            .filter(|m| should_include_mount(m))
            .map(|m| m.mount_point.as_str())
            .collect();
        assert_eq!(
            included,
            vec![
                "/",
                "/home/user/hd500",
                "/run/media/user/Jogos NTFS",
                "/mnt/backup"
            ]
        );
    }

    #[test]
    fn classifies_ssd_hdd_removable_and_dm_slaves() {
        let tmp = tempfile::tempdir().unwrap();
        let sys_block = tmp.path();

        // nvme0n1 -> SSD
        fs::create_dir_all(sys_block.join("nvme0n1/queue")).unwrap();
        fs::write(sys_block.join("nvme0n1/removable"), "0\n").unwrap();
        fs::write(sys_block.join("nvme0n1/queue/rotational"), "0\n").unwrap();

        // sdb -> HDD
        fs::create_dir_all(sys_block.join("sdb/queue")).unwrap();
        fs::write(sys_block.join("sdb/removable"), "0\n").unwrap();
        fs::write(sys_block.join("sdb/queue/rotational"), "1\n").unwrap();

        // sdc -> removable
        fs::create_dir_all(sys_block.join("sdc/queue")).unwrap();
        fs::write(sys_block.join("sdc/removable"), "1\n").unwrap();
        fs::write(sys_block.join("sdc/queue/rotational"), "1\n").unwrap();

        // dm-0 -> slave sdb1 -> HDD
        fs::create_dir_all(sys_block.join("dm-0/slaves/sdb1")).unwrap();

        assert_eq!(
            classify_disk_kind("/dev/nvme0n1p2", sys_block),
            DiskKind::Ssd
        );
        assert_eq!(classify_disk_kind("/dev/sdb1", sys_block), DiskKind::Hdd);
        assert_eq!(
            classify_disk_kind("/dev/sdc1", sys_block),
            DiskKind::Removable
        );
        assert_eq!(classify_disk_kind("/dev/dm-0", sys_block), DiskKind::Hdd);
        assert_eq!(
            classify_disk_kind("/dev/sdz9", sys_block),
            DiskKind::Unknown
        );
    }

    #[test]
    fn evaluates_posix_prefix_support_and_space_warnings() {
        assert!(supports_linux_prefixes("ext4"));
        assert!(supports_linux_prefixes("BTRFS"));
        assert!(supports_linux_prefixes("xfs"));
        assert!(!supports_linux_prefixes("ntfs3"));
        assert!(!supports_linux_prefixes("ntfs"));
        assert!(!supports_linux_prefixes("exfat"));
        assert!(!supports_linux_prefixes("vfat"));
        assert!(!supports_linux_prefixes("fuseblk"));

        let (pct_ok, warn_ok) = compute_space_metrics(500 * GIB, 250 * GIB);
        assert_eq!(pct_ok, 50.0);
        assert!(!warn_ok);

        let (pct_high, warn_high) = compute_space_metrics(100 * GIB, 5 * GIB);
        assert_eq!(pct_high, 95.0);
        assert!(warn_high);

        // 500 GiB com apenas 8 GiB livres -> usado ~98.4% e < 10 GiB
        let (_, warn_free) = compute_space_metrics(1000 * GIB, 8 * GIB);
        assert!(warn_free);
    }

    #[test]
    fn parses_steam_library_folders_vdf() {
        let vdf = r#"
"libraryfolders"
{
    "0"
    {
        "path"		"/home/user/.local/share/Steam"
    }
    "1"
    {
        "path"		"/home/user/hd500/SteamLibrary"
    }
}
"#;
        let paths = parse_steam_library_folders_vdf(vdf);
        assert_eq!(
            paths,
            vec![
                "/home/user/.local/share/Steam",
                "/home/user/hd500/SteamLibrary"
            ]
        );
    }

    #[test]
    fn host_list_system_disks_excludes_pseudo_filesystems() {
        let disks = list_system_disks();
        for disk in &disks {
            assert!(!matches!(
                disk.filesystem.as_str(),
                "proc" | "sysfs" | "tmpfs" | "squashfs" | "overlay"
            ));
        }
    }

    #[test]
    fn resolves_suggested_writable_home_path_for_readonly_mounts() {
        let tmp = tempfile::tempdir().unwrap();
        let fake_home_mp = tmp.path().join("home");
        let fake_user_home = fake_home_mp.join("user");
        fs::create_dir_all(&fake_user_home).unwrap();

        let root_mp = tmp.path().to_string_lossy().into_owned();
        let home_mp = fake_home_mp.to_string_lossy().into_owned();

        // /home separado: /home resolve para $HOME, / NÃO resolve.
        let split_mounts = vec![
            MountEntry {
                device: "/dev/nvme0n1p2".into(),
                mount_point: root_mp.clone(),
                filesystem: "ext4".into(),
                options: "rw".into(),
            },
            MountEntry {
                device: "/dev/nvme0n1p3".into(),
                mount_point: home_mp.clone(),
                filesystem: "ext4".into(),
                options: "rw".into(),
            },
        ];
        assert_eq!(
            resolve_suggested_writable_path(&home_mp, &split_mounts, Some(&fake_user_home)),
            Some(fake_user_home.to_string_lossy().into_owned())
        );
        assert_eq!(
            resolve_suggested_writable_path(&root_mp, &split_mounts, Some(&fake_user_home)),
            None
        );

        // Sem /home separado: / resolve para $HOME.
        let single_mount = vec![MountEntry {
            device: "/dev/nvme0n1p2".into(),
            mount_point: root_mp.clone(),
            filesystem: "ext4".into(),
            options: "rw".into(),
        }];
        assert_eq!(
            resolve_suggested_writable_path(&root_mp, &single_mount, Some(&fake_user_home)),
            Some(fake_user_home.to_string_lossy().into_owned())
        );
    }
}
