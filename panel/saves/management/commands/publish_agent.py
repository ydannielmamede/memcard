from django.core.management.base import BaseCommand

from saves.services.providers import publish_switch_sync_agent_to_jksv


class Command(BaseCommand):
    help = (
        "Publica switch-pc-sync.py e version.json em /jksv/.memcard-agent/ "
        "para auto-atualização automática dos agentes nos PCs/handhelds/Android."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--origin",
            type=str,
            default="",
            help="URL base opcional do WebDAV (ex.: http://webdav:8080).",
        )
        parser.add_argument(
            "--retries",
            type=int,
            default=3,
            help="Número de tentativas via WebDAV caso o container ainda esteja subindo (padrão: 3).",
        )

    def handle(self, *args, **options):
        ok, method, meta = publish_switch_sync_agent_to_jksv(
            origin=options["origin"] or None,
            retries=max(1, int(options["retries"])),
        )
        if ok:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Agente v{meta['version']} ({meta['sha256'][:12]}) publicado em "
                    f"/jksv/.memcard-agent/ via {method}."
                )
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Não foi possível publicar /jksv/.memcard-agent/ agora "
                    "(verifique SAVES_MOUNT_MODE ou conectividade com o WebDAV)."
                )
            )
