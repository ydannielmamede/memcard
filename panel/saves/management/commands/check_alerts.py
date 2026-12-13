from django.core.management.base import BaseCommand

from saves.services.notifications import (
    check_low_disk_alert,
    check_stale_sync_alert,
    notify_open_conflicts,
)


class Command(BaseCommand):
    help = "Envia alertas (Telegram/Discord/ntfy) sobre conflitos, inatividade e espaço em disco."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Ignora cooldowns ao verificar inatividade e espaço em disco.",
        )

    def handle(self, *args, **options):
        conflicts_sent = notify_open_conflicts()
        stale_sent = check_stale_sync_alert(force=options["force"])
        disk_sent = check_low_disk_alert(force=options["force"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Alertas verificados: {conflicts_sent} conflito(s) notificado(s), "
                f"inatividade={'enviado' if stale_sent else 'não necessário'}, "
                f"disco={'enviado' if disk_sent else 'OK'}."
            )
        )
