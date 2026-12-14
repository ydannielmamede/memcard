from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess

from django.conf import settings
from django.db import connection
from django.utils import timezone

from saves.models import AlertState, SaveVersion, ScanRun
from saves.services.archive import read_blob_bytes
from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

DB_MAINTENANCE_ALERT_KEY = "db_maintenance"
BACKUP_STALE_ALERT_KEY = "backup_stale"
SNAPSHOT_VERIFY_STATUS_FILE = "snapshot-verify-status.json"
BACKUP_STATUS_FILE = "backup-status.json"


def _expected_sha256_from_blob_name(filename: str) -> str | None:
    stem = filename
    for ext in (".zst", ".gz"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    if len(stem) == 64 and all(c in "0123456789abcdefABCDEF" for c in stem):
        return stem.lower()
    return None


def verify_snapshots(
    *,
    progress_cb=None,
    notify: bool = False,
) -> dict:
    """Recalcula o SHA-256 original de todos os blobs em SNAPSHOT_ARCHIVE_DIR para detectar bit rot/corrupção."""
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR).resolve()
    blob_paths: list[Path] = []
    if archive_root.is_dir():
        for dirpath, _dirnames, filenames in os.walk(archive_root):
            for fname in filenames:
                if fname.startswith("."):
                    continue
                p = Path(dirpath) / fname
                if p.is_file() and not p.is_symlink():
                    blob_paths.append(p)

    corrupt_blobs: list[dict[str, str]] = []
    checked = 0
    ok_count = 0
    total = max(1, len(blob_paths))

    for idx, blob in enumerate(blob_paths):
        rel = blob.relative_to(archive_root).as_posix()
        expected = _expected_sha256_from_blob_name(blob.name)
        if expected is None:
            continue
        checked += 1
        try:
            raw = read_blob_bytes(blob)
            actual = hashlib.sha256(raw).hexdigest()
            if actual != expected:
                corrupt_blobs.append(
                    {
                        "path": rel,
                        "expected": expected[:16],
                        "actual": actual[:16],
                        "error": "SHA-256 divergente (possível bit rot)",
                    }
                )
            else:
                ok_count += 1
        except Exception as exc:
            corrupt_blobs.append(
                {
                    "path": rel,
                    "expected": expected[:16],
                    "actual": "",
                    "error": f"Falha ao descomprimir/ler blob: {exc}",
                }
            )
        if progress_cb and (idx % 20 == 0 or idx + 1 == len(blob_paths)):
            pct = int(round(((idx + 1) / total) * 85))
            progress_cb(pct, f"Verificando snapshots ({idx + 1}/{len(blob_paths)})...")

    # Verifica também se todos os archived_path referenciados por versões ativas existem no disco
    missing_referenced: list[str] = []
    referenced = (
        SaveVersion.objects.filter(pruned_at__isnull=True)
        .exclude(archived_path="")
        .values_list("archived_path", flat=True)
        .distinct()
    )
    for rel in referenced:
        norm = str(rel).replace("\\", "/").lstrip("/")
        if not (archive_root / norm).is_file():
            missing_referenced.append(norm)

    if progress_cb:
        progress_cb(100, "Verificação de snapshots concluída.")

    report = {
        "checked_at": datetime.now(dt_timezone.utc).isoformat(),
        "blobs_checked": checked,
        "blobs_ok": ok_count,
        "corrupt_count": len(corrupt_blobs),
        "missing_count": len(missing_referenced),
        "corrupt_blobs": corrupt_blobs[:50],
        "missing_referenced": missing_referenced[:50],
        "ok": len(corrupt_blobs) == 0 and len(missing_referenced) == 0,
    }

    status_path = Path(settings.DATA_DIR) / SNAPSHOT_VERIFY_STATUS_FILE
    try:
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass

    if notify and not report["ok"]:
        from saves.services.notifications import build_panel_link, send_notification

        link = build_panel_link("/storage/")
        link_line = f"\nPainel: {link}" if link else ""
        msg = (
            f"🚨 MemCard — Integridade de snapshots comprometida!\n"
            f"Blobs corrompidos: {report['corrupt_count']} · Referências ausentes: {report['missing_count']} "
            f"(de {report['blobs_checked']} verificado(s)).{link_line}"
        )
        send_notification(msg, title="MemCard — Alerta de Integridade", event="scan_error")

    return report


def read_snapshot_verify_status() -> dict | None:
    path = Path(settings.DATA_DIR) / SNAPSHOT_VERIFY_STATUS_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def cleanup_old_scan_runs(
    *,
    keep_days: int | None = None,
    keep_min: int = 50,
) -> int:
    """Remove registros antigos de ScanRun bem-sucedidos preservando os últimos `keep_min` e todos os erros."""
    days = (
        int(keep_days)
        if keep_days is not None
        else int(get_setting("SCAN_RUN_KEEP_DAYS", 30))
    )
    if days <= 0:
        return 0
    cutoff = timezone.now() - timedelta(days=days)
    recent_ok_ids = list(
        ScanRun.objects.filter(status=ScanRun.Status.OK)
        .order_by("-started_at", "-id")
        .values_list("id", flat=True)[: max(0, keep_min)]
    )
    qs = ScanRun.objects.filter(
        status=ScanRun.Status.OK,
        started_at__lt=cutoff,
    ).exclude(id__in=recent_ok_ids)
    deleted, _ = qs.delete()
    return deleted


def optimize_sqlite() -> bool:
    """Executa `PRAGMA optimize` no SQLite para manter planos de consulta eficientes."""
    if connection.vendor != "sqlite":
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA optimize;")
        return True
    except Exception as exc:
        logger.debug("PRAGMA optimize falhou: %s", exc)
        return False


def run_periodic_db_maintenance(*, force: bool = False) -> dict[str, int | bool]:
    """Executa limpeza de ScanRun antigos e `PRAGMA optimize` no máximo 1x por dia."""
    now = timezone.now()
    if not force:
        state = AlertState.objects.filter(key=DB_MAINTENANCE_ALERT_KEY).first()
        if state and state.last_sent_at and (now - state.last_sent_at < timedelta(hours=24)):
            return {"ran": False, "scan_runs_deleted": 0, "sqlite_optimized": False}

    deleted = cleanup_old_scan_runs()
    optimized = optimize_sqlite()
    AlertState.objects.update_or_create(
        key=DB_MAINTENANCE_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": f"scan_runs_deleted={deleted} optimized={optimized}",
        },
    )
    return {
        "ran": True,
        "scan_runs_deleted": deleted,
        "sqlite_optimized": optimized,
    }


def read_backup_status() -> dict | None:
    path = Path(settings.DATA_DIR) / BACKUP_STATUS_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_backup_status(payload: dict) -> None:
    path = Path(settings.DATA_DIR) / BACKUP_STATUS_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def run_external_backup(*, progress_cb=None) -> dict:
    """Executa `scripts/backup-server.sh` com `BACKUP_DEST` configurado e grava status em `backup-status.json`."""
    dest = str(get_setting("BACKUP_DEST", "") or "").strip()
    if not dest:
        raise ValueError(
            "BACKUP_DEST não configurado. Defina o destino do backup em Configurações ou no .env."
        )

    repo_root = Path(settings.BASE_DIR).parent
    script_path = repo_root / "scripts" / "backup-server.sh"
    if not script_path.is_file():
        raise FileNotFoundError(f"Script de backup não encontrado em {script_path}")

    started_at = datetime.now(dt_timezone.utc).isoformat()
    if progress_cb:
        progress_cb(15, f"Executando backup externo para {dest}...")

    env = os.environ.copy()
    env["SAVES_DIR"] = str(settings.SAVES_ROOT)
    env["PANEL_DATA_DIR"] = str(settings.DATA_DIR)
    env["BACKUP_DEST"] = dest
    env["ARCHIVE_KEEP_DAYS"] = str(int(get_setting("BACKUP_ARCHIVE_KEEP_DAYS", 30)))

    proc = subprocess.run(
        ["bash", str(script_path)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=3600,
    )
    finished_at = datetime.now(dt_timezone.utc).isoformat()
    ok = proc.returncode == 0
    payload = {
        "status": "ok" if ok else "error",
        "dest": dest,
        "started_at": started_at,
        "finished_at": finished_at,
        "returncode": proc.returncode,
        "detail": (proc.stdout if ok else (proc.stderr or proc.stdout))[-1000:].strip(),
    }
    _write_backup_status(payload)
    if progress_cb:
        progress_cb(100, "Backup externo concluído." if ok else "Falha no backup externo.")
    if not ok:
        raise RuntimeError(payload["detail"] or f"backup-server.sh retornou código {proc.returncode}")
    return payload


def check_backup_stale_alert(*, force: bool = False) -> bool:
    """Envia alerta se o backup externo falhou ou está atrasado além de BACKUP_MAX_AGE_HOURS."""
    dest = str(get_setting("BACKUP_DEST", "") or "").strip()
    max_hours = int(get_setting("BACKUP_MAX_AGE_HOURS", 48))
    if not dest or max_hours <= 0:
        return False

    now = timezone.now()
    if not force:
        state = AlertState.objects.filter(key=BACKUP_STALE_ALERT_KEY).first()
        if state and state.last_sent_at and (now - state.last_sent_at < timedelta(hours=24)):
            return False

    status = read_backup_status()
    reason = ""
    if status is None:
        reason = "Nenhum backup externo registrado ainda."
    elif str(status.get("status") or "").lower() != "ok":
        reason = f"Último backup falhou: {status.get('detail') or 'erro desconhecido'}"
    else:
        raw_ts = str(status.get("finished_at") or status.get("started_at") or "").strip()
        try:
            ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt_timezone.utc)
            age_h = (now - ts).total_seconds() / 3600.0
            if age_h > max_hours:
                reason = f"Último backup bem-sucedido foi há {age_h:.1f}h (limite: {max_hours}h)."
        except ValueError:
            reason = "Timestamp do último backup inválido."

    if not reason:
        return False

    from saves.services.notifications import build_panel_link, send_notification

    link = build_panel_link("/storage/")
    link_line = f"\nPainel: {link}" if link else ""
    msg = (
        f"💾 MemCard — Atenção com Backup Externo\n"
        f"Destino: {dest}\n"
        f"Motivo: {reason}{link_line}"
    )
    if not send_notification(msg, title="MemCard — Alerta de Backup", event="backup"):
        return False

    AlertState.objects.update_or_create(
        key=BACKUP_STALE_ALERT_KEY,
        defaults={"last_sent_at": now, "last_payload": reason[:255]},
    )
    return True
