from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

ALL_ZERO_OR_FF_MIN_BYTES = 64
SUDDEN_DROP_MIN_PREV_BYTES = 1024
SUDDEN_DROP_RATIO = 0.25


@dataclass(frozen=True)
class IntegrityReport:
    status: str  # "ok" | "warning" | "corrupt"
    detail: str = ""

    @property
    def is_corrupt(self) -> bool:
        return self.status == "corrupt"


def _is_all_single_fill_byte(data: bytes) -> int | None:
    """Retorna 0x00 ou 0xFF se todo o buffer for preenchido por um único byte nulo/vazio."""
    if not data:
        return None
    first = data[0]
    if first not in (0x00, 0xFF):
        return None
    if data.count(first) == len(data):
        return first
    return None


def check_save_bytes_integrity(
    data: bytes,
    *,
    filename: str = "",
    previous_size: int | None = None,
) -> IntegrityReport:
    """Executa Save Sanity Check em memória (reaproveitável no scanner e antes de uploads/restores)."""
    size = len(data)
    if size == 0:
        return IntegrityReport(status="corrupt", detail="Arquivo vazio (0 bytes).")

    low_name = (filename or "").lower()
    if low_name.endswith(".zip"):
        import io

        buf = io.BytesIO(data)
        if not zipfile.is_zipfile(buf):
            return IntegrityReport(
                status="corrupt",
                detail="Arquivo .zip inválido ou truncado.",
            )
        buf.seek(0)
        try:
            with zipfile.ZipFile(buf, "r") as zf:
                bad_member = zf.testzip()
                if bad_member is not None:
                    return IntegrityReport(
                        status="corrupt",
                        detail=f"Arquivo .zip corrompido (CRC inválido em '{bad_member}').",
                    )
                non_dirs = [i for i in zf.infolist() if not i.is_dir()]
                if not non_dirs:
                    return IntegrityReport(
                        status="corrupt",
                        detail="Arquivo .zip vazio (sem arquivos internos).",
                    )
                # Verifica se há pelo menos 1 arquivo interno útil (não-meta) não vazio
                save_members = [
                    i
                    for i in non_dirs
                    if Path(i.filename).name.lower() not in {".nx_save_meta.bin", ".jksv_meta"}
                ]
                if save_members and all(i.file_size == 0 for i in save_members):
                    return IntegrityReport(
                        status="corrupt",
                        detail="Todos os arquivos de save dentro do .zip têm 0 bytes.",
                    )
        except (zipfile.BadZipFile, OSError) as exc:
            return IntegrityReport(
                status="corrupt",
                detail=f"Falha ao validar .zip: {exc}",
            )
    else:
        if size >= ALL_ZERO_OR_FF_MIN_BYTES:
            fill = _is_all_single_fill_byte(data)
            if fill is not None:
                return IntegrityReport(
                    status="corrupt",
                    detail=f"Arquivo preenchido apenas com 0x{fill:02X} ({size} B — possível save zerado/corrompido).",
                )

    if (
        previous_size is not None
        and previous_size >= SUDDEN_DROP_MIN_PREV_BYTES
        and size < int(previous_size * SUDDEN_DROP_RATIO)
    ):
        return IntegrityReport(
            status="warning",
            detail=(
                f"Queda brusca de tamanho frente à versão anterior "
                f"({previous_size} B → {size} B)."
            ),
        )

    return IntegrityReport(status="ok", detail="")


def check_save_file_integrity(
    file_path: Path,
    *,
    previous_size: int | None = None,
    max_inspect_bytes: int = 32 * 1024 * 1024,
) -> IntegrityReport:
    """Executa Save Sanity Check em um arquivo no disco."""
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        return IntegrityReport(status="corrupt", detail=f"Arquivo ilegível: {exc}")

    if size == 0:
        return IntegrityReport(status="corrupt", detail="Arquivo vazio (0 bytes).")

    if size > max_inspect_bytes:
        # Arquivos gigantes (ex.: memory cards/states enormes): verifica queda brusca + amostra inicial
        if (
            previous_size is not None
            and previous_size >= SUDDEN_DROP_MIN_PREV_BYTES
            and size < int(previous_size * SUDDEN_DROP_RATIO)
        ):
            return IntegrityReport(
                status="warning",
                detail=(
                    f"Queda brusca de tamanho frente à versão anterior "
                    f"({previous_size} B → {size} B)."
                ),
            )
        return IntegrityReport(status="ok", detail="")

    try:
        data = file_path.read_bytes()
    except OSError as exc:
        return IntegrityReport(status="corrupt", detail=f"Erro ao ler arquivo: {exc}")

    return check_save_bytes_integrity(
        data,
        filename=file_path.name,
        previous_size=previous_size,
    )
