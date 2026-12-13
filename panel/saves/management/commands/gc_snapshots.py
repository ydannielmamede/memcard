from django.core.management.base import BaseCommand

from saves.services.retention import gc_orphan_snapshots


class Command(BaseCommand):
    help = "Remove snapshots órfãos em SNAPSHOT_ARCHIVE_DIR sem nenhuma SaveVersion no banco."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Apenas simula e informa quantos blobs órfãos seriam removidos.",
        )

    def handle(self, *args, **options):
        report = gc_orphan_snapshots(dry_run=options["dry_run"])
        prefix = "[DRY-RUN] " if options["dry_run"] else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}GC de snapshots concluído: {report.blobs_scanned} verificado(s), "
                f"{report.blobs_deleted} órfão(s) removido(s), "
                f"{report.bytes_freed} bytes liberados, "
                f"{report.empty_dirs_removed} diretório(s) vazio(s)."
            )
        )
