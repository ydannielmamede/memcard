"""Recover a confirmed revision into a new private directory without changing its head."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from saves.client_scripts.memcard_sets.contract import (
    Binding,
    InvalidSet,
    content_id,
    local_path,
    parse_manifest,
)
from saves.models import SaveSetRevision
from saves.services.save_set_publication import BLOCK, read_payload


def _export_files(revision, manifest, destination):
    roots = {name: destination / name for name in manifest["roots"]}
    for root in roots.values():
        root.mkdir(mode=0o700)
    # Stage binary data without interpreting archived filenames or buffering a full save in RAM.
    with tempfile.TemporaryFile(dir=destination) as stream:
        expected = sum(item["size"] for item in manifest["files"])
        for block in read_payload(revision):
            if stream.tell() + len(block) > expected:
                raise InvalidSet("Dados além do tamanho declarado.")
            stream.write(block)
        if stream.tell() != expected:
            raise InvalidSet("Dados incompletos.")
        stream.seek(0)
        for item in manifest["files"]:
            path = local_path(roots, item["root"], item["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                remaining = item["size"]
                while remaining:
                    chunk = stream.read(min(remaining, BLOCK))
                    if not chunk:
                        raise InvalidSet("Arquivo incompleto.")
                    output.write(chunk)
                    remaining -= len(chunk)
            with path.open("rb") as restored:
                digest = hashlib.sha256()
                for chunk in iter(lambda: restored.read(BLOCK), b""):
                    digest.update(chunk)
            if digest.hexdigest() != item["sha256"]:
                raise InvalidSet("Arquivo exportado divergente.")


class Command(BaseCommand):
    help = "Extrai uma revisão confirmada para uma nova pasta privada, sem alterar a versão ativa."

    def add_arguments(self, parser):
        parser.add_argument("set_key")
        parser.add_argument("revision", type=UUID)
        parser.add_argument("destination", type=Path)

    def handle(self, *args, **options):
        revision = (
            SaveSetRevision.objects.select_related("collection")
            .filter(pk=options["revision"], collection_id=options["set_key"])
            .first()
        )
        if (
            revision is None
            or revision.pk != revision.head_at_decision
            or not revision.confirmations.exists()
        ):
            raise CommandError("Confira o conjunto e escolha uma revisão publicada e confirmada.")
        folder = None
        try:
            if Binding(**revision.collection.binding).key != revision.collection_id:
                raise InvalidSet("Vínculo inconsistente.")
            manifest = parse_manifest(
                json.dumps(revision.manifest, ensure_ascii=False, separators=(",", ":"))
            )
            if not manifest["files"] or content_id(manifest) != revision.content_id:
                raise InvalidSet("A revisão está vazia ou o manifesto diverge do recibo.")
            folder = Path(
                tempfile.mkdtemp(prefix=f"memcard-{revision.pk}-", dir=options["destination"])
            )
            stage = folder / ".partial"
            stage.mkdir(mode=0o700)
            _export_files(revision, manifest, stage)
            stage.rename(folder / "saves")
        except (OSError, ValueError, TypeError) as exc:
            if folder is not None:
                shutil.rmtree(folder)
            raise CommandError(f"Não foi possível recuperar a revisão. {exc}") from exc
        return str(folder / "saves")
