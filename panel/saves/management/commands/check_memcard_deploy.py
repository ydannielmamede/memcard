from django.core.management.base import BaseCommand

from saves.services.deployment_diagnostics import get_deployment_diagnostics


class Command(BaseCommand):
    help = "Exibe diagnósticos de segurança da configuração de deployment do MemCard."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fail-on-critical",
            action="store_true",
            help="Retorna código diferente de zero se houver diagnóstico crítico.",
        )

    def handle(self, *args, **options):
        diagnostics = get_deployment_diagnostics()
        if not diagnostics:
            self.stdout.write(self.style.SUCCESS("Nenhum problema de deployment detectado."))
            return

        styles = {
            "critical": self.style.ERROR,
            "warning": self.style.WARNING,
            "info": self.style.NOTICE,
        }
        for item in diagnostics:
            style = styles.get(item["severity"], self.style.WARNING)
            self.stdout.write(style(f"[{item['severity'].upper()}] {item['message']}"))

        if options["fail_on_critical"] and any(
            item["severity"] == "critical" for item in diagnostics
        ):
            from django.core.management.base import CommandError

            raise CommandError("Há diagnósticos críticos de deployment.")
