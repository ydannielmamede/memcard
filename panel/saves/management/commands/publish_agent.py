from django.core.management.base import BaseCommand

from saves.services.providers import (
    publish_pc_sync_agent_to_pc,
    publish_switch_sync_agent_to_jksv,
)


class Command(BaseCommand):
    help = (
        "Publica switch-pc-sync.py em /jksv/.memcard-agent/ e pc-save-sync.py em /pc/.memcard-agent/ "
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

        ok_pc, method_pc, meta_pc = publish_pc_sync_agent_to_pc(
            origin=options["origin"] or None,
            retries=max(1, int(options["retries"])),
        )
        if ok_pc:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Agente PC v{meta_pc['version']} ({meta_pc['sha256'][:12]}) publicado em "
                    f"/pc/.memcard-agent/ via {method_pc}."
                )
            )
