from __future__ import annotations

import logging
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse

from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)


def get_client_ip(request) -> str:
    if not settings.DEBUG:
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "").strip()
        if xff:
            return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown").strip() or "unknown"


class RateLimitMiddleware:
    """Proteção leve contra força bruta no login e endpoints sensíveis usando Django cache."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _rule_for_request(self, request) -> tuple[str, int, int, bool] | None:
        if request.method != "POST":
            return None
        path = request.path
        if path == "/accounts/login/":
            return (
                "login",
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
        entry = cache.get(cache_key) or {"count": 0, "reset_at": now + window_sec}

        if now >= entry["reset_at"]:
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
                    f"Muitas tentativas de login. Aguarde {retry_after} segundos e tente novamente.",
                    status=429,
                    content_type="text/plain; charset=utf-8",
                )
            resp["Retry-After"] = str(retry_after)
            return resp

        response = self.get_response(request)

        # No login, sucesso (redirect 302) limpa o contador; falha (200) incrementa
        if bucket == "login" and response.status_code == 302:
            cache.delete(cache_key)
        else:
            entry["count"] += 1
            ttl = max(1, int(entry["reset_at"] - now))
            cache.set(cache_key, entry, timeout=ttl)

        return response
