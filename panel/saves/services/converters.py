from __future__ import annotations

from pathlib import Path
import struct

# --- N64 (Mupen64Plus-Next .srm <-> raw .eep/.sra/.fla/.mpk/.bin) ---
N64_SRM_TOTAL_SIZE = 0x48800  # 296,960 bytes
N64_REGIONS: dict[str, tuple[int, int, str]] = {
    "eeprom": (0x00000, 0x00800, ".eep"),     # 2 KiB (512 B or 2048 B)
    "mpk": (0x00800, 0x08000, ".mpk"),        # Controller Pak 1 (32 KiB)
    "sram": (0x20800, 0x08000, ".sra"),       # 32 KiB
    "flashram": (0x28800, 0x20000, ".fla"),   # 128 KiB
}
N64_SIZE_TO_TYPE: dict[int, str] = {
    512: "eeprom",
    2048: "eeprom",
    32768: "sram",
    131072: "flashram",
}

# --- NDS DeSmuME .dsv <-> raw .sav (melonDS / DraStic) ---
DESMUME_FOOTER_MAGIC = (
    b"|<--Snip above here to create a raw sav by excluding this DeSmuME savedata footer:|"
)
DESMUME_FOOTER_TOTAL_LEN = 122  # 84-byte magic + 38 bytes struct metadata

# --- GBA (.sav <-> .srm) ---
GBA_STANDARD_SIZES = (512, 8192, 32768, 65536, 131072)
GBA_RTC_FOOTER_SIZE = 16


def swap_words_32(data: bytes) -> bytes:
    if len(data) % 4 != 0:
        raise ValueError("Os dados precisam ter tamanho múltiplo de 4 bytes para swap32.")
    out = bytearray(len(data))
    for i in range(0, len(data), 4):
        out[i : i + 4] = data[i : i + 4][::-1]
    return bytes(out)


def _region_has_data(chunk: bytes) -> bool:
    return any(b not in (0x00, 0xFF) for b in chunk)


def n64_raw_to_srm(
    raw_data: bytes,
    *,
    save_type: str = "auto",
    base_srm: bytes | None = None,
    swap32: bool = False,
    source_ext: str = "",
) -> tuple[bytes, str]:
    ext = (source_ext or "").lower()
    if save_type == "auto":
        if ext == ".mpk":
            resolved = "mpk"
        elif ext == ".eep":
            resolved = "eeprom"
        elif ext == ".sra":
            resolved = "sram"
        elif ext == ".fla":
            resolved = "flashram"
        else:
            resolved = N64_SIZE_TO_TYPE.get(len(raw_data), "")
        if not resolved:
            raise ValueError(
                f"Não foi possível detectar o tipo N64 pelo tamanho ({len(raw_data)} B). "
                "Escolha eeprom, mpk, sram ou flashram."
            )
    else:
        resolved = save_type.lower()

    if resolved not in N64_REGIONS:
        raise ValueError(f"Tipo N64 inválido: {resolved}")

    offset, region_size, _ = N64_REGIONS[resolved]
    payload = swap_words_32(raw_data) if swap32 else raw_data
    if len(payload) > region_size:
        raise ValueError(
            f"Arquivo raw ({len(payload)} B) maior que a região {resolved} ({region_size} B)."
        )

    if base_srm is not None:
        if len(base_srm) != N64_SRM_TOTAL_SIZE:
            raise ValueError(
                f".srm base inválido: esperado {N64_SRM_TOTAL_SIZE} B, obtido {len(base_srm)} B."
            )
        buf = bytearray(base_srm)
    else:
        buf = bytearray(b"\xff" * N64_SRM_TOTAL_SIZE)

    buf[offset : offset + region_size] = b"\xff" * region_size
    buf[offset : offset + len(payload)] = payload
    return bytes(buf), resolved


def n64_srm_to_raw(
    srm_data: bytes,
    *,
    save_type: str = "auto",
    eeprom_size: int = 2048,
    swap32: bool = False,
) -> tuple[bytes, str, str]:
    if len(srm_data) != N64_SRM_TOTAL_SIZE:
        raise ValueError(
            f"Arquivo .srm N64 inválido: esperado {N64_SRM_TOTAL_SIZE} B, obtido {len(srm_data)} B."
        )

    if save_type == "auto":
        resolved = ""
        for cand in ("flashram", "sram", "eeprom", "mpk"):
            off, sz, _ = N64_REGIONS[cand]
            if _region_has_data(srm_data[off : off + sz]):
                resolved = cand
                break
        if not resolved:
            raise ValueError(
                "Nenhuma região preenchida encontrada no .srm N64. Informe o tipo explicitamente."
            )
    else:
        resolved = save_type.lower()

    if resolved not in N64_REGIONS:
        raise ValueError(f"Tipo N64 inválido: {resolved}")

    offset, region_size, ext = N64_REGIONS[resolved]
    chunk = srm_data[offset : offset + region_size]
    if resolved == "eeprom" and eeprom_size in (512, 2048):
        chunk = chunk[:eeprom_size]
    if swap32:
        chunk = swap_words_32(chunk)
    return chunk, resolved, ext


def nds_dsv_to_sav(dsv_data: bytes) -> bytes:
    """Remove o rodapé proprietário do DeSmuME (`.dsv`) gerando um `.sav` raw compatível com melonDS / DraStic."""
    idx = dsv_data.rfind(DESMUME_FOOTER_MAGIC)
    if idx != -1:
        return dsv_data[:idx]
    # Fallback: se já for tamanho potência de 2 + 122 bytes
    if len(dsv_data) > DESMUME_FOOTER_TOTAL_LEN:
        candidate = len(dsv_data) - DESMUME_FOOTER_TOTAL_LEN
        if candidate > 0 and (candidate & (candidate - 1)) == 0:
            return dsv_data[:candidate]
    raise ValueError(
        "Rodapé DeSmuME não encontrado neste arquivo .dsv (talvez já seja um .sav raw)."
    )


def nds_sav_to_dsv(sav_data: bytes) -> bytes:
    """Anexa o rodapé padrão de 122 bytes do DeSmuME a um `.sav` raw (melonDS / DraStic -> DeSmuME)."""
    if DESMUME_FOOTER_MAGIC in sav_data:
        return sav_data
    size = len(sav_data)
    if size == 0:
        raise ValueError("Arquivo .sav vazio.")
    # Mapeamento simplificado de tipo de memória NDS por tamanho
    mem_type = 0
    if size <= 512:
        mem_type = 1
    elif size <= 8192:
        mem_type = 2
    elif size <= 65536:
        mem_type = 3
    elif size <= 262144:
        mem_type = 4
    elif size <= 524288:
        mem_type = 5
    else:
        mem_type = 6
    # 84 bytes magic + 24 bytes header (version=1, size, mem_type, reserved) + 14 bytes padding = 122 bytes
    meta = struct.pack("<IIIIII", 1, size, size, mem_type, 0, 0)
    footer = DESMUME_FOOTER_MAGIC + meta + b"\x00" * (
        DESMUME_FOOTER_TOTAL_LEN - len(DESMUME_FOOTER_MAGIC) - len(meta)
    )
    return sav_data + footer


def gba_sav_to_srm(sav_data: bytes, *, strip_rtc: bool = False) -> bytes:
    """Converte GBA `.sav` para `.srm` (normalizando padding e opcionalmente removendo footer RTC de 16 B)."""
    if not sav_data:
        raise ValueError("Arquivo GBA .sav vazio.")
    data = sav_data
    has_rtc = (
        len(data) > GBA_RTC_FOOTER_SIZE
        and (len(data) - GBA_RTC_FOOTER_SIZE) in GBA_STANDARD_SIZES
    )
    if has_rtc and strip_rtc:
        data = data[:-GBA_RTC_FOOTER_SIZE]
    return data


def gba_srm_to_sav(srm_data: bytes, *, strip_rtc: bool = True) -> bytes:
    """Converte GBA `.srm` para `.sav` (remove footer RTC de 16 B quando solicitado e ajusta padding)."""
    if not srm_data:
        raise ValueError("Arquivo GBA .srm vazio.")
    data = srm_data
    has_rtc = (
        len(data) > GBA_RTC_FOOTER_SIZE
        and (len(data) - GBA_RTC_FOOTER_SIZE) in GBA_STANDARD_SIZES
    )
    if has_rtc and strip_rtc:
        data = data[:-GBA_RTC_FOOTER_SIZE]
    return data


CONVERSION_SPECS: dict[str, dict[str, str]] = {
    "n64_srm_to_raw": {
        "label": "N64: RetroArch .srm → raw (.fla/.sra/.eep/.mpk)",
        "group": "N64",
    },
    "n64_raw_to_srm": {
        "label": "N64: raw (.fla/.sra/.eep/.mpk/.bin) → RetroArch .srm",
        "group": "N64",
    },
    "nds_dsv_to_sav": {
        "label": "NDS: DeSmuME .dsv → melonDS / DraStic .sav",
        "group": "NDS",
    },
    "nds_sav_to_dsv": {
        "label": "NDS: melonDS / DraStic .sav → DeSmuME .dsv",
        "group": "NDS",
    },
    "gba_sav_to_srm": {
        "label": "GBA: .sav → RetroArch .srm",
        "group": "GBA",
    },
    "gba_srm_to_sav": {
        "label": "GBA: RetroArch .srm → .sav (sem RTC)",
        "group": "GBA",
    },
}


def suggest_conversions_for_filename(filename: str, platform: str = "") -> list[dict[str, str]]:
    """Retorna conversões relevantes para o arquivo/plataforma informados."""
    ext = Path(filename or "").suffix.lower()
    plat = (platform or "").upper()
    out: list[dict[str, str]] = []

    if ext == ".srm" and ("64" in plat or not plat):
        out.append({"key": "n64_srm_to_raw", **CONVERSION_SPECS["n64_srm_to_raw"]})
    if ext in {".fla", ".sra", ".eep", ".mpk", ".bin"} and ("64" in plat or not plat):
        out.append({"key": "n64_raw_to_srm", **CONVERSION_SPECS["n64_raw_to_srm"]})
    if ext == ".dsv":
        out.append({"key": "nds_dsv_to_sav", **CONVERSION_SPECS["nds_dsv_to_sav"]})
    if ext in {".sav", ".srm"} and ("DS" in plat or "NDS" in plat):
        out.append({"key": "nds_sav_to_dsv", **CONVERSION_SPECS["nds_sav_to_dsv"]})
    if ext == ".sav" and ("GBA" in plat or not plat):
        out.append({"key": "gba_sav_to_srm", **CONVERSION_SPECS["gba_sav_to_srm"]})
    if ext == ".srm" and "GBA" in plat:
        out.append({"key": "gba_srm_to_sav", **CONVERSION_SPECS["gba_srm_to_sav"]})
    return out


def convert_save_bytes(
    data: bytes,
    *,
    source_name: str,
    conversion: str,
    n64_type: str = "auto",
    swap32: bool = False,
    strip_rtc: bool = True,
) -> tuple[bytes, str, str]:
    """Executa uma conversão suportada e retorna `(bytes_convertidos, nome_arquivo_saida, descricao)`."""
    p = Path(source_name or "save.bin")
    stem = p.stem or "save"

    if conversion == "n64_srm_to_raw":
        raw, resolved, ext = n64_srm_to_raw(data, save_type=n64_type, swap32=swap32)
        return raw, f"{stem}{ext}", f"N64 .srm → {resolved} ({ext})"
    if conversion == "n64_raw_to_srm":
        srm, resolved = n64_raw_to_srm(
            data, save_type=n64_type, swap32=swap32, source_ext=p.suffix
        )
        return srm, f"{stem}.srm", f"N64 {resolved} → RetroArch .srm"
    if conversion == "nds_dsv_to_sav":
        sav = nds_dsv_to_sav(data)
        return sav, f"{stem}.sav", "NDS DeSmuME .dsv → .sav"
    if conversion == "nds_sav_to_dsv":
        dsv = nds_sav_to_dsv(data)
        return dsv, f"{stem}.dsv", "NDS .sav → DeSmuME .dsv"
    if conversion == "gba_sav_to_srm":
        srm = gba_sav_to_srm(data, strip_rtc=not strip_rtc)
        return srm, f"{stem}.srm", "GBA .sav → .srm"
    if conversion == "gba_srm_to_sav":
        sav = gba_srm_to_sav(data, strip_rtc=strip_rtc)
        return sav, f"{stem}.sav", "GBA .srm → .sav"

    raise ValueError(f"Conversão não suportada: {conversion}")
