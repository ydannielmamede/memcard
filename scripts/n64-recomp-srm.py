#!/usr/bin/env python3
"""Conversor bidirecional entre saves raw de recomps N64 (.bin/.fla/.sra/.eep)
e o container .srm do RetroArch (Mupen64Plus-Next / ParaLLEl N64).

Layout do .srm do Mupen64Plus-Next (296.960 bytes / 0x48800):
  - 0x00000 .. 0x00800 (  2 KiB): EEPROM (4Kbit = 512 B ou 16Kbit = 2048 B)
  - 0x00800 .. 0x20800 (128 KiB): Controller Paks (4 x 32 KiB)
  - 0x20800 .. 0x28800 ( 32 KiB): SRAM (ex.: Ocarina of Time)
  - 0x28800 .. 0x48800 (128 KiB): FlashRAM (ex.: Majora's Mask / Zelda64Recomp)

Exemplos:
  # Converter save do Zelda64Recomp (.bin 128 KiB) para .srm do RetroArch
  python3 scripts/n64-recomp-srm.py raw-to-srm mm.n64.us.1.0.bin "Majora's Mask (USA).srm"

  # Extrair save raw de um .srm do RetroArch para usar no Zelda64Recomp
  python3 scripts/n64-recomp-srm.py srm-to-raw "Majora's Mask (USA).srm" mm.n64.us.1.0.bin --type flashram
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile

SRM_TOTAL_SIZE = 0x48800  # 296,960 bytes

REGIONS: dict[str, tuple[int, int]] = {
    "eeprom": (0x00000, 0x00800),    # 2,048 bytes (512 B or 2048 B)
    "sram": (0x20800, 0x08000),      # 32,768 bytes
    "flashram": (0x28800, 0x20000),  # 131,072 bytes
}

SIZE_TO_TYPE: dict[int, str] = {
    512: "eeprom",
    2048: "eeprom",
    32768: "sram",
    131072: "flashram",
}


def swap_words_32(data: bytes) -> bytes:
    """Inverte endianness de palavras de 32 bits (4 em 4 bytes)."""
    if len(data) % 4 != 0:
        raise ValueError("Dados precisam ter tamanho múltiplo de 4 bytes para --swap32.")
    out = bytearray(len(data))
    for i in range(0, len(data), 4):
        out[i : i + 4] = data[i : i + 4][::-1]
    return bytes(out)


def _region_has_data(chunk: bytes) -> bool:
    return any(b not in (0x00, 0xFF) for b in chunk)


def detect_raw_save_type(raw_data: bytes) -> str:
    detected = SIZE_TO_TYPE.get(len(raw_data))
    if detected is None:
        raise ValueError(
            f"Não foi possível detectar o tipo pelo tamanho ({len(raw_data)} bytes). "
            "Informe --type (eeprom, sram ou flashram)."
        )
    return detected


def detect_srm_save_type(srm_data: bytes) -> str:
    if len(srm_data) != SRM_TOTAL_SIZE:
        raise ValueError(
            f"Arquivo .srm inválido: esperado {SRM_TOTAL_SIZE} bytes, encontrado {len(srm_data)} bytes."
        )
    # Ordem de prioridade: FlashRAM -> SRAM -> EEPROM
    for save_type in ("flashram", "sram", "eeprom"):
        offset, size = REGIONS[save_type]
        if _region_has_data(srm_data[offset : offset + size]):
            return save_type
    raise ValueError(
        "Nenhuma região de save preenchida encontrada no .srm. Informe --type explicitamente."
    )


def _atomic_write(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".n64conv-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def raw_to_srm(
    raw_path: Path,
    srm_out: Path,
    *,
    save_type: str = "auto",
    base_srm: Path | None = None,
    swap32: bool = False,
) -> str:
    raw_data = raw_path.read_bytes()
    resolved_type = detect_raw_save_type(raw_data) if save_type == "auto" else save_type
    if resolved_type not in REGIONS:
        raise ValueError(f"Tipo inválido: {resolved_type}")

    offset, region_size = REGIONS[resolved_type]
    if swap32:
        raw_data = swap_words_32(raw_data)

    if len(raw_data) > region_size:
        raise ValueError(
            f"Arquivo raw ({len(raw_data)} B) é maior que a região {resolved_type} ({region_size} B)."
        )

    if base_srm is not None and base_srm.is_file():
        base_bytes = base_srm.read_bytes()
        if len(base_bytes) != SRM_TOTAL_SIZE:
            raise ValueError(
                f"Arquivo --base-srm inválido: esperado {SRM_TOTAL_SIZE} bytes, encontrado {len(base_bytes)} bytes."
            )
        buf = bytearray(base_bytes)
    else:
        buf = bytearray(b"\xff" * SRM_TOTAL_SIZE)

    # Limpa região alvo antes de escrever (EEPROM 512 B ocupa início dos 2048 B)
    buf[offset : offset + region_size] = b"\xff" * region_size
    buf[offset : offset + len(raw_data)] = raw_data
    _atomic_write(srm_out, bytes(buf))
    return resolved_type


def srm_to_raw(
    srm_path: Path,
    raw_out: Path,
    *,
    save_type: str = "auto",
    eeprom_size: int = 2048,
    swap32: bool = False,
) -> str:
    srm_data = srm_path.read_bytes()
    if len(srm_data) != SRM_TOTAL_SIZE:
        raise ValueError(
            f"Arquivo .srm inválido: esperado {SRM_TOTAL_SIZE} bytes, encontrado {len(srm_data)} bytes."
        )

    resolved_type = detect_srm_save_type(srm_data) if save_type == "auto" else save_type
    if resolved_type not in REGIONS:
        raise ValueError(f"Tipo inválido: {resolved_type}")

    offset, region_size = REGIONS[resolved_type]
    chunk = srm_data[offset : offset + region_size]
    if resolved_type == "eeprom" and eeprom_size in (512, 2048):
        chunk = chunk[:eeprom_size]
    if swap32:
        chunk = swap_words_32(chunk)

    _atomic_write(raw_out, chunk)
    return resolved_type


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Converte saves raw de recomps N64 <-> .srm do RetroArch (Mupen64Plus-Next)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_to_srm = sub.add_parser(
        "raw-to-srm",
        help="Empacota save raw (.bin/.fla/.sra/.eep) em um .srm do RetroArch.",
    )
    p_to_srm.add_argument("input", type=Path, help="Arquivo raw de origem.")
    p_to_srm.add_argument("output", type=Path, help="Arquivo .srm de destino.")
    p_to_srm.add_argument(
        "--type",
        choices=("auto", "eeprom", "sram", "flashram"),
        default="auto",
        help="Tipo de memória do save N64 (padrão: auto pelo tamanho).",
    )
    p_to_srm.add_argument(
        "--base-srm",
        type=Path,
        default=None,
        help="Arquivo .srm existente para preservar outras regiões (ex.: Controller Paks).",
    )
    p_to_srm.add_argument(
        "--swap32",
        action="store_true",
        help="Inverte endianness de palavras de 32 bits (útil em diferenças de emuladores/recomps).",
    )

    p_to_raw = sub.add_parser(
        "srm-to-raw",
        help="Extrai o save raw de um .srm do RetroArch para usar em recomps N64.",
    )
    p_to_raw.add_argument("input", type=Path, help="Arquivo .srm de origem.")
    p_to_raw.add_argument("output", type=Path, help="Arquivo raw de destino.")
    p_to_raw.add_argument(
        "--type",
        choices=("auto", "eeprom", "sram", "flashram"),
        default="auto",
        help="Região a extrair (padrão: auto).",
    )
    p_to_raw.add_argument(
        "--eeprom-size",
        type=int,
        choices=(512, 2048),
        default=2048,
        help="Tamanho de saída para EEPROM (512 ou 2048 bytes; padrão: 2048).",
    )
    p_to_raw.add_argument(
        "--swap32",
        action="store_true",
        help="Inverte endianness de palavras de 32 bits.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "raw-to-srm":
            resolved = raw_to_srm(
                args.input,
                args.output,
                save_type=args.type,
                base_srm=args.base_srm,
                swap32=args.swap32,
            )
            print(f"OK: {args.input} ({resolved}) -> {args.output}")
        else:
            resolved = srm_to_raw(
                args.input,
                args.output,
                save_type=args.type,
                eeprom_size=args.eeprom_size,
                swap32=args.swap32,
            )
            print(f"OK: {args.input} ({resolved}) -> {args.output}")
        return 0
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
