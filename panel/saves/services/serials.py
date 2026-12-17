from __future__ import annotations

import csv
import io
import json
import logging
import re
import struct
import zipfile
from pathlib import Path

from django.conf import settings
from django.db import OperationalError, ProgrammingError, transaction

logger = logging.getLogger(__name__)

# PS1 / PS2 serials (including PCSX2 memory card prefixes like BASLUS-20624Save1, BESLES-50330, BISLPM-65000)
PS_SERIAL_RE = re.compile(
    r"(?:B[AEIJK])?(?P<prefix>S[LC][UEPK][SM]|SLKA|SCKA|P[BC]PX)[-_]?(?P<num>\d{3})\.?(?P<num2>\d{2})",
    re.IGNORECASE,
)

# PSP serials (e.g. ULUS10336DATA00, ULES-00125, UCUS-98653, NPJH-50045)
PSP_SERIAL_RE = re.compile(
    r"(?P<prefix>U[LC][UEJK][SM]|NP[UEJK][HG])[-_]?(?P<num>\d{5})",
    re.IGNORECASE,
)

# Nintendo Switch 16-hex Title IDs (e.g. 0100000000010000)
SWITCH_TID_RE = re.compile(r"\b(?P<tid>0100[0-9A-F]{12})\b", re.IGNORECASE)

# Nintendo 3DS 16-hex Title IDs (e.g. 0004000000055D00)
N3DS_TID_RE = re.compile(r"\b(?P<tid>00040000[0-9A-F]{8})\b", re.IGNORECASE)

# GameCube / Wii 6-character GameTDB IDs (e.g. GALE01, RMGE01, SOUE01, RSBE01)
GC_WII_ID_RE = re.compile(
    r"\b(?P<gid>[GRSDWZ][A-Z0-9]{2}[EJPKDFIS][A-Z0-9]{2})\b"
)

NX_META_HEADER_STRUCT = struct.Struct("<4sBQ")

BUILTIN_SERIAL_MAP: dict[str, str] = {
    # PS2 (NTSC-U / PAL / NTSC-J)
    "SLUS-20624": "The Simpsons: Hit & Run",
    "SLES-51897": "The Simpsons: Hit & Run",
    "SLUS-20649": "Crash Nitro Kart",
    "SLES-51511": "Crash Nitro Kart",
    "SCUS-97399": "God of War",
    "SCES-53133": "God of War",
    "SCUS-97481": "God of War II",
    "SCES-54206": "God of War II",
    "SCUS-97472": "Shadow of the Colossus",
    "SCES-53326": "Shadow of the Colossus",
    "SLUS-20312": "Final Fantasy X",
    "SLES-50490": "Final Fantasy X",
    "SLUS-20963": "Final Fantasy XII",
    "SLUS-20370": "Kingdom Hearts",
    "SLUS-21005": "Kingdom Hearts II",
    "SLUS-21621": "Persona 3 FES",
    "SLUS-21782": "Persona 4",
    "SLUS-20144": "Metal Gear Solid 2: Sons of Liberty",
    "SLUS-20915": "Metal Gear Solid 3: Snake Eater",
    "SLUS-21243": "Metal Gear Solid 3: Subsistence",
    "SLUS-20946": "Grand Theft Auto: San Andreas",
    "SLES-52541": "Grand Theft Auto: San Andreas",
    "SLUS-20552": "Grand Theft Auto: Vice City",
    "SCUS-97328": "Gran Turismo 4",
    "SCES-51719": "Gran Turismo 4",
    "SLUS-21134": "Resident Evil 4",
    "SLES-53702": "Resident Evil 4",
    "SLUS-20228": "Silent Hill 2",
    "SLUS-20622": "Silent Hill 3",
    "SLUS-21361": "Devil May Cry 3: Special Edition",
    "SLUS-21115": "Bully",
    "SLUS-21423": "Okami",
    "SLUS-20945": "Dragon Quest VIII: Journey of the Cursed King",
    "SCUS-97124": "Jak and Daxter: The Precursor Legacy",
    "SCUS-97199": "Ratchet & Clank",
    "SCUS-97198": "Sly Cooper and the Thievius Raccoonus",
    "SLUS-20751": "Need for Speed: Underground",
    "SLUS-21065": "Need for Speed: Underground 2",
    "SLUS-21267": "Need for Speed: Most Wanted",
    "SLUS-21050": "Burnout 3: Takedown",
    "SLUS-21678": "Dragon Ball Z: Budokai Tenkaichi 3",
    "SLUS-20964": "Katamari Damacy",
    "SLUS-20071": "SSX",
    "SLUS-20772": "SSX 3",
    # PS1
    "SCUS-94163": "Final Fantasy VII",
    "SLUS-00892": "Final Fantasy VIII",
    "SLUS-01251": "Final Fantasy IX",
    "SLUS-00594": "Metal Gear Solid",
    "SLUS-00067": "Castlevania: Symphony of the Night",
    "SLUS-00748": "Resident Evil 2",
    "SLUS-00923": "Resident Evil 3: Nemesis",
    "SLUS-00707": "Silent Hill",
    "SCUS-94900": "Crash Bandicoot",
    "SCUS-94154": "Crash Bandicoot 2: Cortex Strikes Back",
    "SCUS-94244": "Crash Bandicoot: Warped",
    "SCUS-94426": "Crash Team Racing",
    "SCUS-94228": "Spyro the Dragon",
    "SLUS-01041": "Chrono Cross",
    "SLUS-00664": "Xenogears",
    "SCUS-94194": "Gran Turismo",
    "SCUS-94455": "Gran Turismo 2",
    # PSP
    "ULUS-10336": "Crisis Core: Final Fantasy VII",
    "ULES-01044": "Crisis Core: Final Fantasy VII",
    "ULUS-10391": "Monster Hunter Freedom Unite",
    "UCUS-98653": "God of War: Chains of Olympus",
    "UCUS-98737": "God of War: Ghost of Sparta",
    "ULUS-10505": "Kingdom Hearts: Birth by Sleep",
    "ULUS-10512": "Persona 3 Portable",
    "ULUS-10509": "Metal Gear Solid: Peace Walker",
    "UCUS-98632": "Gran Turismo",
    "ULUS-10160": "Grand Theft Auto: Vice City Stories",
    "ULUS-10041": "Grand Theft Auto: Liberty City Stories",
    "ULUS-10297": "Final Fantasy Tactics: The War of the Lions",
    "ULUS-10566": "Final Fantasy IV: The Complete Collection",
    "UCUS-98662": "Patapon",
    "UCUS-98641": "LocoRoco",
    # Nintendo Switch Title IDs
    "0100000000010000": "Super Mario Odyssey",
    "01007EF00011E000": "The Legend of Zelda: Breath of the Wild",
    "0100F2C0115B6000": "The Legend of Zelda: Tears of the Kingdom",
    "0100152000022000": "Mario Kart 8 Deluxe",
    "01006A800016E000": "Super Smash Bros. Ultimate",
    "010093801237C000": "Metroid Dread",
    "010015100B514000": "Super Mario Bros. Wonder",
    "01006F8002326000": "Animal Crossing: New Horizons",
    "0100633007D48000": "Hollow Knight",
    "0100535012974000": "Hades",
    "010028600EBDA000": "Super Mario 3D World + Bowser's Fury",
    "0100E95004038000": "Xenoblade Chronicles 2",
    "010063B012DC6000": "Pokemon Legends: Arceus",
    "0100A3D008C5C000": "Pokemon Scarlet",
    "01008F6008C5E000": "Pokemon Violet",
    # GameCube / Wii (GameTDB)
    "GALE01": "Super Smash Bros. Melee",
    "GMSE01": "Super Mario Sunshine",
    "GZLE01": "The Legend of Zelda: The Wind Waker",
    "GZ2E01": "The Legend of Zelda: Twilight Princess",
    "GM8E01": "Metroid Prime",
    "RMGE01": "Super Mario Galaxy",
    "SB4E01": "Super Mario Galaxy 2",
    "SOUE01": "The Legend of Zelda: Skyward Sword",
    "RSBE01": "Super Smash Bros. Brawl",
    "RMCE01": "Mario Kart Wii",
    # Nintendo 3DS
    "0004000000033500": "The Legend of Zelda: Ocarina of Time 3D",
    "0004000000055D00": "Pokemon X",
    "0004000000055E00": "Pokemon Y",
    "00040000000EC300": "The Legend of Zelda: A Link Between Worlds",
    "0004000000125500": "The Legend of Zelda: Majora's Mask 3D",
    "0004000000030800": "Mario Kart 7",
    "0004000000054000": "Super Mario 3D Land",
    "0004000000086300": "Animal Crossing: New Leaf",
}

_EXTERNAL_CACHE: tuple[float | None, dict[str, str]] = (None, {})


def extract_serial(raw_text: str) -> str | None:
    """Extrai um serial/Title ID normalizado (PS1/PS2, PSP, Switch, 3DS, GC/Wii) de um nome."""
    if not raw_text:
        return None
    m_ps = PS_SERIAL_RE.search(raw_text)
    if m_ps:
        return f"{m_ps.group('prefix').upper()}-{m_ps.group('num')}{m_ps.group('num2')}"

    m_psp = PSP_SERIAL_RE.search(raw_text)
    if m_psp:
        return f"{m_psp.group('prefix').upper()}-{m_psp.group('num')}"

    m_sw = SWITCH_TID_RE.search(raw_text)
    if m_sw:
        return m_sw.group("tid").upper()

    m_3ds = N3DS_TID_RE.search(raw_text)
    if m_3ds:
        return m_3ds.group("tid").upper()

    m_gc = GC_WII_ID_RE.search(raw_text)
    if m_gc:
        return m_gc.group("gid").upper()

    return None


def extract_switch_title_id_from_nx_meta(data: bytes) -> str | None:
    """Extrai Title ID (16 hex maiúsculos) do cabeçalho binário `.nx_save_meta.bin` do JKSV."""
    if len(data) < NX_META_HEADER_STRUCT.size:
        return None
    magic, _revision, app_id = NX_META_HEADER_STRUCT.unpack_from(data, 0)
    if magic != b"JKSV" or app_id == 0:
        return None
    return f"{app_id:016X}"


def extract_switch_title_id_from_zip(zip_path: Path) -> str | None:
    """Lê `.nx_save_meta.bin` dentro de um `.zip` do JKSV e retorna o Title ID (16 hex)."""
    if not zip_path.is_file() or not zipfile.is_zipfile(zip_path):
        return None
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if Path(info.filename).name.lower() == ".nx_save_meta.bin":
                    return extract_switch_title_id_from_nx_meta(zf.read(info))
    except (OSError, zipfile.BadZipFile):
        return None
    return None


def infer_platform_from_serial(serial: str) -> str:
    s = (serial or "").strip().upper()
    if s.startswith("0100") and len(s) == 16:
        return "Switch"
    if s.startswith("00040000") and len(s) == 16:
        return "3DS"
    if s.startswith(("UL", "UC", "NP")):
        return "PSP"
    if s.startswith(("SL", "SC", "PB", "PC")):
        return "PS2"
    if len(s) == 6 and s[0] in {"G", "R", "S", "D", "W", "Z"}:
        return "GameCube" if s[0] in {"G", "D"} else "Wii"
    return ""


def import_serial_catalog(
    raw_text: str,
    *,
    platform_hint: str = "",
    max_entries: int = 50000,
) -> dict[str, int]:
    """Importa catálogos GameTDB (`ID = Title`), Switch TitleDB (JSON) ou CSV para `TitleSerial`."""
    from saves.models import TitleSerial

    text = (raw_text or "").strip()
    if not text:
        return {"parsed": 0, "created": 0, "updated": 0}

    entries: dict[str, tuple[str, str]] = {}
    hint = (platform_hint or "").strip()[:50]

    # 1. Tenta JSON (Switch TitleDB: {"0100...": {"name": "..."}} ou {"SERIAL": "Title"})
    if text.startswith("{"):
        try:
            loaded = json.loads(text)
        except ValueError as exc:
            raise ValueError(f"JSON de catálogo inválido: {exc}") from exc
        if isinstance(loaded, dict):
            for key, val in loaded.items():
                if len(entries) >= max_entries:
                    break
                serial = str(key or "").strip().upper()
                title = ""
                plat = hint
                if isinstance(val, dict):
                    serial = str(val.get("id") or serial).strip().upper()
                    title = str(val.get("name") or val.get("title") or "").strip()
                    plat = str(val.get("platform") or plat).strip()
                elif isinstance(val, str):
                    title = val.strip()
                if serial and title and len(serial) <= 64:
                    entries[serial] = (title[:200], (plat or infer_platform_from_serial(serial))[:50])
    else:
        lines = text.splitlines()
        # 2. Formato GameTDB (`GALE01 = Super Smash Bros. Melee`)
        eq_hits = sum(1 for ln in lines[:20] if " = " in ln)
        if eq_hits > 0:
            for ln in lines:
                if len(entries) >= max_entries:
                    break
                if " = " not in ln:
                    continue
                left, right = ln.split(" = ", 1)
                serial = left.strip().upper()
                title = right.strip()
                if not serial or not title or serial == "TITLES" or len(serial) > 64:
                    continue
                entries[serial] = (title[:200], (hint or infer_platform_from_serial(serial))[:50])
        else:
            # 3. CSV (`serial,title[,platform]`)
            reader = csv.reader(io.StringIO(text))
            for row in reader:
                if len(entries) >= max_entries:
                    break
                if len(row) < 2:
                    continue
                serial = row[0].strip().upper()
                title = row[1].strip()
                plat = row[2].strip() if len(row) >= 3 else hint
                if not serial or not title or serial in {"SERIAL", "ID"} or len(serial) > 64:
                    continue
                entries[serial] = (title[:200], (plat or infer_platform_from_serial(serial))[:50])

    if not entries:
        return {"parsed": 0, "created": 0, "updated": 0}

    existing_map = {
        s: (t, p)
        for s, t, p in TitleSerial.objects.filter(serial__in=list(entries.keys())).values_list(
            "serial", "title", "platform"
        )
    }
    to_create: list[TitleSerial] = []
    updated = 0
    with transaction.atomic():
        for serial, (title, plat) in entries.items():
            if serial in existing_map:
                old_title, old_plat = existing_map[serial]
                if old_title != title or (plat and old_plat != plat):
                    TitleSerial.objects.filter(serial=serial).update(
                        title=title, platform=plat or old_plat
                    )
                    updated += 1
            else:
                to_create.append(TitleSerial(serial=serial, title=title, platform=plat))
        if to_create:
            TitleSerial.objects.bulk_create(to_create, batch_size=500, ignore_conflicts=True)

    return {"parsed": len(entries), "created": len(to_create), "updated": updated}


def _load_external_serial_map() -> dict[str, str]:
    global _EXTERNAL_CACHE
    raw_path = getattr(settings, "SERIAL_MAP_FILE", None)
    if not raw_path:
        return {}
    path = Path(raw_path)
    if not path.is_file():
        return {}
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}

    cached_mtime, cached_data = _EXTERNAL_CACHE
    if cached_mtime == mtime:
        return cached_data

    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            normalized = {
                str(k).strip().upper(): str(v).strip()
                for k, v in loaded.items()
                if str(k).strip() and str(v).strip()
            }
            _EXTERNAL_CACHE = (mtime, normalized)
            return normalized
    except Exception as exc:
        logger.warning("Erro ao carregar SERIAL_MAP_FILE (%s): %s", path, exc)
    return {}


def _lookup_db_serial(serial: str) -> str | None:
    try:
        from saves.models import TitleSerial

        row = TitleSerial.objects.filter(serial=serial).only("title").first()
        if row:
            return row.title
    except (OperationalError, ProgrammingError):
        return None
    return None


def resolve_serial_title(raw_text: str) -> tuple[str | None, str | None]:
    """Retorna `(serial, title)` se o texto contiver um serial conhecido; caso contrário `(serial, None)`."""
    serial = extract_serial(raw_text)
    if not serial:
        return None, None

    db_title = _lookup_db_serial(serial)
    if db_title:
        return serial, db_title

    ext_title = _load_external_serial_map().get(serial)
    if ext_title:
        return serial, ext_title

    builtin_title = BUILTIN_SERIAL_MAP.get(serial)
    if builtin_title:
        return serial, builtin_title

    return serial, None
