from django.core.management.base import BaseCommand, CommandError

from saves.models import AuditEvent
from saves.services.audit import record_audit
from saves.services.retention import gc_orphan_snapshots


class Command(BaseCommand):
    help = "Remove snapshots órfãos em SNAPSHOT_ARCHIVE_DIR sem nenhuma SaveVersion no banco."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Apenas simula e informa quantos blobs órfãos seriam removidos.",
        )
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Confirma a exclusão permanente dos blobs órfãos.",
        )

    def handle(self, *args, **options):
        if not options["dry_run"] and not options["confirm"]:
            raise CommandError(
                "Execute primeiro com --dry-run; para remover, repita com --confirm."
            )
        report = gc_orphan_snapshots(dry_run=options["dry_run"])
        prefix = "[DRY-RUN] " if options["dry_run"] else ""
        if not options["dry_run"]:
            record_audit(
                None,
                AuditEvent.Action.STORAGE_MAINTENANCE,
                target="snapshot_gc_cli",
                detail=(
                    f"{report.blobs_deleted} blob(s) órfão(s) removidos; "
                    f"{report.bytes_freed} bytes."
                ),
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}GC de snapshots concluído: {report.blobs_scanned} verificado(s), "
                f"{report.blobs_deleted} órfão(s) removido(s), "
                f"{report.bytes_freed} bytes liberados, "
                f"{report.empty_dirs_removed} diretório(s) vazio(s)."
            )
        )
