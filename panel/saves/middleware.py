from __future__ import annotations

import ipaddress
import logging
import threading
import time
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, ProgrammingError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse

from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

TOTP_SESSION_KEY = "memcard_totp_verified_user_id"
_RATE_LIMIT_LOCK = threading.Lock()


def is_session_totp_satisfied(request) -> bool:
    """Retorna True se o usuário autenticado por sessão não tem 2FA ou já validou o TOTP."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if request.session.get(TOTP_SESSION_KEY) == user.pk:
        return True
    try:
        from saves.models import UserAccessProfile

        has_totp = UserAccessProfile.objects.filter(
            user=user, totp_enabled=True
        ).exists()
    except (OperationalError, ProgrammingError):
        has_totp = False
    return not has_totp


def _parse_trusted_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    raw = get_setting("TRUSTED_PROXIES", getattr(settings, "TRUSTED_PROXIES", []))
    items = raw if isinstance(raw, (list, tuple)) else [s.strip() for s in str(raw or "").split(",")]
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in items:
        clean = str(entry or "").strip()
        if not clean:
            continue
        try:
            nets.append(ipaddress.ip_network(clean, strict=False))
        except ValueError:
            continue
    return nets


def _is_trusted_proxy(ip_str: str, nets: list) -> bool:
    if not ip_str or not nets:
        return False
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    return any(addr in net for net in nets)


def get_client_ip(request) -> str:
    """Resolve o IP real do cliente respeitando `TRUSTED_PROXIES` (nunca confia cegamente em XFF)."""
    remote_addr = (request.META.get("REMOTE_ADDR") or "").strip()
    trusted_nets = _parse_trusted_networks()
    if trusted_nets and _is_trusted_proxy(remote_addr, trusted_nets):
        xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").strip()
        if xff:
            chain = [part.strip() for part in xff.split(",") if part.strip()]
            # Caminha da direita para a esquerda descartando proxies confiáveis
            for hop in reversed(chain):
                if not _is_trusted_proxy(hop, trusted_nets):
                    return hop
            if chain:
                return chain[0]
    return remote_addr or "unknown"


class RateLimitMiddleware:
    """Proteção contra força bruta no login, 2FA e endpoints sensíveis usando Django cache compartilhado."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _rule_for_request(self, request) -> tuple[str, int, int, bool] | None:
        if request.method != "POST":
            return None
        path = request.path
        if path in {"/accounts/login/", "/accounts/2fa/"}:
            bucket = "totp" if path == "/accounts/2fa/" else "login"
            return (
                bucket,
                int(get_setting("LOGIN_RATE_LIMIT_MAX", 10)),
                int(get_setting("LOGIN_RATE_LIMIT_WINDOW", 300)),
                False,
            )
        if path == "/connect/reveal-password/":
            return (
                "reveal",
                int(getattr(settings, "SENSITIVE_RATE_LIMIT_MAX", 15)),
                int(getattr(settings, "SENSITIVE_RATE_LIMIT_WINDOW", 300)),
                True,
            )
        if path == "/api/scan/":
            return (
                "api_scan",
                int(getattr(settings, "API_SCAN_RATE_LIMIT_MAX", 30)),
                int(getattr(settings, "API_SCAN_RATE_LIMIT_WINDOW", 60)),
                True,
            )
        if path.startswith("/api/v1/"):
            return (
                "api_v1_write",
                int(getattr(settings, "API_V1_WRITE_RATE_LIMIT_MAX", 60)),
                int(getattr(settings, "API_V1_WRITE_RATE_LIMIT_WINDOW", 60)),
                True,
            )
        return None

    def __call__(self, request):
        if not bool(get_setting("RATE_LIMIT_ENABLED", True)):
            return self.get_response(request)

        rule = self._rule_for_request(request)
        if rule is None:
            return self.get_response(request)

        bucket, max_attempts, window_sec, is_json = rule
        if max_attempts <= 0 or window_sec <= 0:
            return self.get_response(request)

        client_ip = get_client_ip(request)
        cache_key = f"memcard:rl:{bucket}:{client_ip}"
        now = time.time()
        with _RATE_LIMIT_LOCK:
            entry = cache.get(cache_key)
            if not entry or now >= entry.get("reset_at", 0):
                entry = {"count": 0, "reset_at": now + window_sec}

            if entry["count"] >= max_attempts:
                retry_after = max(1, int(entry["reset_at"] - now))
                logger.warning(
                    "Rate limit atingido (%s) para IP %s (retry_after=%ss)",
                    bucket,
                    client_ip,
                    retry_after,
                )
                if is_json:
                    resp = JsonResponse(
                        {
                            "status": "rate_limited",
                            "detail": f"Muitas tentativas. Aguarde {retry_after}s e tente novamente.",
                            "retry_after": retry_after,
                        },
                        status=429,
                    )
                else:
                    resp = HttpResponse(
                        f"Muitas tentativas de autenticação. Aguarde {retry_after} segundos e tente novamente.",
                        status=429,
                        content_type="text/plain; charset=utf-8",
                    )
                resp["Retry-After"] = str(retry_after)
                return resp

            # Reserva slot atomicamente antes de executar a view para evitar bypass concorrente
            if bucket not in {"login", "totp"}:
                entry["count"] += 1
                ttl = max(1, int(entry["reset_at"] - now))
                cache.set(cache_key, entry, timeout=ttl)

        response = self.get_response(request)

        # No login/2FA, sucesso (redirect 302) limpa o contador; falha incrementa atomicamente
        if bucket in {"login", "totp"}:
            with _RATE_LIMIT_LOCK:
                if response.status_code == 302:
                    cache.delete(cache_key)
                else:
                    cur = cache.get(cache_key)
                    if not cur or time.time() >= cur.get("reset_at", 0):
                        cur = {"count": 0, "reset_at": time.time() + window_sec}
                    cur["count"] += 1
                    ttl = max(1, int(cur["reset_at"] - time.time()))
                    cache.set(cache_key, cur, timeout=ttl)

        return response


class TwoFactorAuthMiddleware:
    """Exige verificação TOTP em sessão para usuários com 2FA ativado."""

    EXEMPT_PREFIXES = (
        "/accounts/2fa/",
        "/accounts/logout/",
        "/accounts/login/",
        "/healthz/",
        "/metrics",
        "/static/",
        "/api/",
        "/connect/agent/",
        "/manifest.webmanifest",
        "/sw.js",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return self.get_response(request)

        path = request.path or "/"
        if any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
            return self.get_response(request)

        if is_session_totp_satisfied(request):
            return self.get_response(request)

        verify_url = reverse("saves:totp_verify")
        next_param = request.get_full_path()
        if next_param and next_param != "/":
            return redirect(f"{verify_url}?{urlencode({'next': next_param})}")
        return redirect(verify_url)
