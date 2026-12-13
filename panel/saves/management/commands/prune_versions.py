from django.core.management.base import BaseCommand

from saves.services.retention import prune_old_versions


class Command(BaseCommand):
    help = "Aplica a política de retenção aos snapshots antigos (Fase 9)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-saves",
            type=int,
            default=None,
            help="Quantidade de versões de saves de bateria (.srm) a manter por arquivo.",
        )
        parser.add_argument(
            "--keep-states",
            type=int,
            default=None,
            help="Quantidade de versões de save states a manter por arquivo.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Apenas simula sem apagar arquivos ou atualizar o banco.",
        )
        parser.add_argument(
            "--gc-orphans",
            action="store_true",
            help="Também remove blobs órfãos em SNAPSHOT_ARCHIVE_DIR sem SaveVersion associada.",
        )

    def handle(self, *args, **options):
        report = prune_old_versions(
            keep_saves=options["keep_saves"],
            keep_states=options["keep_states"],
            dry_run=options["dry_run"],
            gc_orphans=options["gc_orphans"],
        )
        prefix = "[DRY-RUN] " if options["dry_run"] else ""
        extra = ""
        if options["gc_orphans"]:
            extra = (
                f" | GC órfãos: {report.orphan_blobs_deleted} blob(s), "
                f"{report.orphan_bytes_freed} bytes."
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}Retenção concluída: {report.versions_pruned} versão(ões) podada(s), "
                f"{report.blobs_deleted} snapshot(s) removido(s), "
                f"{report.bytes_freed} bytes liberados.{extra}"
            )
        )
