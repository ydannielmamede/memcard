from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from urllib.parse import quote, urlparse

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import DisallowedHost
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt, csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from saves.api_v1_writes import _authorize_v1
from saves.middleware import TOTP_SESSION_KEY, get_client_ip
from saves.models import AuditEvent, Device, DevicePairing, UserAccessProfile
from saves.services.audit import create_api_token, is_user_readonly, record_audit
from saves.services.htpasswd import htpasswd_file_active, upsert_htpasswd_user
from saves.services.providers import DEFAULT_WEBDAV_USER

DESKTOP_PAIRING_SCOPES: tuple[str, ...] = ("readonly", "scan", "write", "agent")
PAIRING_TTL_MINUTES = 5
PAIRING_CLEANUP_AGE_HOURS = 1
ALLOWED_PAIRING_KINDS = {DevicePairing.Kind.DESKTOP, DevicePairing.Kind.WEBDAV}


def _reply(data, status=200):
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _digest(value: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), value.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _rate_limit_hit(key: str, limit: int, window_seconds: int) -> bool:
    """Atomic multiworker-safe rate limit counter. Returns True when limit exceeded."""
    try:
        added = cache.add(key, 1, timeout=window_seconds)
        if added:
            return False
        current = cache.incr(key)
        return current > limit
    except ValueError:
        cache.set(key, 1, timeout=window_seconds)
        return False


def _validate_trusted_host_and_origin(request) -> tuple[bool, str | None]:
    try:
        host = request.get_host()
    except DisallowedHost:
        return False, "invalid_host"
    origin = (request.META.get("HTTP_ORIGIN") or "").strip()
    if not origin:
        return True, None
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "invalid_origin"
    if parsed.netloc.lower() == host.lower():
        return True, None
    trusted = {
        str(entry).strip().rstrip("/").lower()
        for entry in getattr(settings, "CSRF_TRUSTED_ORIGINS", [])
        if str(entry).strip()
    }
    normalized = f"{parsed.scheme}://{parsed.netloc}".lower()
    if normalized in trusted:
        return True, None
    return False, "untrusted_origin"


def _resolve_webdav_base_url(request) -> str | None:
    base_url = str(getattr(settings, "WEBDAV_PUBLIC_URL", "") or "").strip().rstrip("/")
    if not base_url:
        try:
            host = request.get_host()
        except DisallowedHost:
            return None
        base_url = f"https://{host}" if request.is_secure() else f"http://{host}"
    parsed = urlparse(base_url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
    ):
        return None
    return base_url


def _resolve_or_create_device(device_name: str) -> Device:
    base_name = (device_name or "Desktop").strip()[:50] or "Desktop"
    existing = Device.objects.filter(name__iexact=base_name).first()
    if existing is not None:
        return existing
    base_slug = slugify(base_name)[:52] or "desktop"
    slug = base_slug
    idx = 2
    while Device.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{idx}"[:60]
        idx += 1
    return Device.objects.create(
        name=base_name,
        slug=slug,
        notes="MemCard Desktop (pareado)",
    )


def _provision_webdav_credentials(device: Device | None, fallback_name: str) -> tuple[dict | None, str | None]:
    """Provision per-device htpasswd credentials when active, else fallback to .env."""
    if htpasswd_file_active():
        label = slugify(device.slug if device else fallback_name)[:40] or "desktop"
        username = (
            device.webdav_username
            if device is not None and device.webdav_username
            else f"desktop-{label}"[:64]
        )
        password = secrets.token_urlsafe(24)
        upsert_htpasswd_user(username, password, seed_default=True)
        if device is not None and device.webdav_username != username:
            device.webdav_username = username
            device.save(update_fields=["webdav_username"])
        return {"username": username, "password": password, "mode": "per_device"}, None

    if not settings.WEBDAV_PASS:
        return None, "webdav_not_configured"
    return {
        "username": settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
        "password": settings.WEBDAV_PASS,
        "mode": "shared_fallback",
    }, None


def _cleanup_stale_pairings() -> None:
    cutoff = timezone.now() - timedelta(hours=PAIRING_CLEANUP_AGE_HOURS)
    DevicePairing.objects.filter(expires_at__lt=cutoff).delete()


def _extract_pairing_secret(request) -> str | None:
    auth = request.META.get("HTTP_AUTHORIZATION", "")
    if not auth.startswith("Pairing "):
        return None
    secret = auth[8:].strip()
    if not secret or len(secret) > 100:
        return None
    return secret


@login_required
@require_GET
@ensure_csrf_cookie
def device_pairing_page(request):
    code = (request.GET.get("code") or "").strip().upper()[:16]
    pairing = None
    if len(code) == 8 and code.isalnum():
        pairing = (
            DevicePairing.objects.filter(
                code_hash=_digest(code),
                expires_at__gt=timezone.now(),
                approved_at__isnull=True,
                cancelled_at__isnull=True,
                consumed_at__isnull=True,
            )
            .first()
        )
    return render(
        request,
        "saves/device_pairing.html",
        {
            "code": code,
            "pairing_found": pairing is not None,
            "pairing_device_name": pairing.device_name if pairing else "",
            "pairing_kind": pairing.kind if pairing else "",
            "pairing_expires_at": pairing.expires_at if pairing else None,
            "user_is_readonly": is_user_readonly(request.user),
        },
    )


@csrf_exempt
@require_POST
def device_pairing_start(request):
    ok_origin, origin_err = _validate_trusted_host_and_origin(request)
    if not ok_origin:
        return _reply({"ok": False, "error": origin_err}, 400)

    client_ip = get_client_ip(request)
    rate_key = "pair-start:" + hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=5, window_seconds=60):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return _reply({"ok": False, "error": "invalid_json"}, 400)
    if not isinstance(body, dict):
        return _reply({"ok": False, "error": "invalid_json"}, 400)

    kind = str(body.get("kind") or DevicePairing.Kind.DESKTOP).strip().lower()
    if kind not in ALLOWED_PAIRING_KINDS:
        return _reply({"ok": False, "error": "invalid_kind"}, 400)

    name = str(body.get("device_name") or "Desktop").strip()[:80] or "Desktop"
    _cleanup_stale_pairings()

    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    secret = secrets.token_urlsafe(32)
    expires = timezone.now() + timedelta(minutes=PAIRING_TTL_MINUTES)
    DevicePairing.objects.create(
        kind=kind,
        code_hash=_digest(code),
        polling_secret_hash=_digest(secret),
        device_name=name,
        expires_at=expires,
    )
    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target=f"pairing:{name}",
        detail=f"Pareamento iniciado (kind={kind})",
    )
    return _reply(
        {
            "ok": True,
            "kind": kind,
            "device_name": name,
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
    ok_origin, origin_err = _validate_trusted_host_and_origin(request)
    if not ok_origin:
        return _reply({"ok": False, "error": origin_err}, 400)

    client_ip = get_client_ip(request)
    user_pk = str(getattr(request.user, "pk", "") or "anon")
    rate_key = "pair-approve:" + hashlib.sha256(f"{client_ip}:{user_pk}".encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=10, window_seconds=300):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    if not request.user.is_authenticated:
        return _reply({"ok": False, "error": "unauthorized"}, 401)

    has_totp = UserAccessProfile.objects.filter(user=request.user, totp_enabled=True).exists()
    if has_totp and request.session.get(TOTP_SESSION_KEY) != request.user.pk:
        return _reply({"ok": False, "error": "totp_required"}, 403)

    if is_user_readonly(request.user):
        return _reply({"ok": False, "error": "forbidden"}, 403)

    try:
        body = json.loads(request.body or b"{}")
        code = str(body.get("code") or "").strip().upper()
        confirm_name = str(body.get("confirm_device_name") or "").strip()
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
                cancelled_at__isnull=True,
                consumed_at__isnull=True,
            )
            .first()
        )
        if pairing is None:
            return _reply({"ok": False, "error": "invalid_or_expired_code"}, 400)
        if not confirm_name or confirm_name.casefold() != pairing.device_name.strip().casefold():
            return _reply(
                {
                    "ok": False,
                    "error": "device_name_confirmation_required",
                    "expected_device_name": pairing.device_name,
                },
                400,
            )
        pairing.approved_at = now
        pairing.approved_by = request.user
        pairing.save(update_fields=["approved_at", "approved_by"])

    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target=f"pairing:{pairing.device_name}",
        detail=f"Pareamento aprovado (kind={pairing.kind})",
    )
    return _reply({"ok": True, "status": "approved", "device_name": pairing.device_name})


@csrf_exempt
@require_POST
def device_pairing_cancel(request):
    client_ip = get_client_ip(request)
    rate_key = "pair-cancel:" + hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=20, window_seconds=60):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    secret = _extract_pairing_secret(request)
    if secret is None:
        return _reply({"ok": False, "error": "unauthorized"}, 401)

    now = timezone.now()
    with transaction.atomic():
        pairing = (
            DevicePairing.objects.select_for_update()
            .filter(polling_secret_hash=_digest(secret), consumed_at__isnull=True)
            .first()
        )
        if pairing is None:
            return _reply({"ok": False, "error": "invalid_or_expired"}, 410)
        if pairing.cancelled_at is None:
            pairing.cancelled_at = now
            pairing.save(update_fields=["cancelled_at"])
    return _reply({"ok": True, "status": "cancelled"})


@csrf_exempt
@require_GET
def device_pairing_poll(request):
    client_ip = get_client_ip(request)
    rate_key = "pair-poll:" + hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=60, window_seconds=60):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    secret = _extract_pairing_secret(request)
    if secret is None:
        return _reply({"ok": False, "error": "unauthorized"}, 401)

    now = timezone.now()
    with transaction.atomic():
        pairing = (
            DevicePairing.objects.select_for_update()
            .filter(polling_secret_hash=_digest(secret))
            .first()
        )
        if pairing is None or pairing.expires_at <= now:
            return _reply({"ok": False, "error": "invalid_or_expired"}, 410)
        if pairing.cancelled_at is not None:
            return _reply({"ok": False, "error": "cancelled"}, 410)
        if pairing.consumed_at is not None:
            return _reply({"ok": False, "error": "consumed"}, 410)
        if pairing.approved_at is None:
            return _reply({"ok": True, "status": "pending"}, 202)

        if pairing.kind == DevicePairing.Kind.DESKTOP:
            device = _resolve_or_create_device(pairing.device_name)
            token_obj, raw_token = create_api_token(
                name=f"Desktop: {device.name}",
                scopes=DESKTOP_PAIRING_SCOPES,
                created_by=pairing.approved_by,
                device=device,
            )
            pairing.device = device
            pairing.api_token = token_obj
            pairing.consumed_at = now
            pairing.save(update_fields=["device", "api_token", "consumed_at"])
            record_audit(
                request,
                AuditEvent.Action.DEVICE_PAIRING,
                target=f"device:{device.pk}",
                detail=f"Token individual emitido ({token_obj.prefix}… escopos={token_obj.scopes})",
                actor=pairing.approved_by,
            )
            webdav_available = bool(settings.WEBDAV_PASS) or htpasswd_file_active()
            return _reply(
                {
                    "ok": True,
                    "status": "paired",
                    "kind": DevicePairing.Kind.DESKTOP,
                    "device": {
                        "id": device.pk,
                        "name": device.name,
                        "slug": device.slug,
                    },
                    "api_token": {
                        "token": raw_token,
                        "prefix": token_obj.prefix,
                        "scopes": token_obj.scope_list,
                    },
                    "webdav_available": webdav_available,
                }
            )

        # kind == "webdav": validate config BEFORE consuming approval
        base_url = _resolve_webdav_base_url(request)
        if base_url is None:
            return _reply({"ok": False, "error": "webdav_not_configured"}, 503)
        device = _resolve_or_create_device(pairing.device_name)
        creds, err = _provision_webdav_credentials(device, pairing.device_name)
        if err is not None or creds is None:
            return _reply({"ok": False, "error": err or "webdav_not_configured"}, 503)
        pairing.device = device
        pairing.consumed_at = now
        pairing.save(update_fields=["device", "consumed_at"])
        record_audit(
            request,
            AuditEvent.Action.WEBDAV_USER,
            target=creds["username"],
            detail=f"WebDAV pareado via código (device={device.name}, mode={creds['mode']})",
            actor=pairing.approved_by,
        )
        return _reply(
            {
                "ok": True,
                "status": "paired",
                "kind": DevicePairing.Kind.WEBDAV,
                "webdav": {
                    "base_url": base_url,
                    **creds,
                },
            }
        )


@csrf_exempt
@require_POST
def device_pairing_webdav(request):
    """Separate retry-safe WebDAV credential pairing over an authenticated ApiToken channel."""
    client_ip = get_client_ip(request)
    rate_key = "pair-webdav:" + hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=20, window_seconds=60):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    ctx, err_resp = _authorize_v1(
        request, ("agent", "write", "admin"), allow_query_token=False, require_write=False
    )
    if err_resp is not None:
        return err_resp

    base_url = _resolve_webdav_base_url(request)
    if base_url is None:
        return _reply({"ok": False, "error": "webdav_not_configured"}, 503)

    token_obj = ctx.get("token_obj")
    device = getattr(token_obj, "device", None) if token_obj is not None else None
    fallback_name = ctx.get("user_name") or "desktop"

    creds, err = _provision_webdav_credentials(device, fallback_name)
    if err is not None or creds is None:
        return _reply({"ok": False, "error": err or "webdav_not_configured"}, 503)

    record_audit(
        request,
        AuditEvent.Action.WEBDAV_USER,
        target=creds["username"],
        detail=f"WebDAV pareado por canal autenticado (mode={creds['mode']})",
    )
    return _reply(
        {
            "ok": True,
            "webdav": {
                "base_url": base_url,
                **creds,
            },
        }
    )


@csrf_protect
@require_POST
def connect_desktop_deep_link(request):
    """Create a short-lived, single-use, pre-approved pairing code and `memcard://pair` URI (NO secret in URI)."""
    ok_origin, origin_err = _validate_trusted_host_and_origin(request)
    if not ok_origin:
        return _reply({"ok": False, "error": origin_err}, 400)

    if not request.user.is_authenticated:
        return _reply({"ok": False, "error": "unauthorized"}, 401)

    has_totp = UserAccessProfile.objects.filter(user=request.user, totp_enabled=True).exists()
    if has_totp and request.session.get(TOTP_SESSION_KEY) != request.user.pk:
        return _reply({"ok": False, "error": "totp_required"}, 403)

    if is_user_readonly(request.user):
        return _reply({"ok": False, "error": "forbidden"}, 403)

    client_ip = get_client_ip(request)
    user_pk = str(getattr(request.user, "pk", "") or "anon")
    rate_key = "pair-deeplink:" + hashlib.sha256(f"{client_ip}:{user_pk}".encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=15, window_seconds=300):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    try:
        host = request.get_host()
    except DisallowedHost:
        return _reply({"ok": False, "error": "invalid_host"}, 400)
    origin = f"https://{host}" if request.is_secure() else f"http://{host}"

    _cleanup_stale_pairings()
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    internal_secret = secrets.token_urlsafe(32)
    now = timezone.now()
    expires = now + timedelta(minutes=PAIRING_TTL_MINUTES)

    DevicePairing.objects.create(
        kind=DevicePairing.Kind.DESKTOP,
        code_hash=_digest(code),
        polling_secret_hash=_digest(internal_secret),
        device_name="MemCard Desktop",
        approved_at=now,
        approved_by=request.user,
        expires_at=expires,
    )
    deep_link = f"memcard://pair?server={quote(origin, safe='')}&code={code}"
    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target="pairing:deep-link",
        detail="Deep link memcard://pair gerado pelo Painel Web",
    )
    return _reply(
        {
            "ok": True,
            "server": origin,
            "code": code,
            "deep_link": deep_link,
            "expires_at": expires.isoformat(),
        },
        201,
    )


@csrf_exempt
@require_POST
def device_pairing_claim(request):
    """Consume a pre-approved single-use code generated by `connect_desktop_deep_link` over POST JSON."""
    ok_origin, origin_err = _validate_trusted_host_and_origin(request)
    if not ok_origin:
        return _reply({"ok": False, "error": origin_err}, 400)

    client_ip = get_client_ip(request)
    rate_key = "pair-claim:" + hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    if _rate_limit_hit(rate_key, limit=15, window_seconds=300):
        return _reply({"ok": False, "error": "rate_limited"}, 429)

    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return _reply({"ok": False, "error": "invalid_json"}, 400)
    if not isinstance(body, dict):
        return _reply({"ok": False, "error": "invalid_json"}, 400)

    code = str(body.get("code") or "").strip().upper().replace("-", "")
    if len(code) != 8 or not code.isalnum():
        return _reply({"ok": False, "error": "invalid_code"}, 400)
    device_name = str(body.get("device_name") or "Desktop").strip()[:80] or "Desktop"

    now = timezone.now()
    with transaction.atomic():
        pairing = (
            DevicePairing.objects.select_for_update()
            .filter(
                code_hash=_digest(code),
                kind=DevicePairing.Kind.DESKTOP,
                expires_at__gt=now,
                approved_at__isnull=False,
                cancelled_at__isnull=True,
                consumed_at__isnull=True,
            )
            .first()
        )
        if pairing is None:
            return _reply({"ok": False, "error": "invalid_or_expired_code"}, 400)

        device = _resolve_or_create_device(device_name)
        token_obj, raw_token = create_api_token(
            name=f"Desktop: {device.name}",
            scopes=DESKTOP_PAIRING_SCOPES,
            created_by=pairing.approved_by,
            device=device,
        )
        pairing.device = device
        pairing.device_name = device.name
        pairing.api_token = token_obj
        pairing.consumed_at = now
        pairing.save(update_fields=["device", "device_name", "api_token", "consumed_at"])

        record_audit(
            request,
            AuditEvent.Action.DEVICE_PAIRING,
            target=f"device:{device.pk}",
            detail=f"Pareamento 1-clique concluído ({token_obj.prefix}…)",
            actor=pairing.approved_by,
        )
        webdav_available = bool(settings.WEBDAV_PASS) or htpasswd_file_active()
        return _reply(
            {
                "ok": True,
                "status": "paired",
                "kind": DevicePairing.Kind.DESKTOP,
                "device": {
                    "id": device.pk,
                    "name": device.name,
                    "slug": device.slug,
                },
                "api_token": {
                    "token": raw_token,
                    "prefix": token_obj.prefix,
                    "scopes": token_obj.scope_list,
                },
                "webdav_available": webdav_available,
            }
        )
