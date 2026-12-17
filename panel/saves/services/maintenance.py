from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

from saves.models import AlertState, SaveVersion, ScanRun
from saves.services.archive import read_blob_bytes
from saves.services.redaction import redact_sensitive_text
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


def get_panel_rclone_remotes() -> dict[str, dict]:
    """Lê remotes configurados em `DATA_DIR/rclone.conf` e indica se possuem token válido."""
    import configparser

    conf_path = Path(settings.DATA_DIR) / "rclone.conf"
    if not conf_path.is_file():
        return {}
    cp = configparser.RawConfigParser()
    cp.optionxform = str
    try:
        cp.read(conf_path, encoding="utf-8")
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for section in cp.sections():
        rtype = cp.get(section, "type", fallback="").strip()
        tok = cp.get(section, "token", fallback="").strip()
        has_token = False
        if tok:
            try:
                parsed = json.loads(tok)
                has_token = isinstance(parsed, dict) and bool(parsed.get("access_token") or parsed.get("refresh_token"))
            except ValueError:
                has_token = False
        out[section] = {"type": rtype, "has_token": has_token}
    return out


def save_rclone_remote_token(
    remote_name: str,
    remote_type: str,
    token_json: str,
    *,
    client_id: str = "",
    client_secret: str = "",
) -> Path:
    """Valida o JSON de token do `rclone authorize` e grava/atualiza `[remote_name]` em `DATA_DIR/rclone.conf`."""
    import configparser
    import re

    name = (remote_name or "").strip().rstrip(":")
    rtype = (remote_type or "").strip().lower()
    if not name or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise ValueError("Nome do remote inválido (use apenas letras, números, '-', '_' ou '.').")
    if rtype not in {"drive", "onedrive", "dropbox"}:
        raise ValueError("Tipo de provedor OAuth não suportado.")

    raw_tok = (token_json or "").strip()
    # Permite colar a saída completa do `rclone authorize` contendo ---> { ... } <---
    if "{" in raw_tok and "}" in raw_tok:
        raw_tok = raw_tok[raw_tok.index("{") : raw_tok.rindex("}") + 1]
    try:
        parsed = json.loads(raw_tok)
    except ValueError as exc:
        raise ValueError("O texto colado não é um JSON de token válido do rclone authorize.") from exc
    if not isinstance(parsed, dict) or not (parsed.get("access_token") or parsed.get("refresh_token")):
        raise ValueError("Token JSON incompleto: faltam 'access_token' ou 'refresh_token'.")

    compact_token = json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)
    conf_path = Path(settings.DATA_DIR) / "rclone.conf"
    conf_path.parent.mkdir(parents=True, exist_ok=True)

    cp = configparser.RawConfigParser()
    cp.optionxform = str
    if conf_path.is_file():
        try:
            cp.read(conf_path, encoding="utf-8")
        except Exception:
            pass

    if not cp.has_section(name):
        cp.add_section(name)
    cp.set(name, "type", rtype)
    if rtype == "drive":
        cp.set(name, "scope", "drive")
    if client_id.strip():
        cp.set(name, "client_id", client_id.strip())
    if client_secret.strip():
        cp.set(name, "client_secret", client_secret.strip())
    cp.set(name, "token", compact_token)

    with conf_path.open("w", encoding="utf-8") as fh:
        cp.write(fh)
    try:
        os.chmod(conf_path, 0o600)
    except OSError:
        pass
    return conf_path


def run_external_backup(*, progress_cb=None) -> dict:
    """Executa backup completo (saves + SQLite consistente + snapshots + capas + retenção) via rclone."""
    import shutil
    import sqlite3
    import tempfile

    dest = str(get_setting("BACKUP_DEST", "") or "").strip().rstrip("/")
    safe_dest = redact_sensitive_text(dest)
    if not dest:
        raise ValueError(
            "BACKUP_DEST não configurado. Defina o destino do backup na aba Backup ou no .env."
        )

    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        raise RuntimeError(
            "rclone não está instalado no container. Reconstrua a imagem com 'docker compose up -d --build'."
        )

    started_at = datetime.now(dt_timezone.utc).isoformat()
    stamp = datetime.now(dt_timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    keep_days = int(get_setting("BACKUP_ARCHIVE_KEEP_DAYS", 30))
    saves_dir = Path(settings.SAVES_ROOT)
    data_dir = Path(settings.DATA_DIR)

    env = os.environ.copy()
    # Permite colocar rclone.conf direto em data/panel/rclone.conf para uso dentro do Docker
    panel_rclone_conf = data_dir / "rclone.conf"
    if panel_rclone_conf.is_file() and not env.get("RCLONE_CONFIG"):
        env["RCLONE_CONFIG"] = str(panel_rclone_conf)

    def _run_rclone(args: list[str], step_label: str) -> None:
        proc = subprocess.run(
            [rclone_bin, *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=3600,
        )
        if proc.returncode != 0:
            err = redact_sensitive_text((proc.stderr or proc.stdout or "").strip())[-800:]
            raise RuntimeError(f"Falha em '{step_label}': {err or f'rclone retornou código {proc.returncode}'}")

    try:
        # 1/4: Saves
        if progress_cb:
            progress_cb(15, f"1/4 — Enviando saves para {safe_dest}/current/saves...")
        if saves_dir.is_dir():
            _run_rclone(
                [
                    "sync",
                    str(saves_dir),
                    f"{dest}/current/saves",
                    "--backup-dir",
                    f"{dest}/archive/{stamp}/saves",
                    "--fast-list",
                    "--transfers",
                    "4",
                ],
                "backup de saves",
            )

        # 2/4: Dump consistente do banco SQLite
        if progress_cb:
            progress_cb(50, "2/4 — Gerando dump consistente do banco SQLite...")
        db_file = data_dir / "db.sqlite3"
        if db_file.is_file():
            with tempfile.TemporaryDirectory(prefix="memcard-bk-") as tmpdir:
                tmp_db = Path(tmpdir) / "db.sqlite3"
                src_conn = sqlite3.connect(str(db_file))
                dst_conn = sqlite3.connect(str(tmp_db))
                try:
                    with dst_conn:
                        src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                _run_rclone(
                    [
                        "copyto",
                        "--ignore-times",
                        str(tmp_db),
                        f"{dest}/current/panel/db.sqlite3",
                        "--backup-dir",
                        f"{dest}/archive/{stamp}/panel",
                    ],
                    "backup do banco SQLite",
                )

        # 3/4: Snapshots e capas
        if progress_cb:
            progress_cb(70, "3/4 — Enviando snapshots históricos e capas...")
        for sub in ("snapshots", "media"):
            sub_dir = data_dir / sub
            if sub_dir.is_dir():
                _run_rclone(
                    [
                        "sync",
                        str(sub_dir),
                        f"{dest}/current/panel/{sub}",
                        "--backup-dir",
                        f"{dest}/archive/{stamp}/panel/{sub}",
                        "--exclude",
                        ".snap-*",
                        "--fast-list",
                        "--transfers",
                        "4",
                    ],
                    f"backup de {sub}",
                )

        # 4/4: Retenção do archive/
        if keep_days > 0:
            if progress_cb:
                progress_cb(90, f"4/4 — Aplicando retenção de archive/ (> {keep_days} dias)...")
            subprocess.run(
                [rclone_bin, "delete", f"{dest}/archive", "--min-age", f"{keep_days}d", "--rmdirs"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
                timeout=300,
            )

        finished_at = datetime.now(dt_timezone.utc).isoformat()
        payload = {
            "status": "ok",
            "dest": safe_dest,
            "started_at": started_at,
            "finished_at": finished_at,
            "archive_stamp": stamp,
            "detail": f"Backup concluído com sucesso para {safe_dest} (archive={stamp}).",
        }
        _write_backup_status(payload)
        if progress_cb:
            progress_cb(100, "Backup externo concluído com sucesso.")
        return payload
    except Exception as exc:
        finished_at = datetime.now(dt_timezone.utc).isoformat()
        payload = {
            "status": "error",
            "dest": safe_dest,
            "started_at": started_at,
            "finished_at": finished_at,
            "archive_stamp": stamp,
            "detail": redact_sensitive_text(exc)[-1000:],
        }
        _write_backup_status(payload)
        if progress_cb:
            progress_cb(100, f"Falha no backup: {redact_sensitive_text(exc)[:180]}")
        raise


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
