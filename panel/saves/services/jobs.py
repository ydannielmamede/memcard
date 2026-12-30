from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import OperationalError, ProgrammingError, connections, models, transaction
from django.utils import timezone

from saves.models import AuditEvent, BackgroundJob, Game
from saves.services.audit import record_audit
from saves.services.covers import fetch_cover_for_game, fetch_missing_covers
from saves.services.maintenance import run_external_backup, verify_snapshots
from saves.services.notifications import check_stale_sync_alert, notify_open_conflicts
from saves.services.redaction import redact_sensitive_text
from saves.services.retention import prune_old_versions
from saves.services.runtime_settings import get_setting
from saves.services.scanner import is_scan_locked, scan_saves

logger = logging.getLogger(__name__)

SCANNER_HEARTBEAT_MAX_AGE_SECONDS = 120
JOB_LEASE_SECONDS = 1800
JOB_RETRY_POLICIES = {
    "scan": 2,
    "fetch_cover": 2,
    "fetch_covers_all": 2,
    "prune": 1,
    "verify_snapshots": 2,
    "backup": 2,
}


def scanner_heartbeat_age_seconds() -> float | None:
    hb = Path(settings.DATA_DIR) / ".scanner-heartbeat"
    try:
        if not hb.is_file():
            return None
        return max(0.0, time.time() - hb.stat().st_mtime)
    except OSError:
        return None


def is_scanner_worker_alive() -> bool:
    age = scanner_heartbeat_age_seconds()
    return age is not None and age < SCANNER_HEARTBEAT_MAX_AGE_SECONDS


def is_scan_active() -> bool:
    """Retorna True se há um job de varredura ativo/pendente ou o lock de scan está ocupado."""
    try:
        if BackgroundJob.objects.filter(
            job_type=BackgroundJob.JobType.SCAN,
            status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING],
        ).exists():
            return True
    except (OperationalError, ProgrammingError):
        pass
    return is_scan_locked()


def _update_job_progress(job_id: int, pct: int, message: str) -> None:
    clamped = max(0, min(100, int(pct)))
    now = timezone.now()
    try:
        BackgroundJob.objects.filter(pk=job_id).update(
            progress_pct=clamped,
            progress_message=(message or "")[:255],
            heartbeat_at=now,
            lease_until=now + timedelta(seconds=JOB_LEASE_SECONDS),
        )
    except (OperationalError, ProgrammingError):
        pass


def execute_job(job: BackgroundJob) -> BackgroundJob:
    """Executa um BackgroundJob já marcado como RUNNING e grava resultado final."""
    job_started = time.monotonic()
    queue_seconds = (
        max(0.0, (job.started_at - job.created_at).total_seconds())
        if job.started_at
        else None
    )
    try:
        payload = json.loads(job.payload_json or "{}")
        if not isinstance(payload, dict):
            payload = {}
    except ValueError:
        payload = {}

    def progress(pct: int, msg: str) -> None:
        _update_job_progress(job.pk, pct, msg)

    try:
        summary = ""
        if job.job_type == BackgroundJob.JobType.SCAN:
            progress(10, "Executando varredura de saves...")
            run = scan_saves(
                full=bool(payload.get("full", False)),
                skip_if_locked=True,
            )
            if run is None:
                summary = "Varredura ignorada (outra execução já estava ativa)."
            else:
                if payload.get("fetch_covers"):
                    progress(65, "Buscando capas ausentes...")
                    fetch_missing_covers()
                if payload.get("prune"):
                    progress(80, "Aplicando política de retenção...")
                    rep = prune_old_versions(
                        gc_orphans=bool(payload.get("gc_orphans", False))
                    )
                    record_audit(
                        None,
                        AuditEvent.Action.STORAGE_MAINTENANCE,
                        target="retention_job",
                        detail=(
                            f"Job #{job.pk}: {rep.versions_pruned} versão(ões), "
                            f"{rep.blobs_deleted} blob(s) removidos."
                        ),
                    )
                if payload.get("notify"):
                    progress(90, "Enviando alertas de conflito...")
                    notify_open_conflicts()
                if payload.get("check_alerts"):
                    check_stale_sync_alert()
                if run.status == run.Status.ERROR:
                    raise RuntimeError(run.error_message or "Erro na varredura.")
                summary = (
                    f"Varredura #{run.pk}: {run.files_seen} arquivos vistos, "
                    f"{run.new_versions} nova(s) versão(ões), "
                    f"{run.conflicts_opened} novo(s) conflito(s)."
                )

        elif job.job_type == BackgroundJob.JobType.FETCH_COVER:
            game_id = int(payload.get("game_id", 0))
            force = bool(payload.get("force", True))
            progress(20, f"Buscando capa para jogo #{game_id}...")
            game = Game.objects.filter(pk=game_id).first()
            if game is None:
                raise ValueError(f"Jogo #{game_id} não encontrado.")
            ok = fetch_cover_for_game(game, force=force)
            summary = (
                f"Capa atualizada para {game.name}."
                if ok
                else f"Nenhuma capa encontrada no SteamGridDB para {game.name}."
            )

        elif job.job_type == BackgroundJob.JobType.FETCH_COVERS_ALL:
            limit = int(payload.get("limit", 30))
            progress(15, "Buscando capas ausentes no SteamGridDB...")
            downloaded, checked = fetch_missing_covers(limit=limit)
            summary = f"{downloaded} capa(s) baixada(s) de {checked} jogo(s) verificado(s)."

        elif job.job_type == BackgroundJob.JobType.PRUNE:
            progress(20, "Aplicando retenção e limpeza de snapshots...")
            rep = prune_old_versions(
                keep_saves=payload.get("keep_saves"),
                keep_states=payload.get("keep_states"),
                dry_run=False,
                gc_orphans=bool(payload.get("gc_orphans", False)),
            )
            freed = rep.bytes_freed + rep.orphan_bytes_freed
            summary = (
                f"{rep.versions_pruned} versão(ões) podada(s), "
                f"{rep.blobs_deleted + rep.orphan_blobs_deleted} blob(s) removido(s) ({freed} B)."
            )

        elif job.job_type == BackgroundJob.JobType.VERIFY_SNAPSHOTS:
            rep = verify_snapshots(
                progress_cb=progress,
                notify=bool(payload.get("notify", True)),
            )
            summary = rep.get("summary") or (
                f"{rep['blobs_checked']} snapshot(s) verificado(s): "
                f"{rep['blobs_ok']} OK, {rep['corrupt_count']} corrompido(s), "
                f"{rep['missing_count']} ausente(s), em "
                f"{rep.get('duration_seconds', 0):.2f}s."
            )
            if not rep["ok"] and not rep.get("skipped"):
                raise RuntimeError(summary)

        elif job.job_type == BackgroundJob.JobType.BACKUP:
            rep = run_external_backup(progress_cb=progress)
            summary = f"Backup externo concluído para {rep.get('dest', '')}."

        else:
            raise ValueError(f"Tipo de job desconhecido: {job.job_type}")

        job.status = BackgroundJob.Status.OK
        job.progress_pct = 100
        job.progress_message = "Concluído"
        job.result_summary = summary
        job.error_message = ""
        job.finished_at = timezone.now()
        job.heartbeat_at = timezone.now()
        job.lease_until = None
        job.save(
            update_fields=[
                "status",
                "progress_pct",
                "progress_message",
                "result_summary",
                "error_message",
                "heartbeat_at",
                "lease_until",
                "finished_at",
            ]
        )
        logger.info(
            "Background job finished.",
            extra={
                "event": "job.finished",
                "job_id": job.pk,
                "job_type": job.job_type,
                "status": job.status,
                "duration_seconds": round(time.monotonic() - job_started, 3),
                "queue_seconds": round(queue_seconds, 3) if queue_seconds is not None else None,
            },
        )
        if job.job_type in {
            BackgroundJob.JobType.PRUNE,
            BackgroundJob.JobType.VERIFY_SNAPSHOTS,
            BackgroundJob.JobType.BACKUP,
        }:
            record_audit(
                None,
                AuditEvent.Action.STORAGE_MAINTENANCE,
                target=job.job_type,
                detail=f"Job #{job.pk} concluído: {summary}",
            )
    except Exception as exc:
        safe_error = redact_sensitive_text(exc)
        logger.warning(
            "Background job failed.",
            extra={
                "event": "job.failed",
                "job_id": job.pk,
                "job_type": job.job_type,
                "status": BackgroundJob.Status.ERROR,
                "duration_seconds": round(time.monotonic() - job_started, 3),
                "queue_seconds": round(queue_seconds, 3) if queue_seconds is not None else None,
            },
        )
        now = timezone.now()
        if job.attempts < job.max_attempts:
            job.status = BackgroundJob.Status.PENDING
            job.progress_pct = 0
            job.progress_message = f"Retry {job.attempts}/{job.max_attempts} após {exc.__class__.__name__}"
            job.error_message = safe_error[:2000]
            job.last_error_kind = exc.__class__.__name__[:80]
            job.started_at = None
            job.heartbeat_at = now
            job.lease_until = None
            job.finished_at = None
            job.save(
                update_fields=[
                    "status", "progress_pct", "progress_message", "error_message",
                    "last_error_kind", "started_at", "heartbeat_at", "lease_until", "finished_at",
                ]
            )
        else:
            job.status = BackgroundJob.Status.ERROR
            job.progress_pct = 100
            job.progress_message = "Erro"
            job.error_message = safe_error[:2000]
            job.last_error_kind = exc.__class__.__name__[:80]
            job.heartbeat_at = now
            job.lease_until = None
            job.finished_at = now
            job.save(
                update_fields=[
                    "status", "progress_pct", "progress_message", "error_message",
                    "last_error_kind", "heartbeat_at", "lease_until", "finished_at",
                ]
            )
        if job.status == BackgroundJob.Status.ERROR and job.job_type in {
            BackgroundJob.JobType.PRUNE,
            BackgroundJob.JobType.VERIFY_SNAPSHOTS,
            BackgroundJob.JobType.BACKUP,
        }:
            record_audit(
                None,
                AuditEvent.Action.STORAGE_MAINTENANCE,
                target=job.job_type,
                detail=f"Job #{job.pk} falhou: {safe_error[:1500]}",
            )
    return job


def recover_stale_running_jobs() -> int:
    """Re-enfileira jobs presos ou cujo lease/heartbeat expirou."""
    now = timezone.now()
    stale_cutoff = now - timedelta(seconds=JOB_LEASE_SECONDS)
    try:
        qs = BackgroundJob.objects.filter(status=BackgroundJob.Status.RUNNING).filter(
            models.Q(lease_until__isnull=True, heartbeat_at__isnull=True)
            | models.Q(lease_until__lte=now)
            | models.Q(heartbeat_at__lt=stale_cutoff)
        )
        count = qs.count()
        qs.update(
            status=BackgroundJob.Status.PENDING,
            started_at=None,
            heartbeat_at=None,
            lease_until=None,
            progress_pct=0,
            progress_message="Reenfileirado após expiração do lease",
        )
        return count
    except (OperationalError, ProgrammingError):
        return 0


def process_pending_jobs(*, limit: int = 10) -> int:
    """Consome e executa jobs pendentes da fila persistente `BackgroundJob`."""
    processed = 0
    for _ in range(max(1, limit)):
        pending = (
            BackgroundJob.objects.filter(status=BackgroundJob.Status.PENDING)
            .order_by("created_at", "id")
            .first()
        )
        if pending is None:
            break
        now = timezone.now()
        claimed = BackgroundJob.objects.filter(
            pk=pending.pk,
            status=BackgroundJob.Status.PENDING,
        ).update(
            status=BackgroundJob.Status.RUNNING,
            started_at=now,
            heartbeat_at=now,
            lease_until=now + timedelta(seconds=JOB_LEASE_SECONDS),
            attempts=models.F("attempts") + 1,
            progress_pct=5,
            progress_message="Iniciando...",
        )
        if not claimed:
            continue
        pending.refresh_from_db()
        execute_job(pending)
        processed += 1
    return processed


def maybe_enqueue_periodic_snapshot_verification() -> bool:
    """Enfileira a verificação vencida sem executar leituras de disco no watcher."""
    interval_days = max(
        0, int(get_setting("SNAPSHOT_VERIFY_INTERVAL_DAYS", 0))
    )
    if interval_days == 0:
        return False

    from saves.services.maintenance import read_snapshot_verify_status

    status = read_snapshot_verify_status() or {}
    if status.get("status") == "running":
        due = True
    else:
        raw_checked = status.get("checked_at") or status.get("finished_at")
        try:
            checked_at = datetime.fromisoformat(str(raw_checked).replace("Z", "+00:00"))
            if checked_at.tzinfo is None:
                checked_at = timezone.make_aware(checked_at)
            due = timezone.now() - checked_at >= timedelta(days=interval_days)
        except (TypeError, ValueError):
            due = True

    if not due:
        return False

    started, _message, _job = enqueue_job(
        BackgroundJob.JobType.VERIFY_SNAPSHOTS,
        {"notify": True, "scheduled": True},
        async_mode=True,
        dedupe_running=True,
    )
    return started


def maybe_enqueue_scheduled_backup() -> bool:
    """Enfileira backup externo periódico conforme BACKUP_SCHEDULE_HOURS sem exigir crontab/SSH."""
    schedule_hours = max(
        0,
        int(get_setting("BACKUP_SCHEDULE_HOURS", getattr(settings, "BACKUP_SCHEDULE_HOURS", 0))),
    )
    dest = str(get_setting("BACKUP_DEST", "") or "").strip()
    if schedule_hours == 0 or not dest:
        return False

    if BackgroundJob.objects.filter(
        job_type=BackgroundJob.JobType.BACKUP,
        status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING],
    ).exists():
        return False

    from saves.services.maintenance import read_backup_status

    now = timezone.now()
    status = read_backup_status()
    if status:
        raw_ts = str(status.get("finished_at") or status.get("started_at") or "").strip()
        try:
            last_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if last_ts.tzinfo is None:
                last_ts = timezone.make_aware(last_ts)
            interval_h = (
                schedule_hours
                if str(status.get("status") or "").lower() == "ok"
                else max(1, min(schedule_hours, 6))
            )
            due = now - last_ts >= timedelta(hours=interval_h)
        except (TypeError, ValueError):
            due = True
    else:
        recent_job = (
            BackgroundJob.objects.filter(
                job_type=BackgroundJob.JobType.BACKUP,
                created_at__gte=now - timedelta(hours=1),
            ).exists()
        )
        due = not recent_job

    if not due:
        return False

    started, _message, _job = enqueue_job(
        BackgroundJob.JobType.BACKUP,
        {"scheduled": True},
        async_mode=True,
        dedupe_running=True,
    )
    return started


def _run_job_in_fallback_thread(job_id: int) -> None:
    try:
        connections.close_all()
        now = timezone.now()
        claimed = BackgroundJob.objects.filter(
            pk=job_id, status=BackgroundJob.Status.PENDING
        ).update(
            status=BackgroundJob.Status.RUNNING,
            started_at=now,
            heartbeat_at=now,
            lease_until=now + timedelta(seconds=JOB_LEASE_SECONDS),
            attempts=models.F("attempts") + 1,
            progress_pct=5,
            progress_message="Iniciando...",
        )
        if not claimed:
            return
        job = BackgroundJob.objects.filter(pk=job_id).first()
        if job is not None:
            execute_job(job)
    except Exception:
        logger.exception("Erro na thread fallback do BackgroundJob #%s", job_id)
    finally:
        connections.close_all()


def enqueue_job(
    job_type: str,
    payload: dict | None = None,
    *,
    async_mode: bool | None = None,
    dedupe_running: bool = True,
) -> tuple[bool, str, BackgroundJob | None]:
    """Cria um BackgroundJob persistente e executa via memcard-scanner (ou fallback local/síncrono)."""
    data = payload or {}
    serialized = json.dumps(data, sort_keys=True, ensure_ascii=False)

    if dedupe_running:
        existing = BackgroundJob.objects.filter(
            job_type=job_type,
            status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING],
        )
        if job_type == BackgroundJob.JobType.FETCH_COVER:
            existing = existing.filter(payload_json=serialized)
        if existing.exists():
            return False, "Já existe uma tarefa igual na fila ou em execução.", existing.first()

    job = BackgroundJob.objects.create(
        job_type=job_type,
        status=BackgroundJob.Status.PENDING,
        payload_json=serialized,
        max_attempts=JOB_RETRY_POLICIES.get(str(job_type), 1),
        progress_pct=0,
        progress_message="Na fila...",
    )

    use_async = (
        bool(get_setting("SCAN_ASYNC_ENABLED", True))
        if async_mode is None
        else async_mode
    )

    if not use_async:
        now = timezone.now()
        BackgroundJob.objects.filter(pk=job.pk).update(
            status=BackgroundJob.Status.RUNNING,
            started_at=now,
            heartbeat_at=now,
            lease_until=now + timedelta(seconds=JOB_LEASE_SECONDS),
            attempts=models.F("attempts") + 1,
            progress_pct=5,
            progress_message="Executando...",
        )
        job.refresh_from_db()
        execute_job(job)
        if job.status == BackgroundJob.Status.OK:
            return True, job.result_summary or "Tarefa concluída.", job
        return False, f"Erro: {job.error_message}", job

    # Se o container memcard-scanner estiver vivo, ele drena a fila persistente automaticamente.
    # Caso contrário (dev local / container único), dispara thread leve local para processar.
    if not is_scanner_worker_alive():
        thread = threading.Thread(
            target=_run_job_in_fallback_thread,
            args=(job.pk,),
            name=f"memcard-job-{job.pk}",
            daemon=True,
        )
        # The worker opens another connection and must see the committed row.
        transaction.on_commit(thread.start)

    return (
        True,
        f"Tarefa #{job.pk} ({job.get_job_type_display()}) enfileirada em segundo plano.",
        job,
    )


def enqueue_scan(
    *,
    full: bool = False,
    notify: bool = False,
    prune: bool = False,
    fetch_covers: bool = False,
    check_alerts: bool = False,
    async_mode: bool | None = None,
) -> tuple[bool, str]:
    """Compat wrapper: enfileira varredura na fila persistente `BackgroundJob`."""
    if is_scan_locked():
        return False, "Já existe uma varredura em andamento."

    started, msg, _job = enqueue_job(
        BackgroundJob.JobType.SCAN,
        {
            "full": full,
            "notify": notify,
            "prune": prune,
            "fetch_covers": fetch_covers,
            "check_alerts": check_alerts,
        },
        async_mode=async_mode,
        dedupe_running=True,
    )
    if not started:
        return False, "Já existe uma varredura em andamento."
    if async_mode is False or not bool(get_setting("SCAN_ASYNC_ENABLED", True)):
        return True, msg
    kind_label = "completa (--full)" if full else "incremental"
    return (
        True,
        f"Varredura {kind_label} enfileirada em segundo plano. Acompanhe o progresso em Varreduras.",
    )


def enqueue_cover_fetch(
    game_id: int,
    *,
    force: bool = True,
    async_mode: bool | None = None,
) -> tuple[bool, str]:
    """Compat wrapper: enfileira busca de capa de um jogo na fila persistente `BackgroundJob`."""
    started, msg, _job = enqueue_job(
        BackgroundJob.JobType.FETCH_COVER,
        {"game_id": game_id, "force": force},
        async_mode=async_mode,
        dedupe_running=True,
    )
    if not started:
        return False, "Já existe uma busca de capa em andamento para este jogo."
    if async_mode is False or not bool(get_setting("SCAN_ASYNC_ENABLED", True)):
        ok = "Capa atualizada" in msg
        return ok, msg
    return (
        True,
        "Busca de capa enfileirada em segundo plano. Recarregue a página em alguns segundos.",
    )
