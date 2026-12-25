from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests
from django.conf import settings
from django.db import DatabaseError, connection
from django.db.models import Count
from django.utils import timezone

from saves.models import BackgroundJob, Conflict, ScanRun
from saves.services.jobs import is_scanner_worker_alive, scanner_heartbeat_age_seconds
from saves.services.maintenance import (
    backup_age_hours,
    read_backup_status,
    read_snapshot_verify_status,
)
from saves.services.runtime_settings import get_setting
from saves.services.storage import compute_storage_summary, measure_directory

SCAN_DELAY_THRESHOLD_SECONDS = 900
OBSERVABILITY_WINDOW = timedelta(days=30)
JOB_QUEUE_WARNING_COUNT = 50
JOB_QUEUE_WARNING_AGE_SECONDS = 3600


def _age_seconds(value) -> float | None:
    if value is None:
        return None
    return max(0.0, (timezone.now() - value).total_seconds())


def _parse_status_time(status: dict | None, key: str) -> datetime | None:
    if not status:
        return None
    raw = str(status.get(key) or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed)
    return parsed


def collect_operational_metrics(*, storage_summary: dict | None = None) -> dict:
    now = timezone.now()
    last_scan = ScanRun.objects.order_by("-started_at").first()
    last_success = (
        ScanRun.objects.filter(status=ScanRun.Status.OK)
        .order_by("-finished_at")
        .first()
    )
    last_error = (
        ScanRun.objects.filter(status=ScanRun.Status.ERROR)
        .order_by("-finished_at")
        .first()
    )
    scan_cutoff = now - timedelta(hours=24)
    recent_scans = list(
        ScanRun.objects.filter(finished_at__gte=scan_cutoff)
        .exclude(finished_at__isnull=True)
        .values(
            "started_at",
            "finished_at",
            "files_seen",
            "files_hashed",
            "files_skipped",
            "files_ignored",
            "bytes_processed",
            "new_versions",
            "status",
        )
    )
    durations = [
        max(0.0, (scan["finished_at"] - scan["started_at"]).total_seconds())
        for scan in recent_scans
        if scan["started_at"] and scan["finished_at"]
    ]

    job_cutoff = now - OBSERVABILITY_WINDOW
    job_counts = {
        (job_type, status): count
        for job_type, status, count in BackgroundJob.objects.filter(
            created_at__gte=job_cutoff
        ).values_list(
            "job_type", "status"
        ).annotate(count=Count("id"))
    }
    job_durations: dict[str, list[float]] = {
        job_type: [] for job_type, _label in BackgroundJob.JobType.choices
    }
    job_pending: dict[str, dict[str, int | float]] = {}
    for job in BackgroundJob.objects.filter(created_at__gte=job_cutoff).order_by(
        "-created_at"
    ).values("job_type", "started_at", "finished_at")[:10000]:
        if job["started_at"] and job["finished_at"]:
            job_durations.setdefault(job["job_type"], []).append(
                max(0.0, (job["finished_at"] - job["started_at"]).total_seconds())
            )
    for job in BackgroundJob.objects.filter(
        status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING]
    ).values("job_type", "created_at"):
        waiting = max(0.0, (now - job["created_at"]).total_seconds())
        entry = job_pending.setdefault(job["job_type"], {"count": 0, "oldest_seconds": 0})
        entry["count"] += 1
        entry["oldest_seconds"] = max(entry["oldest_seconds"], waiting)

    pending = {
        job_type: job_pending.get(job_type, {"count": 0, "oldest_seconds": 0})
        for job_type, _label in BackgroundJob.JobType.choices
    }
    jobs = {
        job_type: {
            "pending": pending[job_type]["count"],
            "oldest_pending_seconds": round(pending[job_type]["oldest_seconds"], 1),
            "average_duration_seconds": round(
                sum(job_durations.get(job_type, [])) / len(job_durations[job_type]), 3
            )
            if job_durations.get(job_type)
            else None,
            "results_30d": {
                status: job_counts.get((job_type, status), 0)
                for status, _status_label in BackgroundJob.Status.choices
            },
        }
        for job_type, _label in BackgroundJob.JobType.choices
    }

    resolved_cutoff = now - OBSERVABILITY_WINDOW
    resolved_conflicts = Conflict.objects.filter(
        resolved_at__gte=resolved_cutoff
    ).order_by("-resolved_at").values_list("detected_at", "resolved_at")[:10000]
    resolution_hours = [
        max(0.0, (resolved_at - detected_at).total_seconds() / 3600)
        for detected_at, resolved_at in resolved_conflicts
        if detected_at and resolved_at
    ]
    conflict_reasons = {
        reason: count
        for reason, count in Conflict.objects.filter(resolved_at__isnull=True)
        .values_list("reason")
        .annotate(count=Count("id"))
    }
    backup_status = read_backup_status()
    snapshot_status = read_snapshot_verify_status()
    backup_finished = _parse_status_time(backup_status, "finished_at")
    snapshot_checked = _parse_status_time(snapshot_status, "checked_at") or _parse_status_time(
        snapshot_status, "finished_at"
    )

    if storage_summary is None:
        storage_summary = compute_storage_summary()
    return {
        "last_scan": last_scan,
        "last_scan_age_seconds": _age_seconds(last_scan.started_at) if last_scan else None,
        "last_success_scan": last_success,
        "last_success_scan_age_seconds": _age_seconds(last_success.finished_at)
        if last_success
        else None,
        "last_error_scan": last_error,
        "last_error_scan_age_seconds": _age_seconds(last_error.finished_at)
        if last_error
        else None,
        "scan_24h": {
            "count": len(recent_scans),
            "average_duration_seconds": round(sum(durations) / len(durations), 3)
            if durations
            else None,
            "files_seen": sum(scan["files_seen"] for scan in recent_scans),
            "files_hashed": sum(scan["files_hashed"] for scan in recent_scans),
            "files_skipped": sum(scan["files_skipped"] for scan in recent_scans),
            "files_ignored": sum(scan["files_ignored"] for scan in recent_scans),
            "bytes_processed": sum(scan["bytes_processed"] for scan in recent_scans),
            "new_versions": sum(scan["new_versions"] for scan in recent_scans),
            "errors": sum(scan["status"] == ScanRun.Status.ERROR for scan in recent_scans),
        },
        "jobs": jobs,
        "conflicts_by_reason": {
            reason: conflict_reasons.get(reason, 0)
            for reason, _label in Conflict.Reason.choices
        },
        "average_conflict_resolution_hours_30d": round(
            sum(resolution_hours) / len(resolution_hours), 2
        )
        if resolution_hours
        else None,
        "storage": {
            "saves_bytes": storage_summary["saves_usage"].total_bytes,
            "snapshots_bytes": storage_summary["snapshots_usage"].total_bytes,
            "media_bytes": storage_summary["media_usage"].total_bytes,
            "database_bytes": storage_summary["db_usage"].total_bytes,
            "cache_bytes": measure_directory(Path(settings.CACHE_DIR)).total_bytes,
            "saves_disk": storage_summary["saves_disk"],
            "data_disk": storage_summary["data_disk"],
        },
        "backup": {
            "status": backup_status,
            "age_hours": backup_age_hours(),
            "successful_age_hours": max(
                0.0, (now - backup_finished).total_seconds() / 3600
            )
            if backup_status and backup_status.get("status") == "ok" and backup_finished
            else None,
        },
        "snapshots": {
            "status": snapshot_status,
            "age_seconds": _age_seconds(snapshot_checked) if snapshot_checked else None,
        },
    }


def _directory_check(
    name: str,
    path: Path,
    *,
    required: bool = True,
    readable: bool = True,
    writable: bool = False,
) -> dict:
    try:
        exists = path.is_dir()
        can_read = exists and os.access(path, os.R_OK | os.X_OK)
        can_write = exists and os.access(path, os.W_OK)
    except OSError:
        exists = can_read = can_write = False

    ok = exists and (not readable or can_read) and (not writable or can_write)
    if not required and not exists:
        state = "unknown"
    else:
        state = "ok" if ok else "error"
    expected = "leitura/escrita" if writable else "leitura"
    return {
        "name": name,
        "status": state,
        "detail": (
            f"Diretório disponível com permissão esperada ({expected})."
            if ok
            else "Diretório ausente ou sem as permissões esperadas."
        ),
        "exists": exists,
        "readable": can_read,
        "writable": can_write,
    }


SCANNER_VERSION = "1.1.0"


def _webdav_check() -> dict:
    url = str(os.environ.get("WEBDAV_INTERNAL_URL", "") or "").strip()
    if not url:
        return {
            "name": "WebDAV",
            "status": "unknown",
            "auth_checked": False,
            "detail": "WEBDAV_INTERNAL_URL não configurada; conectividade não verificada.",
        }
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        return {
            "name": "WebDAV",
            "status": "error",
            "auth_checked": False,
            "detail": "WEBDAV_INTERNAL_URL inválida; configure um endpoint HTTP(S) sem credenciais.",
        }
    probe_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/", "", "")
    )
    user = str(getattr(settings, "WEBDAV_USER", "") or "").strip()
    passwd = str(getattr(settings, "WEBDAV_PASS", "") or "")
    auth_tuple = (user, passwd) if (user and passwd) else None
    try:
        response = requests.request(
            "OPTIONS" if auth_tuple else "GET",
            probe_url,
            auth=auth_tuple,
            timeout=(1.5, 1.5),
            allow_redirects=False,
            stream=True,
        )
        response.close()
    except requests.RequestException:
        return {
            "name": "WebDAV",
            "status": "error",
            "auth_checked": auth_tuple is not None,
            "detail": "Serviço WebDAV não respondeu; verifique o container e a rede interna.",
        }
    ok_status = response.status_code < 400 or (auth_tuple is None and response.status_code == 401)
    return {
        "name": "WebDAV",
        "status": "ok" if ok_status else "error",
        "auth_checked": auth_tuple is not None,
        "detail": (
            f"Endpoint respondeu com HTTP {response.status_code} "
            f"({'autenticação verificada' if auth_tuple else 'autenticação não testada'})."
        ),
        "http_status": response.status_code,
    }


def _client_sync_summary() -> dict:
    try:
        from saves.services.providers import read_all_client_statuses

        clients = read_all_client_statuses()
    except Exception:
        return {"total": 0, "online": 0, "errors": 0, "pending": 0}
    errors = sum(1 for c in clients if c.get("last_error"))
    pending = sum(int(c.get("pending_count") or 0) for c in clients)
    return {
        "total": len(clients),
        "online": sum(1 for c in clients if c.get("is_online")),
        "errors": errors,
        "pending": pending,
    }


def build_operational_report() -> dict:
    """Consolida saúde e métricas sem incluir caminhos absolutos ou segredos."""
    db_ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        db_ok = False

    saves_path = Path(settings.SAVES_ROOT)
    allow_restore = bool(settings.ALLOW_RESTORE)
    backup_dest = str(get_setting("BACKUP_DEST", settings.BACKUP_DEST) or "").strip() if db_ok else ""
    backup_required = bool(get_setting("BACKUP_REQUIRED", settings.BACKUP_REQUIRED)) if db_ok else bool(settings.BACKUP_REQUIRED)
    snapshot_verify_interval = int(
        get_setting("SNAPSHOT_VERIFY_INTERVAL_DAYS", settings.SNAPSHOT_VERIFY_INTERVAL_DAYS)
    ) if db_ok else int(settings.SNAPSHOT_VERIFY_INTERVAL_DAYS)
    checks = [
        {
            "name": "Painel",
            "status": "ok",
            "detail": "Esta página foi atendida pelo processo do painel.",
        },
        {
            "name": "Banco de dados",
            "status": "ok" if db_ok else "error",
            "detail": "Conexão e consulta simples concluídas."
            if db_ok
            else "Não foi possível consultar o banco de dados.",
        },
        _directory_check(
            "Diretório de saves",
            saves_path,
            writable=allow_restore,
        ),
        _directory_check(
            "Dados do painel",
            Path(settings.DATA_DIR),
            writable=True,
        ),
        _directory_check(
            "Snapshots",
            Path(settings.SNAPSHOT_ARCHIVE_DIR),
            writable=True,
        ),
        _directory_check(
            "Mídia",
            Path(settings.MEDIA_ROOT),
            required=False,
            writable=True,
        ),
        _directory_check(
            "Cache",
            Path(settings.CACHE_DIR),
            required=False,
            writable=True,
        ),
        _webdav_check(),
    ]

    heartbeat_age = scanner_heartbeat_age_seconds()
    scanner_alive = is_scanner_worker_alive()
    checks.append(
        {
            "name": "Scanner",
            "status": "ok" if scanner_alive else "error",
            "detail": f"Heartbeat há {heartbeat_age:.0f} s."
            if heartbeat_age is not None
            else "Heartbeat ausente.",
        }
    )

    metrics = collect_operational_metrics() if db_ok else None
    if metrics:
        last_scan = metrics["last_scan"]
        scan_age = metrics["last_success_scan_age_seconds"]
        scan_status = "ok"
        scan_detail = "Ainda não há uma varredura concluída com sucesso."
        if metrics["last_error_scan"] and (
            not metrics["last_success_scan"]
            or metrics["last_error_scan"].finished_at
            > metrics["last_success_scan"].finished_at
        ):
            scan_status = "error"
            scan_detail = "A última varredura terminou com erro."
        elif scan_age is not None:
            if scan_age > SCAN_DELAY_THRESHOLD_SECONDS:
                scan_status = "warning"
                scan_detail = f"Última varredura bem-sucedida há {scan_age / 60:.0f} min."
            else:
                scan_detail = f"Última varredura bem-sucedida há {scan_age / 60:.0f} min."
        if last_scan and last_scan.status == ScanRun.Status.RUNNING:
            active_age = _age_seconds(last_scan.started_at) or 0
            if active_age > SCAN_DELAY_THRESHOLD_SECONDS:
                scan_status = "warning"
                scan_detail = f"Varredura em execução há {active_age / 60:.0f} min; pode estar bloqueada."
        checks.append(
            {
                "name": "Última varredura",
                "status": scan_status,
                "detail": scan_detail,
            }
        )

        data_disk = metrics["storage"]["data_disk"]
        low_disk_bytes = int(float(settings.DISK_LOW_FREE_GB) * 1024**3)
        if data_disk is None:
            disk_status, disk_detail = "error", "Não foi possível consultar o espaço em disco dos dados."
        elif data_disk["free"] < low_disk_bytes:
            disk_status = "error"
            disk_detail = f"Pouco espaço livre nos dados: {data_disk['free'] / 1024**3:.2f} GiB."
        else:
            disk_status = "ok"
            disk_detail = f"{data_disk['free'] / 1024**3:.2f} GiB livres nos dados do painel."
        checks.append({"name": "Espaço em disco", "status": disk_status, "detail": disk_detail})

        total_pending = sum(job["pending"] for job in metrics["jobs"].values())
        oldest_pending = max(
            (job["oldest_pending_seconds"] for job in metrics["jobs"].values()),
            default=0,
        )
        if total_pending >= JOB_QUEUE_WARNING_COUNT or oldest_pending >= JOB_QUEUE_WARNING_AGE_SECONDS:
            queue_status = "warning"
            queue_detail = (
                f"Fila com {total_pending} job(s); espera mais antiga "
                f"de {oldest_pending / 60:.0f} min."
            )
        else:
            queue_status = "ok"
            queue_detail = f"Fila com {total_pending} job(s); sem acúmulo anormal."
        checks.append({"name": "Fila de jobs", "status": queue_status, "detail": queue_detail})

        backup = metrics["backup"]
        backup_status = backup["status"]
        if not backup_dest and not backup_required:
            state, detail = "unknown", "Backup externo não configurado (opcional)."
        elif not backup_dest:
            state, detail = "error", "Backup obrigatório, mas BACKUP_DEST está vazio."
        elif not backup_status:
            state, detail = "warning", "Nenhum resultado de backup foi registrado."
        elif backup_status.get("status") != "ok":
            state, detail = "error", "O último backup terminou com erro."
        else:
            age = backup["successful_age_hours"]
            limit = int(settings.BACKUP_MAX_AGE_HOURS)
            state = "warning" if age is None or (limit > 0 and age > limit) else "ok"
            detail = (
                "Backup concluído; idade ainda não pôde ser calculada."
                if age is None
                else f"Último backup válido há {age:.1f} h."
            )
        checks.append({"name": "Backup", "status": state, "detail": detail})

        snapshots = metrics["snapshots"]
        status_data = snapshots["status"]
        if snapshot_verify_interval == 0:
            state, detail = "unknown", "Verificação periódica de snapshots desativada."
        elif not status_data:
            state, detail = "warning", "Nenhuma verificação de snapshots registrada."
        elif status_data.get("status") != "ok" or status_data.get("ok") is False:
            state, detail = "error", "A última verificação de snapshots encontrou falhas."
        else:
            state, detail = "ok", "Última verificação de snapshots concluída sem falhas."
        checks.append({"name": "Integridade dos snapshots", "status": state, "detail": detail})

    ranks = {"error": 3, "warning": 2, "ok": 1, "unknown": 0}
    overall_status = max(checks, key=lambda check: ranks[check["status"]])["status"]
    safe_config = {
        "allow_restore": allow_restore,
        "saves_access_expected": "read/write" if allow_restore else "read-only",
        "backup_configured": bool(backup_dest),
        "backup_required": backup_required,
        "snapshot_verify_interval_days": snapshot_verify_interval,
        "metrics_token_configured": bool(settings.METRICS_TOKEN),
        "webdav_internal_url_configured": bool(
            str(os.environ.get("WEBDAV_INTERNAL_URL", "") or "").strip()
        ),
    }
    return {
        "generated_at": timezone.now(),
        "status": overall_status,
        "checks": checks,
        "metrics": metrics,
        "effective_config": safe_config,
        "webdav_status": next(
            (check["status"] for check in checks if check["name"] == "WebDAV"),
            "unknown",
        ),
    }
