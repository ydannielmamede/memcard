from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
import re

from saves.models import SaveVersion

CORE_PLATFORM_MAP: dict[str, str] = {
    # Nintendo
    "snes9x": "SNES",
    "bsnes": "SNES",
    "mesen-s": "SNES",
    "gpsp": "GBA",
    "mgba": "GBA",
    "vba-m": "GBA",
    "vba next": "GBA",
    "gambatte": "GB / GBC",
    "sameboy": "GB / GBC",
    "gearboy": "GB / GBC",
    "mupen64plus-next": "N64",
    "parallel n64": "N64",
    "melonds": "NDS",
    "melonds ds": "NDS",
    "desmume": "NDS",
    "drastic": "NDS",
    "drastic-legacy": "NDS",
    "nestopia": "NES",
    "fceumm": "NES",
    "mesen": "NES",
    "dolphin": "GameCube / Wii",
    "citra": "3DS",
    "azahar": "3DS",
    "jksv": "Nintendo Switch",
    # Sega
    "genesis plus gx": "Mega Drive",
    "picodrive": "Mega Drive",
    "blastem": "Mega Drive",
    "yabasanshiro": "Saturn",
    "yabasanshiro-ext": "Saturn",
    "beetle saturn": "Saturn",
    "kronos": "Saturn",
    "flycast": "Dreamcast",
    # Sony
    "pcsx rearmed": "PS1",
    "beetle psx": "PS1",
    "beetle psx hw": "PS1",
    "swanstation": "PS1",
    "duckstation": "PS1",
    "pcsx2": "PS2",
    "lrps2": "PS2",
    "ppsspp": "PSP",
    "ppsspp-ext": "PSP",
    # Others
    "fbneo": "Arcade",
    "mame": "Arcade",
    "openbor-ext": "OpenBOR",
    "pico-8": "PICO-8",
    "pico8": "PICO-8",
    "ludusavi": "PC",
}

IGNORED_EXTENSIONS: set[str] = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".ico",
    ".tmp",
    ".part",
    ".lock",
    ".log",
    ".txt",
    ".md",
    ".ini",
    ".cfg",
    ".lpl",
    ".lrtl",
    ".slangp",
    ".slang",
    ".glslp",
    ".glsl",
    ".cgp",
    ".cg",
    ".params",
    ".rmp",
    ".opt",
    ".cht",
}

RETROARCH_IGNORED_SUBDIRS: set[str] = {
    "assets",
    "autoconfig",
    "cheats",
    "config",
    "cores",
    "database",
    "downloads",
    "filters",
    "info",
    "logs",
    "overlays",
    "playlists",
    "records",
    "remaps",
    "screenshots",
    "shaders",
    "system",
    "thumbnails",
}

IGNORED_FILENAMES: set[str] = {
    ".ds_store",
    "thumbs.db",
    ".gitkeep",
    "icon.sys",
    "_pcsx2_superblock",
    "_pcsx2_index",
    "manifest.json",
    "manifest.server",
    "manifest.local",
    "systeminfo.state.auto",
}

STATE_EXT_RE = re.compile(r"\.state(?:\d+|\.auto)?$", re.IGNORECASE)
SYNC_CONFLICT_RE = re.compile(
    r"^(?P<base>.+?)\.sync-conflict-\d{8}-\d{6}-[A-Z0-9]+(?P<ext>\.[^.]+)$",
    re.IGNORECASE,
)
DELETED_TS_RE = re.compile(
    r"^(?P<base>.+?)\.(?:\d{8}[-_]\d{6}|\d{10,14})(?P<ext>\.[^.]+)$"
)
DRASTIC_SLOT_RE = re.compile(r"_\d+$")
PARENS_TAG_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
MULTI_SPACE_RE = re.compile(r"\s+")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class ParsedSavePath:
    relative_path: str
    game_name: str
    canonical_key: str
    platform: str
    core: str
    kind: str
    is_deleted_copy: bool = False
    is_sync_conflict: bool = False
    is_state_like: bool = False
    origin_path: str = ""
    device_hint: str = ""


def infer_platform(core: str, fallback: str = "Outro") -> str:
    if not core:
        return fallback
    mapped = CORE_PLATFORM_MAP.get(core.strip().lower())
    if mapped:
        return mapped
    lowered = core.strip().lower()
    for key, value in CORE_PLATFORM_MAP.items():
        if key in lowered:
            return value
    return fallback


def is_ignored_file(rel_posix: str) -> bool:
    norm = rel_posix.replace("\\", "/").lstrip("/")
    path = PurePosixPath(norm)
    parts_lower = tuple(part.lower() for part in path.parts)
    name_lower = path.name.lower()
    if not name_lower or name_lower.startswith("."):
        return True
    if name_lower in IGNORED_FILENAMES:
        return True
    if any(part.startswith(".") for part in path.parts):
        return True
    if path.suffix.lower() in IGNORED_EXTENSIONS:
        return True
    # Non-save RetroArch directories (config, shaders, remaps, playlists, thumbnails, system, etc.)
    if len(parts_lower) >= 3 and parts_lower[0] == "retroarch":
        if parts_lower[1] in RETROARCH_IGNORED_SUBDIRS:
            return True
        if (
            len(parts_lower) >= 4
            and parts_lower[1] == "deleted"
            and parts_lower[2] in RETROARCH_IGNORED_SUBDIRS
        ):
            return True
    # RetroArch cloud sync internal metadata files (including backups / conflict / deleted copies)
    if name_lower.startswith((".retroarch", "manifest.server.", "manifest.local.")) or (
        name_lower == "retroarch-cloud-sync.json"
    ):
        return True
    for pattern in (SYNC_CONFLICT_RE, DELETED_TS_RE):
        match = pattern.match(name_lower)
        if match and f"{match.group('base')}{match.group('ext')}" in IGNORED_FILENAMES:
            return True
    return False


def clean_game_name(raw_filename: str, *, strip_drastic_slot: bool = False) -> str:
    stem = raw_filename
    # Strip sync-conflict suffix first
    m_sync = SYNC_CONFLICT_RE.match(stem)
    if m_sync:
        stem = f"{m_sync.group('base')}{m_sync.group('ext')}"

    # Strip .state.auto / .state1 / .state
    if STATE_EXT_RE.search(stem):
        stem = STATE_EXT_RE.sub("", stem)
    else:
        # Strip standard single extension (.srm, .sav, .dsv, .dss, .rtc, .zip, .ps2)
        p = PurePosixPath(stem)
        if p.suffix and len(p.suffix) <= 6:
            stem = p.stem

    if strip_drastic_slot:
        stem = DRASTIC_SLOT_RE.sub("", stem)

    # Remove No-Intro / Redump / translation tags like (USA), (Rev 1), (BR), [!]
    cleaned = PARENS_TAG_RE.sub("", stem)
    cleaned = cleaned.replace("_", " ").strip(" -.")
    cleaned = MULTI_SPACE_RE.sub(" ", cleaned).strip()

    if not cleaned:
        cleaned = stem.strip() or raw_filename

    return cleaned


def search_query_name(game_name: str) -> str:
    """Normaliza nomes tipo 'Legend of Zelda, The - ...' para buscas de capa."""
    # Move ', The' to front of title segment before ' - '
    if " - " in game_name:
        head, tail = game_name.split(" - ", 1)
        if head.lower().endswith(", the"):
            head = "The " + head[:-5]
        return f"{head} - {tail}"
    if game_name.lower().endswith(", the"):
        return "The " + game_name[:-5]
    return game_name


def make_canonical_key(game_name: str) -> str:
    normalized = search_query_name(game_name).lower()
    key = NON_ALNUM_RE.sub("-", normalized).strip("-")
    return key or "unknown-game"


def _detect_state_filename(filename: str) -> bool:
    lower = filename.lower()
    return bool(STATE_EXT_RE.search(lower)) or lower.endswith(".dss")


def _extract_sync_conflict_origin(rel_posix: str) -> tuple[bool, str]:
    path = PurePosixPath(rel_posix)
    m = SYNC_CONFLICT_RE.match(path.name)
    if not m:
        return False, ""
    orig_name = f"{m.group('base')}{m.group('ext')}"
    origin = str(path.parent / orig_name) if str(path.parent) != "." else orig_name
    return True, origin


def parse_save_path(rel_posix: str) -> ParsedSavePath | None:
    """Classifica um caminho relativo dentro de SAVES_ROOT.

    Suporta tanto o layout oficial do plano (`/srv/saves/{retroarch,jksv,pc,standalone}`)
    quanto backups locais do RetroArch/muOS (`file/`, `state/`, `drastic/`, `memcards/`, `pico8/`).
    """
    norm = rel_posix.replace("\\", "/").lstrip("/")
    if not norm or is_ignored_file(norm):
        return None

    parts = PurePosixPath(norm).parts
    if not parts:
        return None

    top = parts[0].lower()
    filename = parts[-1]
    is_sync_conflict, sync_origin = _extract_sync_conflict_origin(norm)

    # 1. Plan layout: retroarch/...
    if top == "retroarch" and len(parts) >= 2:
        sub = parts[1].lower()
        if sub == "deleted":
            # retroarch/deleted/saves/<core>/<file> or retroarch/deleted/<core>/<file>
            inner_parts = parts[2:]
            inner_rel = "/".join(inner_parts)
            # Reconstruct origin path under retroarch/
            origin_parts = list(inner_parts)
            if origin_parts:
                m_ts = DELETED_TS_RE.match(origin_parts[-1])
                if m_ts:
                    origin_parts[-1] = f"{m_ts.group('base')}{m_ts.group('ext')}"
            origin_path = f"retroarch/{'/'.join(origin_parts)}" if origin_parts else ""

            is_state_like = (
                (len(inner_parts) >= 1 and inner_parts[0].lower() in {"states", "state"})
                or _detect_state_filename(filename)
            )
            core = ""
            if len(inner_parts) >= 3 and inner_parts[0].lower() in {"saves", "states", "file", "state"}:
                core = inner_parts[1]
            elif len(inner_parts) >= 2:
                core = inner_parts[0]
            game_name = clean_game_name(origin_parts[-1] if origin_parts else filename)
            platform = infer_platform(core, fallback="RetroArch")
            return ParsedSavePath(
                relative_path=norm,
                game_name=game_name,
                canonical_key=make_canonical_key(game_name),
                platform=platform,
                core=core,
                kind=SaveVersion.Kind.DELETED,
                is_deleted_copy=True,
                is_sync_conflict=is_sync_conflict,
                is_state_like=is_state_like,
                origin_path=origin_path,
            )

        if sub in {"saves", "file"}:
            core = parts[2] if len(parts) >= 4 else ""
            game_name = clean_game_name(filename)
            platform = infer_platform(core, fallback="RetroArch")
            return ParsedSavePath(
                relative_path=norm,
                game_name=game_name,
                canonical_key=make_canonical_key(game_name),
                platform=platform,
                core=core,
                kind=SaveVersion.Kind.SRM,
                is_deleted_copy=is_sync_conflict,
                is_sync_conflict=is_sync_conflict,
                is_state_like=False,
                origin_path=sync_origin,
            )

        if sub in {"states", "state"}:
            core = parts[2] if len(parts) >= 4 else ""
            game_name = clean_game_name(filename)
            platform = infer_platform(core, fallback="RetroArch")
            return ParsedSavePath(
                relative_path=norm,
                game_name=game_name,
                canonical_key=make_canonical_key(game_name),
                platform=platform,
                core=core,
                kind=SaveVersion.Kind.STATE,
                is_deleted_copy=is_sync_conflict,
                is_sync_conflict=is_sync_conflict,
                is_state_like=True,
                origin_path=sync_origin,
            )

        # Fallback inside retroarch/
        core = parts[1] if len(parts) >= 3 else ""
        is_state_like = _detect_state_filename(filename)
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform=infer_platform(core, fallback="RetroArch"),
            core=core,
            kind=SaveVersion.Kind.STATE if is_state_like else SaveVersion.Kind.SRM,
            is_deleted_copy=is_sync_conflict,
            is_sync_conflict=is_sync_conflict,
            is_state_like=is_state_like,
            origin_path=sync_origin,
        )

    # 2. Plan layout: jksv/<game>/<backup>
    if top == "jksv":
        raw_game = parts[1] if len(parts) >= 3 else filename
        game_name = clean_game_name(raw_game)
        fname_lower = filename.lower()
        device_hint = (
            "pc"
            if fname_lower.startswith(("pc - ", "pc-", "pc_"))
            else "switch"
        )
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="Nintendo Switch",
            core="JKSV",
            kind=SaveVersion.Kind.JKSV,
            device_hint=device_hint,
        )

    # 3. Plan layout: pc/<game>/... (Ludusavi)
    if top == "pc":
        raw_game = parts[1] if len(parts) >= 3 else filename
        game_name = clean_game_name(raw_game)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="PC",
            core="Ludusavi",
            kind=SaveVersion.Kind.PC,
            device_hint="pc",
        )

    # 4. Plan layout: standalone/<emulator>/...
    if top == "standalone":
        emu = parts[1] if len(parts) >= 3 else "Standalone"
        # Detect switch-retroarch plan B backup
        if emu.lower() == "switch-retroarch":
            device_hint = "switch"
        else:
            device_hint = ""
        is_state_like = _detect_state_filename(filename) or "state" in norm.lower()
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform=infer_platform(emu, fallback=emu),
            core=emu,
            kind=SaveVersion.Kind.STATE if is_state_like else SaveVersion.Kind.STANDALONE,
            is_deleted_copy=is_sync_conflict,
            is_sync_conflict=is_sync_conflict,
            is_state_like=is_state_like,
            origin_path=sync_origin,
            device_hint=device_hint,
        )

    # 5. Local muOS / RetroArch dump layout: file/<core>/<file>
    if top in {"file", "saves"}:
        core = parts[1] if len(parts) >= 3 else ""
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform=infer_platform(core, fallback="RetroArch"),
            core=core,
            kind=SaveVersion.Kind.SRM,
            is_deleted_copy=is_sync_conflict,
            is_sync_conflict=is_sync_conflict,
            is_state_like=False,
            origin_path=sync_origin,
        )

    # 6. Local muOS / RetroArch state layout: state/<core>/<file> or state/<file>
    if top in {"state", "states"}:
        core = parts[1] if len(parts) >= 3 else ""
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform=infer_platform(core, fallback="RetroArch"),
            core=core,
            kind=SaveVersion.Kind.STATE,
            is_deleted_copy=is_sync_conflict,
            is_sync_conflict=is_sync_conflict,
            is_state_like=True,
            origin_path=sync_origin,
        )

    # 7. DraStic DS emulator layout: drastic/backup/<file>.dsv, drastic/savestates/<file>_0.dss
    if top in {"drastic", "drastic-legacy"}:
        is_state = (len(parts) >= 2 and parts[1].lower() == "savestates") or filename.lower().endswith(".dss")
        game_name = clean_game_name(filename, strip_drastic_slot=is_state)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="NDS",
            core="DraStic",
            kind=SaveVersion.Kind.STATE if is_state else SaveVersion.Kind.SRM,
            is_deleted_copy=is_sync_conflict,
            is_sync_conflict=is_sync_conflict,
            is_state_like=is_state,
            origin_path=sync_origin,
        )

    # 8. PCSX2 memory cards: memcards/Mcd001.ps2 or memcards/ps2-saves.ps2/<slot>/<save>
    if top == "memcards":
        if len(parts) >= 4:
            game_name = clean_game_name(parts[2])
        else:
            game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="PS2",
            core="PCSX2",
            kind=SaveVersion.Kind.SRM,
        )

    # 9. PICO-8 or generic standalone folders (game/<emu>/...)
    if top == "pico8":
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="PICO-8",
            core="PICO-8",
            kind=SaveVersion.Kind.STANDALONE,
        )

    if top == "game":
        emu = parts[1] if len(parts) >= 3 else "Standalone"
        game_name = clean_game_name(filename)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform=infer_platform(emu, fallback=emu),
            core=emu,
            kind=SaveVersion.Kind.STANDALONE,
        )

    # Generic fallback
    is_state_like = _detect_state_filename(filename)
    game_name = clean_game_name(filename)
    return ParsedSavePath(
        relative_path=norm,
        game_name=game_name,
        canonical_key=make_canonical_key(game_name),
        platform="Outro",
        core="",
        kind=SaveVersion.Kind.STATE if is_state_like else SaveVersion.Kind.OTHER,
        is_deleted_copy=is_sync_conflict,
        is_sync_conflict=is_sync_conflict,
        is_state_like=is_state_like,
        origin_path=sync_origin,
    )
