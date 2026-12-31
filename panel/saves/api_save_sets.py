"""Opt-in API for complete save-set revisions, isolated from legacy file writers."""

from __future__ import annotations

import io
from functools import wraps
from uuid import UUID

from django.conf import settings
from django.core.paginator import EmptyPage, Paginator
from django.db import OperationalError
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .api_v1_writes import WRITE_SCOPES, _authorize_v1, _json_error, _no_store, _parse_json_body
from .client_scripts.memcard_sets.contract import MAX_BYTES, MAX_MANIFEST, Binding, InvalidSet
from .models import Device, Game, SaveSet, SaveSetRevision
from .services.audit import is_user_readonly
from .services.save_set_publication import OperationReused, confirm, publish, read_payload


def _bound(view):
    @wraps(view)
    def wrapped(request, game_id, player, profile, format_id, **kwargs):
        write = request.method == "POST"
        scopes = WRITE_SCOPES if write else ("readonly", *WRITE_SCOPES)
        auth, error = _authorize_v1(request, scopes, require_write=write)
        if error is not None:
            return error
        token = auth["token_obj"]
        if (
            not token
            or not token.created_by_id
            or not token.device_id
            or not token.created_by.is_active
            or (write and is_user_readonly(token.created_by))
        ):
            return _json_error(
                "pairing_required", "Use um token vinculado à conta e ao aparelho.", 403
            )
        try:
            binding = Binding(token.created_by_id, game_id, player, profile, format_id)
            if game_id > 2**63 - 1:
                raise InvalidSet("Jogo inválido.")
            get_object_or_404(Game, pk=game_id)
            response = view(request, binding, token.device_id, **kwargs)
            return _no_store(response)
        except InvalidSet as exc:
            return _json_error("invalid_save_set", str(exc), 400)
        except OperationReused:
            return _json_error("operation_reused", "Operação já usada com outro manifesto.", 409)

    return wrapped


def _receipt(revision):
    return {
        "set": revision.collection_id,
        "operation": str(revision.operation),
        "revision": str(revision.pk),
        "head_at_decision": str(revision.head_at_decision),
        "content_id": revision.content_id,
        "device": revision.device_id,
        "accepted": revision.pk == revision.head_at_decision,
    }


def _metadata(revision, device):
    applied = (
        revision.confirmations.filter(device_id=device).values_list("applied_at", flat=True).first()
    )
    return {
        "receipt": _receipt(revision),
        "manifest": revision.manifest,
        "created_at": revision.created_at.isoformat(),
        "device_name": Device.objects.filter(pk=revision.device_id)
        .values_list("name", flat=True)
        .first(),
        "confirmed_here": applied is not None,
        "confirmed_at": applied.isoformat() if applied else None,
    }


@csrf_exempt
@require_http_methods(["GET", "POST"])
@_bound
def save_set(request, binding, device):
    keys = settings.SAVE_SET_PUBLISH_KEYS
    enabled = settings.ALLOW_RESTORE and ("*" in keys or binding.key in keys)
    if request.method == "GET":
        previous = None
        if "operation" in request.GET:
            try:
                operation = UUID(request.GET["operation"])
            except ValueError as exc:
                raise InvalidSet("Identificador de operação inválido.") from exc
            previous = SaveSetRevision.objects.filter(
                collection_id=binding.key, device_id=device, operation=operation
            ).first()
        collection = SaveSet.objects.select_related("head").filter(pk=binding.key).first()
        return JsonResponse(
            {
                "schema": 1,
                "uploads_enabled": enabled,
                "operation_receipt": _receipt(previous) if previous else None,
                "capabilities": ["operation-receipt-v1", "confirmed-at-v1"],
                "set": binding.key,
                "device": device,
                "head": _metadata(collection.head, device)
                if collection and collection.head_id
                else None,
            }
        )
    if not enabled:
        return _json_error("restore_disabled", "Envio de saves desativado no servidor.", 403)
    length = request.META.get("CONTENT_LENGTH")
    if not length or not length.isdecimal() or int(length) > MAX_BYTES + MAX_MANIFEST + 65536:
        return _json_error("invalid_size", "Tamanho de envio ausente ou acima do limite.", 413)
    if (
        set(request.POST) != {"manifest"}
        or len(request.POST.getlist("manifest")) != 1
        or set(request.FILES) - {"payload"}
        or len(request.FILES.getlist("payload")) > 1
    ):
        raise InvalidSet("Envie um manifesto e no máximo um pacote.")
    payload = request.FILES.get("payload", io.BytesIO())
    try:
        revision = publish(binding, device, request.POST["manifest"], payload)
    except (OSError, OperationalError):
        return _json_error(
            "storage_unavailable", "Repita a operação com o mesmo identificador.", 503
        )
    if revision.pk != revision.head_at_decision:
        return _json_error(
            "base_changed", "As duas versões foram preservadas.", 409, receipt=_receipt(revision)
        )
    return JsonResponse({"ok": True, "receipt": _receipt(revision)})


@require_GET
@_bound
def revision_history(request, binding, device):
    items = (
        SaveSetRevision.objects.filter(collection_id=binding.key)
        .defer("manifest")
        .order_by("-created_at", "-pk")
    )
    pages = Paginator(items, 50)
    try:
        page = pages.page(int(request.GET.get("page", 1)))
    except (ValueError, EmptyPage):
        return _json_error("invalid_page", "Página inválida.", 400)
    return JsonResponse(
        {
            "revisions": [_receipt(item) for item in page],
            "next": page.next_page_number() if page.has_next() else None,
        }
    )


@require_GET
@_bound
def revision_detail(request, binding, device, revision_id):
    revision = get_object_or_404(SaveSetRevision, collection_id=binding.key, pk=revision_id)
    return JsonResponse(_metadata(revision, device))


@require_GET
@_bound
def revision_payload(request, binding, device, revision_id):
    revision = get_object_or_404(SaveSetRevision, collection_id=binding.key, pk=revision_id)
    response = StreamingHttpResponse(
        read_payload(revision), content_type="application/octet-stream"
    )
    response["Content-Length"] = str(sum(f["size"] for f in revision.manifest["files"]))
    response["Content-Disposition"] = 'attachment; filename="save-set.bin"'
    return response


@csrf_exempt
@require_POST
@_bound
def revision_confirm(request, binding, device, revision_id):
    revision = get_object_or_404(SaveSetRevision, collection_id=binding.key, pk=revision_id)
    if (
        request.content_type != "application/json"
        or int(request.META.get("CONTENT_LENGTH") or 0) > 1024
    ):
        raise InvalidSet("Confirmação inválida.")
    body = _parse_json_body(request)
    if not body or set(body) != {"content_id"}:
        raise InvalidSet("Informe o identificador do conteúdo conferido.")
    confirmation = confirm(revision, device, body["content_id"])
    return JsonResponse(
        {
            "ok": True,
            "revision": str(revision.pk),
            "device": device,
            "applied_at": confirmation.applied_at.isoformat(),
        }
    )
