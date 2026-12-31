"""Transactional save-set publication for SQLite and PostgreSQL."""

from __future__ import annotations

import hashlib
import tempfile
from uuid import uuid4

from django.db import transaction

from ..client_scripts.memcard_sets.contract import (
    Binding,
    InvalidSet,
    content_id,
    parse_manifest,
    validate_format,
    validate_successor,
)
from ..models import SaveSet, SaveSetChunk, SaveSetConfirmation, SaveSetRevision

BLOCK = 256 * 1024


class OperationReused(Exception):
    pass


def _stage(manifest, payload, staged):
    # Concatenation in canonical root/path order. Never extract client filenames.
    for entry in manifest["files"]:
        remaining = entry["size"]
        digest = hashlib.sha256()
        while remaining:
            block = payload.read(min(BLOCK, remaining))
            if not block:
                raise InvalidSet("Conteúdo incompleto.")
            staged.write(block)
            digest.update(block)
            remaining -= len(block)
        if digest.hexdigest() != entry["sha256"]:
            raise InvalidSet("Conteúdo diferente do manifesto.")
    if payload.read(1):
        raise InvalidSet("Conteúdo adicional fora do manifesto.")
    staged.seek(0)


def publish(binding: Binding, device_id: int, raw: str, payload) -> SaveSetRevision:
    manifest = parse_manifest(raw)
    validate_format(binding.format, manifest)
    with tempfile.TemporaryFile() as staged:
        _stage(manifest, payload, staged)
        return _publish_verified(binding, device_id, manifest, staged)


@transaction.atomic
def _publish_verified(binding, device_id, manifest, staged):
    # First statement is a write, so SQLite obtains the writer lock before
    # reading the head. PostgreSQL also needs the row lock for existing sets.
    SaveSet.objects.bulk_create(
        [SaveSet(key=binding.key, binding=vars(binding))], ignore_conflicts=True
    )
    collection = SaveSet.objects.select_for_update().get(pk=binding.key)
    key = {"device_id": device_id, "operation": manifest["operation"]}
    original = collection.revisions.filter(**key).first()
    if original:
        if original.manifest != manifest:
            raise OperationReused
        return original

    base = None
    if manifest["base"]:
        base = collection.revisions.filter(pk=manifest["base"]).first()
        if base is None or base.pk != base.head_at_decision:
            raise InvalidSet("Revisão de origem desconhecida ou nunca publicada.")
    validate_successor(base.manifest if base else None, manifest)
    accepted = collection.head_id == (base.pk if base else None)
    revision_id = uuid4()
    revision = collection.revisions.create(
        **key,
        id=revision_id,
        manifest=manifest,
        content_id=content_id(manifest),
        head_at_decision=revision_id if accepted else collection.head_id,
    )
    for position, block in enumerate(iter(lambda: staged.read(BLOCK), b"")):
        SaveSetChunk.objects.create(revision=revision, position=position, data=block)
    if accepted:
        collection.head = revision
        collection.save(update_fields=["head"])
    return revision


def read_payload(revision):
    return (
        revision.chunks.order_by("position").values_list("data", flat=True).iterator(chunk_size=2)
    )


def confirm(revision, device_id, observed):
    if revision.pk != revision.head_at_decision or observed != revision.content_id:
        raise InvalidSet("O conteúdo informado não corresponde a uma revisão publicada.")
    confirmation, _ = SaveSetConfirmation.objects.get_or_create(
        revision=revision, device_id=device_id
    )
    return confirmation
