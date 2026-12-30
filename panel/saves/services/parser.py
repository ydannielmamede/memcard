from __future__ import annotations

import fnmatch
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import PurePosixPath

from django.db import OperationalError, ProgrammingError

from saves.models import SaveVersion
from saves.services.runtime_settings import get_setting
from saves.services.serials import resolve_serial_title

_CACHED_IGNORE_PATTERNS: ContextVar[tuple[str, ...] | None] = ContextVar(
    "_CACHED_IGNORE_PATTERNS", default=None
)


@contextmanager
def use_cached_ignore_patterns(patterns: list[str] | tuple[str, ...]):
    token = _CACHED_IGNORE_PATTERNS.set(tuple(patterns))
    try:
        yield
    finally:
        _CACHED_IGNORE_PATTERNS.reset(token)

CORE_PLATFORM_MAP: dict[str, str] = {
    # Nintendo
    "snes9x": "SNES",
    "snes9x2010": "SNES",
    "snes9x2005": "SNES",
    "bsnes": "SNES",
    "bsnes-hd": "SNES",
    "mesen-s": "SNES",
    "gpsp": "GBA",
    "mgba": "GBA",
    "mgba-ext": "GBA",
    "vba-m": "GBA",
    "vba next": "GBA",
    "gambatte": "GB / GBC",
    "sameboy": "GB / GBC",
    "gearboy": "GB / GBC",
    "mupen64plus-next": "N64",
    "parallel n64": "N64",
    "melonds": "NDS",
    "melonds ds": "NDS",
    "melonds-ext": "NDS",
    "desmume": "NDS",
    "desmume2015": "NDS",
    "drastic": "NDS",
    "drastic-legacy": "NDS",
    "nestopia": "NES",
    "fceumm": "NES",
    "mesen": "NES",
    "dolphin": "GameCube / Wii",
    "dolphin-ext": "GameCube / Wii",
    "cemu": "Wii U",
    "citra": "3DS",
    "azahar": "3DS",
    "lime3ds": "3DS",
    "mandarine": "3DS",
    "jksv": "Nintendo Switch",
    "ryujinx": "Nintendo Switch",
    "yuzu": "Nintendo Switch",
    "eden": "Nintendo Switch",
    "sudachi": "Nintendo Switch",
    "citron": "Nintendo Switch",
    "suyu": "Nintendo Switch",
    "switch-retroarch": "Nintendo Switch",
    "beetle vb": "Virtual Boy",
    "pokemini": "Pokemon Mini",
    # Sega
    "genesis plus gx": "Mega Drive",
    "picodrive": "Mega Drive",
    "blastem": "Mega Drive",
    "sms plus gx": "Master System",
    "gearsystem": "Master System",
    "yabasanshiro": "Saturn",
    "yabasanshiro-ext": "Saturn",
    "beetle saturn": "Saturn",
    "mednafen saturn": "Saturn",
    "kronos": "Saturn",
    "flycast": "Dreamcast",
    "redream": "Dreamcast",
    "reicast": "Dreamcast",
    # Sony
    "pcsx rearmed": "PS1",
    "beetle psx": "PS1",
    "beetle psx hw": "PS1",
    "mednafen psx": "PS1",
    "mednafen psx hw": "PS1",
    "swanstation": "PS1",
    "duckstation": "PS1",
    "duckstation-ext": "PS1",
    "pcsx2": "PS2",
    "pcsx2-ext": "PS2",
    "pcsx2-qt": "PS2",
    "lrps2": "PS2",
    "aethersx2": "PS2",
    "nethersx2": "PS2",
    "play!": "PS2",
    "rpcs3": "PS3",
    "ppsspp": "PSP",
    "ppsspp-ext": "PSP",
    "ppsspp-standalone": "PSP",
    "vita3k": "PS Vita",
    # Microsoft
    "xemu": "Xbox",
    "xenia": "Xbox 360",
    # Others
    "fbneo": "Arcade",
    "finalburn neo": "Arcade",
    "mame": "Arcade",
    "beetle pce": "PC Engine",
    "beetle pce fast": "PC Engine",
    "mednafen pce": "PC Engine",
    "beetle ngp": "Neo Geo Pocket",
    "beetle wswan": "WonderSwan",
    "stella": "Atari 2600",
    "prosystem": "Atari 7800",
    "atari800": "Atari 800",
    "hatari": "Atari ST",
    "puae": "Amiga",
    "p-uae": "Amiga",
    "vice": "Commodore 64",
    "dosbox": "DOS",
    "dosbox-pure": "DOS",
    "scummvm": "ScummVM",
    "easyrpg": "RPG Maker",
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
    ".cache",
    ".dmp",
    ".core",
    ".crash",
    ".stackdump",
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
    "cache",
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

PC_IGNORED_SUBDIRS: set[str] = {
    "cache",
    "cachedshaders",
}

LUDUSAVI_HIDDEN_DIRS: frozenset[str] = frozenset({".local", ".wine"})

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
    lowered = core.strip().lower()
    # Normaliza sufixos comuns de cores libretro (ex: snes9x_libretro.so -> snes9x)
    for ext in (".so", ".dll", ".dylib"):
        if lowered.endswith(ext):
            lowered = lowered[: -len(ext)]
    if lowered.endswith("_libretro"):
        lowered = lowered[: -len("_libretro")]
    lowered_spaced = lowered.replace("_", " ")

    for candidate in (lowered, lowered_spaced):
        mapped = CORE_PLATFORM_MAP.get(candidate)
        if mapped:
            return mapped
    for key, value in CORE_PLATFORM_MAP.items():
        if key in lowered or key in lowered_spaced:
            return value
    return fallback


def get_custom_ignore_patterns() -> list[str]:
    """Retorna padrões extras de exclusão (.env EXTRA_IGNORED_PATTERNS + IgnoreRule ativas no banco)."""
    cached = _CACHED_IGNORE_PATTERNS.get()
    if cached is not None:
        return list(cached)
    patterns: list[str] = list(get_setting("EXTRA_IGNORED_PATTERNS", []) or [])
    try:
        from saves.models import IgnoreRule

        db_patterns = list(
            IgnoreRule.objects.filter(enabled=True).values_list("pattern", flat=True)
        )
        patterns.extend(db_patterns)
    except (OperationalError, ProgrammingError):
        pass
    return [p.strip() for p in patterns if p and p.strip()]


def _matches_custom_pattern(norm_lower: str, name_lower: str, suffix_lower: str, pattern: str) -> bool:
    pat = pattern.strip().replace("\\", "/").lstrip("/").lower()
    if not pat:
        return False
    # Extensão simples (ex: ".bsv")
    if pat.startswith(".") and "/" not in pat and "*" not in pat and "?" not in pat:
        return suffix_lower == pat
    # Prefixo de diretório (ex: "retroarch/custom/" ou "custom/")
    if pat.endswith("/"):
        return norm_lower.startswith(pat) or f"/{pat}" in f"/{norm_lower}"
    # Glob ou correspondência exata no caminho relativo ou nome do arquivo
    return fnmatch.fnmatch(norm_lower, pat) or fnmatch.fnmatch(name_lower, pat)


def is_ignored_file(
    rel_posix: str,
    *,
    extra_patterns: list[str] | tuple[str, ...] | None = None,
) -> bool:
    norm = rel_posix.replace("\\", "/").lstrip("/")
    path = PurePosixPath(norm)
    parts_lower = tuple(part.lower() for part in path.parts)
    name_lower = path.name.lower()
    suffix_lower = path.suffix.lower()
    norm_lower = norm.lower()
    if not name_lower or name_lower.startswith("."):
        return True
    if name_lower in IGNORED_FILENAMES:
        return True
    if any(part.startswith(".") for part in path.parts):
        is_ludusavi_hidden_path = (
            len(parts_lower) >= 4
            and parts_lower[0] == "pc"
            and not parts_lower[1].startswith(".")
            and all(
                part in LUDUSAVI_HIDDEN_DIRS
                for part in parts_lower[2:-1]
                if part.startswith(".")
            )
        )
        if not is_ludusavi_hidden_path:
            return True
    if suffix_lower in IGNORED_EXTENSIONS:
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
    if len(parts_lower) >= 3 and parts_lower[0] == "pc":
        if name_lower == "mapping.yaml":
            return True
        if len(parts_lower) >= 4 and any(
            part in PC_IGNORED_SUBDIRS for part in parts_lower[2:-1]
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

    custom_patterns = (
        list(extra_patterns)
        if extra_patterns is not None
        else get_custom_ignore_patterns()
    )
    for pat in custom_patterns:
        if _matches_custom_pattern(norm_lower, name_lower, suffix_lower, pat):
            return True
    return False


def clean_game_name(raw_filename: str, *, strip_drastic_slot: bool = False) -> str:
    _, serial_title = resolve_serial_title(raw_filename)
    if serial_title:
        return serial_title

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


_PC_RELEASE_DOMAINS = (
    "steamrip.com",
    "steamunlocked.net",
    "steamgg.net",
    "ankergames.net",
    "ovagames.com",
    "igggames.com",
    "igg-games.com",
    "gog-games.to",
    "gog-games.com",
    "online-fix.me",
    "fitgirl-repacks.site",
    "dodi-repacks.site",
    "cs.rin.ru",
    "elamigos.site",
    "skidrowreloaded.com",
)
_PC_GENERIC_TLDS = frozenset(
    {"com", "net", "org", "to", "site", "me", "ru", "gg", "cc", "xyz", "info", "world", "blog"}
)
_PC_TRUNCATE_TOKENS = frozenset(
    {
        "steamrip",
        "fitgirl",
        "dodi",
        "elamigos",
        "steamunlocked",
        "steamgg",
        "ankergames",
        "ovagames",
        "igggames",
        "goggames",
        "onlinefix",
        "skidrowreloaded",
        "insaneramzes",
        "xatab",
        "chovka",
        "repack",
        "repacks",
        "preinstalled",
        "cracked",
        "tenoke",
        "codex",
        "hoodlum",
        "razor1911",
        "skidrow",
        "cpy",
        "p2p",
        "dix18",
        "tinyiso",
        "kaos",
        "0xdeadcode",
    }
)
_PC_TRUNCATE_PAIRS = frozenset(
    {
        ("online", "fix"),
        ("gog", "games"),
        ("pre", "installed"),
        ("all", "dlc"),
        ("all", "dlcs"),
        ("incl", "dlc"),
        ("incl", "dlcs"),
        ("by", "fitgirl"),
        ("by", "dodi"),
        ("by", "xatab"),
        ("by", "elamigos"),
        ("by", "chovka"),
        ("by", "kaos"),
    }
)
_PC_TRAILING_TECH_TOKENS = frozenset(
    {
        "setup",
        "install",
        "installer",
        "portable",
        "gog",
        "win64",
        "win32",
        "x64",
        "x86",
        "linux",
        "macos",
        "osx",
        "arm64",
        "rune",
        "plaza",
        "reloaded",
        "flt",
        "empress",
        "goldberg",
        "build",
        "update",
        "hotfix",
        "patch",
    }
)


def _clean_pc_release_name(raw_name: str) -> str:
    """Remove domínios e tags de release/repack de nomes de jogos de PC (não afeta ROMs retrô)."""
    original = (raw_name or "").strip()
    if not original:
        return original
    name = original
    seps = "-_. \t"
    while True:
        name = name.rstrip()
        low = name.lower()
        stripped = False
        for domain in _PC_RELEASE_DOMAINS:
            for cand in (f"www.{domain}", domain):
                if low.endswith(cand):
                    plen = len(low) - len(cand)
                    prefix = name[:plen]
                    if plen > 0 and prefix[-1] in seps:
                        clean_prefix = prefix.rstrip(seps).strip()
                        if clean_prefix:
                            name = clean_prefix
                            stripped = True
                            break
            if stripped:
                break
        if stripped:
            continue
        dot_pos = low.rfind(".")
        if dot_pos > 0 and low[dot_pos + 1 :] in _PC_GENERIC_TLDS:
            before = low[:dot_pos]
            sep_idx = max((before.rfind(s) for s in seps), default=-1)
            host = before[sep_idx + 1 :]
            if sep_idx > 0 and host and re.fullmatch(r"[a-z0-9-]+", host) and before[sep_idx] in seps:
                clean_prefix = name[:sep_idx].rstrip(seps).strip()
                if clean_prefix:
                    name = clean_prefix
                    stripped = True
        if not stripped:
            break

    raw_tokens = re.sub(r"[._-]+", " ", name).split()
    tokens: list[str] = []
    for idx, tok in enumerate(raw_tokens):
        low = tok.lower()
        if tokens:
            if (low.startswith("v") and len(low) > 1 and low[1].isdigit()) or (
                low.startswith("multi") and len(low) > 5 and low[5:].isdigit()
            ):
                break
            if low == "build" and idx + 1 < len(raw_tokens) and raw_tokens[idx + 1][:1].isdigit():
                break
            if low in _PC_TRUNCATE_TOKENS:
                break
            if idx + 1 < len(raw_tokens) and (low, raw_tokens[idx + 1].lower()) in _PC_TRUNCATE_PAIRS:
                break
        tokens.append(tok)
    while len(tokens) > 1 and tokens[-1].lower() in _PC_TRAILING_TECH_TOKENS:
        tokens.pop()
    return " ".join(tokens).strip() or original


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


def parse_save_path(
    rel_posix: str,
    *,
    extra_ignore_patterns: list[str] | tuple[str, ...] | None = None,
) -> ParsedSavePath | None:
    """Classifica um caminho relativo dentro de SAVES_ROOT.

    Suporta tanto o layout oficial do plano (`/srv/saves/{retroarch,jksv,pc,standalone}`)
    quanto backups locais do RetroArch/muOS (`file/`, `state/`, `drastic/`, `memcards/`, `pico8/`).
    """
    norm = rel_posix.replace("\\", "/").lstrip("/")
    if not norm or is_ignored_file(norm, extra_patterns=extra_ignore_patterns):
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
        if fname_lower.startswith(("pc - ", "pc-", "pc_")):
            device_hint = "pc"
        elif fname_lower.startswith(("android - ", "android-", "android_")):
            device_hint = "android"
        else:
            device_hint = "switch"
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="Nintendo Switch",
            core="JKSV",
            kind=SaveVersion.Kind.JKSV,
            device_hint=device_hint,
        )

    # 3. PC Ludusavi: apenas ZIPs versionados são saves ativos.
    # Arquivos soltos antigos podem existir temporariamente durante migração, mas
    # não devem virar dezenas de versões individuais no painel. A migração explícita
    # empacota a pasta e limpa esses arquivos antigos após validação.
    if top == "pc":
        parts_lower = tuple(part.lower() for part in parts)
        suffix_lower = filename.lower().rsplit(".", 1)[-1].lower() if "." in filename else ""
        suffix_lower = f".{suffix_lower}" if suffix_lower else ""
        if ".memcard-conflicts" in parts_lower:
            return None
        if suffix_lower != ".zip":
            return None
        raw_game = parts[1] if len(parts) >= 3 else filename
        game_name = _clean_pc_release_name(clean_game_name(_clean_pc_release_name(raw_game)))
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="PC",
            core="Ludusavi",
            kind=SaveVersion.Kind.PC,
            device_hint="android" if filename.lower().startswith("android - ") else "pc",
        )

    # 3b. Android Nativo: apenas ZIPs versionados fora de .memcard-conflicts.
    if top == "android":
        parts_lower = tuple(part.lower() for part in parts)
        suffix_lower = filename.lower().rsplit(".", 1)[-1].lower() if "." in filename else ""
        suffix_lower = f".{suffix_lower}" if suffix_lower else ""
        if ".memcard-conflicts" in parts_lower:
            return None
        if suffix_lower != ".zip":
            return None
        raw_game = parts[1] if len(parts) >= 3 else filename
        game_name = clean_game_name(raw_game)
        return ParsedSavePath(
            relative_path=norm,
            game_name=game_name,
            canonical_key=make_canonical_key(game_name),
            platform="Android",
            core="Android",
            kind=SaveVersion.Kind.ANDROID,
            device_hint="android",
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
