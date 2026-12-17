from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from saves.models import AuditEvent, ScanRun
from saves.services.audit import record_audit
from saves.services.covers import fetch_missing_covers
from saves.services.notifications import (
    check_low_disk_alert,
    check_stale_sync_alert,
    notify_open_conflicts,
    notify_scan_error,
)
from saves.services.retention import prune_old_versions
from saves.services.scanner import scan_saves


class Command(BaseCommand):
    help = "Varre o diretório de saves, registra novas versões e detecta conflitos."

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            type=str,
            default=None,
            help="Caminho alternativo para varrer (padrão: settings.SAVES_ROOT).",
        )
        parser.add_argument(
            "--full",
            action="store_true",
            help="Recalcula SHA-256 de todos os arquivos mesmo sem mudança de mtime/tamanho.",
        )
        parser.add_argument(
            "--wait",
            action="store_true",
            help="Aguarda o lock caso já exista outra varredura em andamento.",
        )
        parser.add_argument(
            "--fetch-covers",
            action="store_true",
            help="Busca capas ausentes no SteamGridDB após a varredura.",
        )
        parser.add_argument(
            "--prune",
            action="store_true",
            help="Aplica a política de retenção após a varredura; GC de órfãos fica manual.",
        )
        parser.add_argument(
            "--notify",
            action="store_true",
            help="Envia alertas no Telegram para novos conflitos abertos.",
        )
        parser.add_argument(
            "--check-alerts",
            action="store_true",
            help="Verifica alerta de inatividade de sync (respeitando cooldown).",
        )

    def handle(self, *args, **options):
        root = Path(options["path"]).resolve() if options["path"] else None
        run = scan_saves(
            root=root,
            full=options["full"],
            wait_for_lock=options["wait"],
            skip_if_locked=not options["wait"],
        )

        if run is None:
            self.stdout.write(
                self.style.WARNING(
                    "Varredura ignorada: já existe outra execução em andamento."
                )
            )
            return

        if run.status == ScanRun.Status.ERROR:
            if options["notify"]:
                notify_scan_error(run)
            raise CommandError(f"Erro na varredura: {run.error_message}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Varredura #{run.pk} concluída: "
                f"{run.files_seen} arquivos vistos, "
                f"{run.files_skipped} ignorados (sem mudança), "
                f"{run.new_versions} novas versões, "
                f"{run.conflicts_opened} conflitos abertos."
            )
        )

        if options["fetch_covers"]:
            downloaded, checked = fetch_missing_covers()
            self.stdout.write(
                f"Capas: {downloaded} baixada(s) de {checked} jogo(s) verificado(s)."
            )

        if options["prune"]:
            report = prune_old_versions(gc_orphans=False)
            if report.versions_pruned or report.blobs_deleted:
                record_audit(
                    None,
                    AuditEvent.Action.STORAGE_MAINTENANCE,
                    target="retention_cli",
                    detail=(
                        f"{report.versions_pruned} versão(ões) podadas, "
                        f"{report.blobs_deleted} blob(s) removidos."
                    ),
                )
            self.stdout.write(
                f"Retenção: {report.versions_pruned} versão(ões) podada(s), "
                f"{report.blobs_deleted} snapshot(s) removido(s) ({report.bytes_freed} bytes)."
            )

        if options["notify"]:
            sent = notify_open_conflicts()
            if sent:
                self.stdout.write(f"Telegram: {sent} alerta(s) de conflito enviado(s).")

        if options["check_alerts"]:
            if check_stale_sync_alert():
                self.stdout.write("Alerta de inatividade de sync enviado.")
            if check_low_disk_alert():
                self.stdout.write("Alerta de espaço livre baixo enviado.")
