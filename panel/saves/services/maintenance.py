from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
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
SNAPSHOT_VERIFY_ALERT_KEY = "snapshot_verify"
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


@contextmanager
def _snapshot_verification_lock():
    import fcntl

    lock_path = Path(settings.DATA_DIR) / ".snapshot-verify.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    acquired = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            pass
        yield acquired
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _write_snapshot_verify_status(payload: dict) -> None:
    status_path = Path(settings.DATA_DIR) / SNAPSHOT_VERIFY_STATUS_FILE
    status_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".snapshot-verify-", dir=status_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, status_path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


def _notify_snapshot_verify(report: dict) -> bool:
    from saves.services.notifications import build_panel_link, send_notification

    state = AlertState.objects.filter(key=SNAPSHOT_VERIFY_ALERT_KEY).first()
    current_state = "ok" if report["ok"] else "error"
    previous_state = state.last_payload if state else ""
    changed = previous_state != current_state
    cooldown_hours = max(
        1, int(get_setting("SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS", 24))
    )
    cooldown_elapsed = (
        state is None
        or state.last_sent_at is None
        or timezone.now() - state.last_sent_at >= timedelta(hours=cooldown_hours)
    )
    should_notify = (not report["ok"] or changed) and cooldown_elapsed
    sent = False
    if should_notify:
        link = build_panel_link("/storage/")
        link_line = f"\nPainel: {link}" if link else ""
        if report["ok"]:
            message = (
                "✅ MemCard — Integridade dos snapshots normalizada.\n"
                f"{report['blobs_ok']}/{report['blobs_checked']} blobs íntegros."
                f"{link_line}"
            )
        else:
            message = (
                "🚨 MemCard — Integridade de snapshots comprometida!\n"
                f"Blobs corrompidos: {report['corrupt_count']} · Referências ausentes: "
                f"{report['missing_count']} ({report['blobs_checked']} verificado(s))."
                f"{link_line}"
            )
        sent = send_notification(
            message,
            title="MemCard — Integridade de Snapshots",
            event="scan_error",
        )

    defaults = {}
    if sent:
        defaults["last_payload"] = current_state
        defaults["last_sent_at"] = timezone.now()
    elif current_state == "ok" and previous_state != "error":
        defaults["last_payload"] = current_state
    elif state is None:
        defaults["last_payload"] = ""
    else:
        defaults["last_payload"] = state.last_payload
        defaults["last_sent_at"] = state.last_sent_at
    AlertState.objects.update_or_create(
        key=SNAPSHOT_VERIFY_ALERT_KEY,
        defaults=defaults,
    )
    return sent


def verify_snapshots(
    *,
    progress_cb=None,
    notify: bool = False,
) -> dict:
    """Recalcula hashes e detecta corrupção; lock não bloqueante evita execuções concorrentes."""
    with _snapshot_verification_lock() as acquired:
        if not acquired:
            return {
                "status": "skipped",
                "skipped": True,
                "ok": True,
                "blobs_found": 0,
                "blobs_checked": 0,
                "blobs_ok": 0,
                "corrupt_count": 0,
                "missing_count": 0,
                "duration_seconds": 0.0,
                "summary": "Outra verificação de snapshots já está em execução.",
            }
        return _verify_snapshots_locked(progress_cb=progress_cb, notify=notify)


def _verify_snapshots_locked(*, progress_cb=None, notify: bool = False) -> dict:
    """Recalcula o SHA-256 original de todos os blobs em SNAPSHOT_ARCHIVE_DIR para detectar bit rot/corrupção."""
    started = datetime.now(dt_timezone.utc)
    started_monotonic = time.monotonic()
    started_at = started.isoformat()
    report: dict = {
        "status": "running",
        "started_at": started_at,
        "checked_at": "",
        "finished_at": "",
        "duration_seconds": 0.0,
        "blobs_found": 0,
        "blobs_checked": 0,
        "blobs_ok": 0,
        "corrupt_count": 0,
        "missing_count": 0,
        "corrupt_blobs": [],
        "missing_referenced": [],
        "ok": False,
    }
    _write_snapshot_verify_status(report)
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

    report["blobs_found"] = len(blob_paths)
    corrupt_blobs: list[dict[str, str]] = []
    checked = 0
    ok_count = 0
    total = max(1, len(blob_paths))
    delay_ms = max(0, int(get_setting("SNAPSHOT_VERIFY_IO_DELAY_MS", 0)))

    try:
        for idx, blob in enumerate(blob_paths):
            rel = blob.relative_to(archive_root).as_posix()
            expected = _expected_sha256_from_blob_name(blob.name)
            if expected is not None:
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

            if delay_ms:
                time.sleep(delay_ms / 1000)
            if progress_cb and (idx % 20 == 0 or idx + 1 == len(blob_paths)):
                pct = int(round(((idx + 1) / total) * 85))
                progress_cb(pct, f"Verificando snapshots ({idx + 1}/{len(blob_paths)})...")

        missing_referenced: list[str] = []
        referenced = (
            SaveVersion.objects.filter(pruned_at__isnull=True)
            .exclude(archived_path="")
            .values_list("archived_path", flat=True)
            .distinct()
        )
        for rel in referenced:
            norm = str(rel).replace("\\", "/").lstrip("/")
            unresolved = archive_root / norm
            if unresolved.is_symlink():
                missing_referenced.append(norm)
                continue
            candidate = unresolved.resolve()
            try:
                candidate.relative_to(archive_root)
            except ValueError:
                missing_referenced.append(norm)
                continue
            if not candidate.is_file() or candidate.is_symlink():
                missing_referenced.append(norm)

        if progress_cb:
            progress_cb(100, "Verificação de snapshots concluída.")

        finished = datetime.now(dt_timezone.utc)
        report.update(
            {
                "status": "ok" if not corrupt_blobs and not missing_referenced else "error",
                "checked_at": finished.isoformat(),
                "finished_at": finished.isoformat(),
                "duration_seconds": round(time.monotonic() - started_monotonic, 3),
                "blobs_checked": checked,
                "blobs_ok": ok_count,
                "corrupt_count": len(corrupt_blobs),
                "missing_count": len(missing_referenced),
                "corrupt_blobs": corrupt_blobs[:50],
                "missing_referenced": missing_referenced[:50],
                "ok": len(corrupt_blobs) == 0 and len(missing_referenced) == 0,
            }
        )
        report["summary"] = (
            f"{checked} blob(s) verificado(s): {ok_count} OK, "
            f"{len(corrupt_blobs)} corrompido(s), {len(missing_referenced)} ausente(s), "
            f"em {report['duration_seconds']:.2f}s."
        )
        _write_snapshot_verify_status(report)
        logger.log(
            logging.INFO if report["ok"] else logging.WARNING,
            "Snapshot integrity verification finished.",
            extra={
                "event": "snapshot_verify.finished",
                "status": report["status"],
                "duration_seconds": report["duration_seconds"],
                "blobs_checked": checked,
                "blobs_ok": ok_count,
                "corrupt_count": len(corrupt_blobs),
                "missing_count": len(missing_referenced),
            },
        )
        if notify:
            try:
                _notify_snapshot_verify(report)
            except Exception:
                logger.exception("Falha ao enviar/registrar alerta de integridade dos snapshots")
        return report
    except Exception as exc:
        finished = datetime.now(dt_timezone.utc)
        report.update(
            {
                "status": "error",
                "checked_at": finished.isoformat(),
                "finished_at": finished.isoformat(),
                "duration_seconds": round(time.monotonic() - started_monotonic, 3),
                "blobs_checked": checked,
                "blobs_ok": ok_count,
                "corrupt_count": len(corrupt_blobs),
                "corrupt_blobs": corrupt_blobs[:50],
                "ok": False,
                "summary": f"Verificação interrompida: {exc}",
                "error_message": redact_sensitive_text(exc)[:500],
            }
        )
        _write_snapshot_verify_status(report)
        if notify:
            try:
                _notify_snapshot_verify(report)
            except Exception:
                logger.exception("Falha ao enviar/registrar alerta de integridade dos snapshots")
        raise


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


def backup_age_hours(status: dict | None = None) -> float | None:
    data = status if status is not None else read_backup_status()
    if not data:
        return None
    raw_ts = str(data.get("finished_at") or data.get("started_at") or "").strip()
    try:
        completed_at = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if completed_at.tzinfo is None:
            completed_at = completed_at.replace(tzinfo=dt_timezone.utc)
    except ValueError:
        return None
    return max(0.0, (datetime.now(dt_timezone.utc) - completed_at).total_seconds() / 3600)


def _write_backup_status(payload: dict) -> None:
    path = Path(settings.DATA_DIR) / BACKUP_STATUS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".backup-status-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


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

    def _run_rclone(args: list[str], step_label: str) -> subprocess.CompletedProcess:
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
        return proc

    started_monotonic = time.monotonic()
    verification: dict = {"verified": False}
    logger.info(
        "External backup started.",
        extra={"event": "backup.started", "status": "running"},
    )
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

        if bool(get_setting("BACKUP_VERIFY_AFTER", settings.BACKUP_VERIFY_AFTER)):
            if progress_cb:
                progress_cb(85, "Verificando uma amostra e o SQLite restaurado temporariamente...")
            import filecmp

            with tempfile.TemporaryDirectory(prefix="memcard-bk-verify-") as tmpdir:
                tmp_root = Path(tmpdir)
                sample = next(
                    (
                        Path(dirpath) / filename
                        for dirpath, _dirnames, filenames in os.walk(saves_dir)
                        for filename in sorted(filenames)
                        if not filename.startswith(".")
                        and not (Path(dirpath) / filename).is_symlink()
                    ),
                    None,
                ) if saves_dir.is_dir() else None
                if sample is not None:
                    relative_sample = sample.relative_to(saves_dir).as_posix()
                    sample_copy = tmp_root / "sample"
                    _run_rclone(
                        [
                            "copyto",
                            f"{dest}/current/saves/{relative_sample}",
                            str(sample_copy),
                        ],
                        "verificação da amostra de saves",
                    )
                    if not filecmp.cmp(sample, sample_copy, shallow=False):
                        raise RuntimeError(
                            "A amostra de save restaurada não corresponde ao arquivo original."
                        )
                    verification["sample_verified"] = True

                if db_file.is_file():
                    restored_db = tmp_root / "db.sqlite3"
                    _run_rclone(
                        [
                            "copyto",
                            f"{dest}/current/panel/db.sqlite3",
                            str(restored_db),
                        ],
                        "leitura do SQLite do backup",
                    )
                    with sqlite3.connect(str(restored_db)) as check_conn:
                        integrity = check_conn.execute("PRAGMA quick_check;").fetchone()
                    if not integrity or integrity[0] != "ok":
                        raise RuntimeError("O SQLite restaurado temporariamente falhou em PRAGMA quick_check.")
                    verification["sqlite_integrity"] = "ok"

                if not verification.get("sample_verified") and not verification.get("sqlite_integrity"):
                    raise RuntimeError(
                        "Não há save nem banco SQLite disponíveis para verificar o backup."
                    )
                verification["verified"] = True

        # 4/4: Retenção do archive/
        if keep_days > 0:
            if progress_cb:
                progress_cb(90, f"4/4 — Aplicando retenção de archive/ (> {keep_days} dias)...")
            cleanup = subprocess.run(
                [rclone_bin, "delete", f"{dest}/archive", "--min-age", f"{keep_days}d", "--rmdirs"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
                timeout=300,
            )
            if cleanup.returncode != 0:
                details = redact_sensitive_text(
                    (cleanup.stderr or cleanup.stdout or "").strip()
                )[-800:]
                raise RuntimeError(
                    f"Falha ao aplicar retenção do archive: "
                    f"{details or f'rclone retornou código {cleanup.returncode}'}"
                )

        finished_at = datetime.now(dt_timezone.utc).isoformat()
        payload = {
            "status": "ok",
            "dest": safe_dest,
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_seconds": round(time.monotonic() - started_monotonic, 3),
            "archive_stamp": stamp,
            **verification,
            "detail": f"Backup concluído com sucesso para {safe_dest} (archive={stamp}).",
        }
        _write_backup_status(payload)
        logger.info(
            "External backup finished.",
            extra={
                "event": "backup.finished",
                "status": "ok",
                "duration_seconds": payload["duration_seconds"],
            },
        )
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
            "duration_seconds": round(time.monotonic() - started_monotonic, 3),
            "archive_stamp": stamp,
            **verification,
            "detail": redact_sensitive_text(exc)[-1000:],
        }
        _write_backup_status(payload)
        logger.error(
            "External backup failed.",
            extra={
                "event": "backup.failed",
                "status": "error",
                "duration_seconds": payload["duration_seconds"],
            },
        )
        if progress_cb:
            progress_cb(100, f"Falha no backup: {redact_sensitive_text(exc)[:180]}")
        raise


def check_backup_stale_alert(*, force: bool = False) -> bool:
    """Envia alerta se o backup externo falhou ou está atrasado além de BACKUP_MAX_AGE_HOURS."""
    dest = str(get_setting("BACKUP_DEST", "") or "").strip()
    max_hours = int(get_setting("BACKUP_MAX_AGE_HOURS", 48))
    required = bool(get_setting("BACKUP_REQUIRED", settings.BACKUP_REQUIRED))
    if (not dest and not required) or (dest and max_hours <= 0 and not required):
        return False

    now = timezone.now()
    if not force:
        state = AlertState.objects.filter(key=BACKUP_STALE_ALERT_KEY).first()
        if state and state.last_sent_at and (now - state.last_sent_at < timedelta(hours=24)):
            return False

    status = read_backup_status()
    reason = ""
    if not dest:
        reason = "Backup externo marcado como obrigatório, mas BACKUP_DEST está vazio."
    elif status is None:
        reason = "Nenhum backup externo registrado ainda."
    elif str(status.get("status") or "").lower() != "ok":
        reason = "Último backup falhou; consulte o painel para ver os detalhes."
    elif max_hours > 0:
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
        f"Motivo: {reason}{link_line}"
    )
    if not send_notification(msg, title="MemCard — Alerta de Backup", event="backup"):
        return False

    AlertState.objects.update_or_create(
        key=BACKUP_STALE_ALERT_KEY,
        defaults={"last_sent_at": now, "last_payload": reason[:255]},
    )
    return True
