from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import DisallowedHost
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from saves.models import DevicePairing
from saves.services.providers import DEFAULT_WEBDAV_USER


def _reply(data, status=200):
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _digest(value):
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), value.encode("utf-8"), hashlib.sha256
    ).hexdigest()


@require_GET
@ensure_csrf_cookie
def device_pairing_page(request):
    return render(request, "saves/device_pairing.html", {"code": request.GET.get("code", "")[:16]})


@csrf_exempt
@require_POST
def device_pairing_start(request):
    rate_key = (
        "pair-start:"
        + hashlib.sha256(
            (
                request.META.get("REMOTE_ADDR", "")
                + (request.user.get_username() if request.user.is_authenticated else "")
            ).encode()
        ).hexdigest()
    )
    if not cache.add(rate_key, 1, timeout=60):
        return _reply({"ok": False, "error": "rate_limited"}, 429)
    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return _reply({"ok": False, "error": "invalid_json"}, 400)
    if not isinstance(body, dict):
        return _reply({"ok": False, "error": "invalid_json"}, 400)
    name = str(body.get("device_name") or "Desktop").strip()[:80] or "Desktop"
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    secret = secrets.token_urlsafe(32)
    expires = timezone.now() + timedelta(minutes=5)
    DevicePairing.objects.create(
        code_hash=_digest(code),
        polling_secret_hash=_digest(secret),
        device_name=name,
        expires_at=expires,
    )
    return _reply(
        {
            "ok": True,
            "code": code,
            "polling_secret": secret,
            "expires_at": expires.isoformat(),
            "approval_url": "/device-pairing/?code=" + code,
        },
        201,
    )


@csrf_protect
@require_POST
def device_pairing_approve(request):
    key = (
        "pair-approve:"
        + hashlib.sha256(
            (request.META.get("REMOTE_ADDR", "") + str(getattr(request.user, "pk", ""))).encode()
        ).hexdigest()
    )
    attempts = cache.get(key, 0)
    if attempts >= 10:
        return _reply({"ok": False, "error": "rate_limited"}, 429)
    cache.set(key, attempts + 1, timeout=300)
    if not request.user.is_authenticated:
        return _reply({"ok": False, "error": "unauthorized"}, 401)
    if getattr(getattr(request.user, "access_profile", None), "is_readonly", False):
        return _reply({"ok": False, "error": "forbidden"}, 403)
    try:
        body = json.loads(request.body or b"{}")
        code = str(body.get("code") or "").strip().upper()
    except (ValueError, UnicodeDecodeError, AttributeError):
        return _reply({"ok": False, "error": "invalid_json"}, 400)
    if len(code) != 8 or not code.isalnum():
        return _reply({"ok": False, "error": "invalid_code"}, 400)
    now = timezone.now()
    with transaction.atomic():
        pairing = (
            DevicePairing.objects.select_for_update()
            .filter(
                code_hash=_digest(code),
                expires_at__gt=now,
                approved_at__isnull=True,
                consumed_at__isnull=True,
            )
            .first()
        )
        if pairing is None:
            return _reply({"ok": False, "error": "invalid_or_expired_code"}, 400)
        pairing.approved_at = now
        pairing.save(update_fields=["approved_at"])
    return _reply({"ok": True, "status": "approved"})


@csrf_exempt
@require_GET
def device_pairing_poll(request):
    auth = request.META.get("HTTP_AUTHORIZATION", "")
    if not auth.startswith("Pairing "):
        return _reply({"ok": False, "error": "unauthorized"}, 401)
    secret = auth[8:].strip()
    if len(secret) > 100:
        return _reply({"ok": False, "error": "unauthorized"}, 401)
    now = timezone.now()
    base_url = str(getattr(settings, "WEBDAV_PUBLIC_URL", "") or "").strip().rstrip("/")
    if not base_url:
        try:
            host = request.get_host()
        except DisallowedHost:
            return _reply({"ok": False, "error": "webdav_not_configured"}, 503)
        base_url = f"https://{host}" if request.is_secure() else f"http://{host}"
    parsed = urlparse(base_url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
    ):
        return _reply({"ok": False, "error": "webdav_not_configured"}, 503)
    if not settings.WEBDAV_PASS:
        return _reply({"ok": False, "error": "webdav_not_configured"}, 503)
    now = timezone.now()
    with transaction.atomic():
        pairing = (
            DevicePairing.objects.select_for_update()
            .filter(polling_secret_hash=_digest(secret), expires_at__gt=now)
            .first()
        )
        if pairing is None:
            return _reply({"ok": False, "error": "invalid_or_expired"}, 410)
        if pairing.consumed_at:
            return _reply({"ok": False, "error": "consumed"}, 410)
        if pairing.approved_at is None:
            return _reply({"ok": True, "status": "pending"}, 202)
        pairing.consumed_at = now
        pairing.save(update_fields=["consumed_at"])
    return _reply(
        {
            "ok": True,
            "status": "paired",
            "webdav": {
                "base_url": base_url,
                "username": settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
                "password": settings.WEBDAV_PASS,
            },
        }
    )
