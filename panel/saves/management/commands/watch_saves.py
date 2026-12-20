from __future__ import annotations

import logging
import signal
import threading
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connections

from saves.models import AuditEvent, ScanRun
from saves.services.audit import record_audit
from saves.services.covers import fetch_missing_covers
from saves.services.jobs import (
    maybe_enqueue_periodic_snapshot_verification,
    maybe_enqueue_scheduled_backup,
    process_pending_jobs,
    recover_stale_running_jobs,
)
from saves.services.maintenance import (
    check_backup_stale_alert,
    run_periodic_db_maintenance,
)
from saves.services.notifications import (
    check_low_disk_alert,
    check_stale_sync_alert,
    notify_open_conflicts,
    notify_scan_error,
    send_weekly_summary,
)
from saves.services.retention import prune_old_versions
from saves.services.scanner import scan_saves
from saves.services.watcher import watch_saves_loop

logger = logging.getLogger(__name__)


def _touch_scanner_heartbeat() -> None:
    try:
        hb = Path(settings.DATA_DIR) / ".scanner-heartbeat"
        hb.parent.mkdir(parents=True, exist_ok=True)
        hb.touch()
    except OSError:
        pass


class Command(BaseCommand):
    help = (
        "Monitora SAVES_ROOT quase em tempo real (inotify com debounce) "
        "combinado com varredura periódica de manutenção."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            type=str,
            default=None,
            help="Diretório alternativo para monitorar (padrão: settings.SAVES_ROOT).",
        )
        parser.add_argument(
            "--debounce",
            type=float,
            default=None,
            help="Segundos de debounce após alterações no disco (padrão: SCAN_DEBOUNCE_SECONDS).",
        )
        parser.add_argument(
            "--interval",
            type=float,
            default=300.0,
            help="Intervalo (segundos) da varredura periódica completa/manutenção (padrão: 300).",
        )
        parser.add_argument(
            "--fetch-covers",
            action="store_true",
            help="Busca capas ausentes no SteamGridDB.",
        )
        parser.add_argument(
            "--prune",
            action="store_true",
            help="Aplica retenção e GC de snapshots órfãos no ciclo periódico.",
        )
        parser.add_argument(
            "--notify",
            action="store_true",
            help="Envia alertas de conflito no Telegram.",
        )
        parser.add_argument(
            "--check-alerts",
            action="store_true",
            help="Verifica alerta de inatividade de sync (respeitando cooldown).",
        )

    def handle(self, *args, **options):
        root = Path(options["path"]).resolve() if options["path"] else Path(settings.SAVES_ROOT).resolve()
        debounce = (
            options["debounce"]
            if options["debounce"] is not None
            else settings.SCAN_DEBOUNCE_SECONDS
        )
        interval = options["interval"]

        stop_event = threading.Event()

        def _handle_signal(signum, _frame):
            self.stdout.write(f"Sinal {signum} recebido; encerrando monitor de saves...")
            stop_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handle_signal)
            except ValueError:
                pass

        def run_maintenance(label: str) -> None:
            _touch_scanner_heartbeat()
            connections.close_all()
            run = scan_saves(root=root, skip_if_locked=True)
            if run is not None:
                self.stdout.write(
                    f"[{label}] Varredura #{run.pk}: {run.files_seen} vistos, "
                    f"{run.new_versions} novas versões, {run.conflicts_opened} conflitos."
                )
                if run.status == ScanRun.Status.ERROR and options["notify"]:
                    notify_scan_error(run)
            if options["fetch_covers"]:
                downloaded, checked = fetch_missing_covers()
                if downloaded:
                    self.stdout.write(
                        f"[{label}] Capas: {downloaded} baixada(s) de {checked} verificada(s)."
                    )
            if options["prune"]:
                report = prune_old_versions(gc_orphans=False)
                if report.versions_pruned:
                    record_audit(
                        None,
                        AuditEvent.Action.STORAGE_MAINTENANCE,
                        target="retention_worker",
                        detail=(
                            f"{report.versions_pruned} versão(ões), "
                            f"{report.blobs_deleted} blob(s) de versões antigas removidos."
                        ),
                    )
                    self.stdout.write(
                        f"[{label}] Retenção: {report.versions_pruned} podada(s), "
                        f"{report.blobs_deleted} blob(s) de versões antigas removidos."
                    )
            if options["notify"]:
                sent = notify_open_conflicts()
                if sent:
                    self.stdout.write(f"[{label}] Alertas: {sent} conflito(s) notificado(s).")
            if options["check_alerts"]:
                if check_stale_sync_alert():
                    self.stdout.write(f"[{label}] Alerta de inatividade enviado.")
                if check_low_disk_alert():
                    self.stdout.write(f"[{label}] Alerta de espaço em disco baixo enviado.")
                if check_backup_stale_alert():
                    self.stdout.write(f"[{label}] Alerta de atraso/falha de backup enviado.")
                if send_weekly_summary():
                    self.stdout.write(f"[{label}] Resumo semanal enviado.")
            maint = run_periodic_db_maintenance()
            if maint.get("ran"):
                self.stdout.write(
                    f"[{label}] Manutenção DB: {maint['scan_runs_deleted']} ScanRun(s) antigo(s) removido(s), "
                    f"PRAGMA optimize={maint['sqlite_optimized']}."
                )
            _touch_scanner_heartbeat()

        def on_change(paths: list[str]) -> None:
            _touch_scanner_heartbeat()
            connections.close_all()
            self.stdout.write(
                f"[inotify] Alteração detectada ({len(paths)} arquivo(s)); disparando varredura..."
            )
            run = scan_saves(root=root, skip_if_locked=True)
            if run is not None:
                self.stdout.write(
                    f"[inotify] Varredura #{run.pk}: {run.new_versions} novas versões, "
                    f"{run.conflicts_opened} conflitos."
                )
                if run.status == ScanRun.Status.ERROR and options["notify"]:
                    notify_scan_error(run)
            if options["notify"]:
                notify_open_conflicts()
            if options["fetch_covers"]:
                fetch_missing_covers(limit=10)
            _touch_scanner_heartbeat()

        def heartbeat_and_jobs_worker() -> None:
            ticks = 0
            while not stop_event.wait(timeout=2.0):
                ticks += 1
                if ticks % 15 == 0:
                    _touch_scanner_heartbeat()
                if ticks % 30 == 0:
                    try:
                        recovered = recover_stale_running_jobs()
                        if recovered:
                            self.stdout.write(f"[jobs] {recovered} job(s) reenfileirado(s) por lease expirado.")
                    except Exception:
                        logger.exception("Erro ao recuperar jobs expirados")
                    try:
                        if maybe_enqueue_periodic_snapshot_verification():
                            self.stdout.write("[jobs] Verificação periódica de snapshots enfileirada.")
                    except Exception:
                        logger.exception("Falha ao agendar verificação periódica de snapshots")
                    try:
                        if maybe_enqueue_scheduled_backup():
                            self.stdout.write("[jobs] Backup externo agendado enfileirado.")
                    except Exception:
                        logger.exception("Falha ao agendar backup externo automático")
                try:
                    connections.close_all()
                    processed = process_pending_jobs(limit=5)
                    if processed:
                        self.stdout.write(
                            f"[jobs] {processed} job(s) persistente(s) processado(s)."
                        )
                        _touch_scanner_heartbeat()
                except Exception:
                    logger.exception("Erro ao processar fila BackgroundJob")

        # Varredura inicial ao subir + thread de heartbeat/fila de jobs para Docker healthcheck
        _touch_scanner_heartbeat()
        recovered = recover_stale_running_jobs()
        if recovered:
            self.stdout.write(f"[jobs] {recovered} job(s) reenfileirado(s) após reinício.")
        hb_thread = threading.Thread(
            target=heartbeat_and_jobs_worker, name="memcard-heartbeat-jobs", daemon=True
        )
        hb_thread.start()
        run_maintenance("startup")

        watch_saves_loop(
            root,
            on_change=on_change,
            on_periodic=lambda: run_maintenance("periodic"),
            debounce_seconds=debounce,
            periodic_interval=interval,
            stop_event=stop_event,
        )
