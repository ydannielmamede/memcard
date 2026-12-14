from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from saves.services.maintenance import verify_snapshots


class Command(BaseCommand):
    help = "Recalcula SHA-256 de todos os blobs em SNAPSHOT_ARCHIVE_DIR para detectar corrupção/bit rot."

    def add_arguments(self, parser):
        parser.add_argument(
            "--json",
            action="store_true",
            help="Imprime o relatório completo em JSON.",
        )
        parser.add_argument(
            "--notify",
            action="store_true",
            help="Envia alerta pelos canais configurados caso encontre corrupção.",
        )

    def handle(self, *args, **options):
        report = verify_snapshots(notify=bool(options["notify"]))
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            self.stdout.write(
                f"Snapshots verificados: {report['blobs_checked']} · "
                f"OK: {report['blobs_ok']} · "
                f"Corrompidos: {report['corrupt_count']} · "
                f"Ausentes: {report['missing_count']}"
            )
            for item in report["corrupt_blobs"]:
                self.stderr.write(f"  [CORROMPIDO] {item['path']}: {item['error']}")
            for miss in report["missing_referenced"]:
                self.stderr.write(f"  [AUSENTE] {miss}")

        if not report["ok"]:
            raise CommandError("Foram encontrados snapshots corrompidos ou ausentes.")
