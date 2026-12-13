from django.core.management.base import BaseCommand

from saves.services.notifications import check_stale_sync_alert, notify_open_conflicts


class Command(BaseCommand):
    help = "Envia alertas no Telegram sobre conflitos abertos e inatividade de sync (Fase 9)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Ignora o cooldown (STALE_SYNC_COOLDOWN_HOURS) ao verificar inatividade.",
        )

    def handle(self, *args, **options):
        conflicts_sent = notify_open_conflicts()
        stale_sent = check_stale_sync_alert(force=options["force"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Alertas verificados: {conflicts_sent} conflito(s) notificado(s), "
                f"alerta de inatividade={'enviado' if stale_sent else 'não necessário'}."
            )
        )
