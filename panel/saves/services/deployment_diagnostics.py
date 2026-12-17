from __future__ import annotations

import ipaddress
from urllib.parse import SplitResult, urlsplit

from django.conf import settings


def _is_loopback(value: str) -> bool:
    try:
        return ipaddress.ip_address(value.strip()).is_loopback
    except ValueError:
        return value.strip().lower() == "localhost"


def _parse_http_url(value: str) -> SplitResult | None:
    if not value:
        return None
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return parsed


def _matches_origin(candidate: SplitResult | None, target: SplitResult) -> bool:
    if (
        candidate is None
        or candidate.path
        or candidate.query
        or candidate.fragment
        or candidate.scheme != target.scheme
    ):
        return False

    candidate_host = candidate.hostname or ""
    target_host = target.hostname or ""
    if candidate_host.startswith("*."):
        suffix = candidate_host[2:]
        host_matches = target_host.endswith(f".{suffix}") and target_host != suffix
    else:
        host_matches = candidate_host == target_host

    default_port = 443 if target.scheme == "https" else 80
    candidate_port = (
        candidate.port if candidate.port is not None else default_port
    )
    target_port = target.port if target.port is not None else default_port
    return host_matches and candidate_port == target_port


def _trusted_proxy_warnings() -> list[dict[str, str]]:
    from saves.services.runtime_settings import get_setting

    raw_proxies = get_setting("TRUSTED_PROXIES", getattr(settings, "TRUSTED_PROXIES", []))
    if isinstance(raw_proxies, str):
        proxies = [item.strip() for item in raw_proxies.split(",") if item.strip()]
    else:
        proxies = list(raw_proxies or [])

    warnings = []
    for proxy in proxies:
        try:
            network = ipaddress.ip_network(str(proxy), strict=False)
        except ValueError:
            warnings.append(
                {
                    "code": "invalid-proxy",
                    "severity": "warning",
                    "message": f"TRUSTED_PROXIES contém uma entrada inválida ({proxy}).",
                }
            )
            continue
        broad_prefix = 12 if network.version == 4 else 32
        if network.prefixlen <= broad_prefix and network.num_addresses > 1:
            warnings.append(
                {
                    "code": "broad-proxy",
                    "severity": "warning",
                    "message": (
                        f"TRUSTED_PROXIES inclui a rede ampla {network}. "
                        "Prefira o IP /32 do proxy ou a sub-rede exata da rede Docker."
                    ),
                }
            )
    return warnings


def get_deployment_diagnostics() -> list[dict[str, str]]:
    """Return actionable, non-secret deployment warnings for admins and CLI checks."""
    warnings: list[dict[str, str]] = []
    allowed_hosts = [str(host).strip() for host in settings.ALLOWED_HOSTS if str(host).strip()]
    csrf_origins = [
        str(origin).strip().rstrip("/")
        for origin in settings.CSRF_TRUSTED_ORIGINS
        if str(origin).strip()
    ]
    panel_bind = str(getattr(settings, "PANEL_BIND_IP", "127.0.0.1")).strip()
    webdav_bind = str(getattr(settings, "WEBDAV_BIND_IP", "127.0.0.1")).strip()
    panel_public_url = str(getattr(settings, "PANEL_PUBLIC_URL", "") or "").strip()
    webdav_public_url = str(getattr(settings, "WEBDAV_PUBLIC_URL", "") or "").strip()
    tailscale_ip = str(getattr(settings, "WEBDAV_TAILSCALE_IP", "") or "").strip()
    debug = bool(settings.DEBUG)
    session_secure = bool(getattr(settings, "SESSION_COOKIE_SECURE", False))
    csrf_secure = bool(getattr(settings, "CSRF_COOKIE_SECURE", False))

    secret_key = str(getattr(settings, "SECRET_KEY", "") or "").strip()
    insecure_keys = {
        "django-insecure-memcard-dev-key-change-in-production",
        "gere-uma-chave-secreta-longa-e-aleatoria",
        "changeme",
        "secret",
    }
    if not debug and (
        len(secret_key) < 50
        or len(set(secret_key)) < 5
        or secret_key.startswith("django-insecure-")
        or secret_key in insecure_keys
    ):
        warnings.append(
            {
                "code": "weak-secret-key",
                "severity": "critical",
                "message": (
                    "SECRET_KEY não atende à recomendação de produção. "
                    "Gere uma chave aleatória com pelo menos 50 caracteres."
                ),
            }
        )

    panel_exposed = not _is_loopback(panel_bind)
    if panel_exposed and (not session_secure or not csrf_secure):
        warnings.append(
            {
                "code": "insecure-panel-cookies",
                "severity": "critical",
                "message": (
                    "O painel está publicado fora do loopback, mas cookies de sessão/CSRF "
                    "não exigem HTTPS. Ative ambos ou mantenha o painel em loopback."
                ),
            }
        )
    if not allowed_hosts or "*" in allowed_hosts:
        warnings.append(
            {
                "code": "invalid-allowed-hosts",
                "severity": "critical",
                "message": "ALLOWED_HOSTS está vazio ou aceita qualquer host; defina os nomes usados para acessar o painel.",
            }
        )

    public_panel = _parse_http_url(panel_public_url)
    if panel_public_url and public_panel is None:
        warnings.append(
            {
                "code": "invalid-panel-public-url",
                "severity": "warning",
                "message": "PANEL_PUBLIC_URL não é uma URL HTTP/HTTPS válida.",
            }
        )
    if panel_exposed and not csrf_origins:
        warnings.append(
            {
                "code": "missing-csrf-origins",
                "severity": "warning",
                "message": (
                    "CSRF_TRUSTED_ORIGINS está vazio enquanto o painel está publicado "
                    "na rede; informe a origem exata usada pelo navegador."
                ),
            }
        )
    for origin in csrf_origins:
        parsed_origin = _parse_http_url(origin)
        if (
            parsed_origin is None
            or parsed_origin.path
            or parsed_origin.query
            or parsed_origin.fragment
        ):
            warnings.append(
                {
                    "code": "invalid-csrf-origin",
                    "severity": "warning",
                    "message": "CSRF_TRUSTED_ORIGINS contém uma origem inválida.",
                }
            )
    if public_panel and public_panel.scheme == "https":
        matching_origin = any(
            _matches_origin(_parse_http_url(origin), public_panel)
            for origin in csrf_origins
        )
        if not matching_origin:
            warnings.append(
                {
                    "code": "csrf-public-url-mismatch",
                    "severity": "warning",
                    "message": "CSRF_TRUSTED_ORIGINS não contém a origem HTTPS de PANEL_PUBLIC_URL.",
                }
            )
    if public_panel and public_panel.hostname not in allowed_hosts and "*" not in allowed_hosts:
        warnings.append(
            {
                "code": "allowed-hosts-public-url-mismatch",
                "severity": "warning",
                "message": "ALLOWED_HOSTS não contém o hostname configurado em PANEL_PUBLIC_URL.",
            }
        )
    if panel_exposed and public_panel and public_panel.scheme != "https":
        warnings.append(
            {
                "code": "panel-public-url-not-https",
                "severity": "warning",
                "message": "PANEL_PUBLIC_URL usa HTTP, embora o painel esteja publicado fora do loopback.",
            }
        )

    webdav_exposed = bool(webdav_bind) and not _is_loopback(webdav_bind)
    parsed_webdav_url = _parse_http_url(webdav_public_url)
    webdav_tls = bool(parsed_webdav_url and parsed_webdav_url.scheme == "https")
    if webdav_public_url and parsed_webdav_url is None:
        warnings.append(
            {
                "code": "invalid-webdav-public-url",
                "severity": "warning",
                "message": "WEBDAV_PUBLIC_URL não é uma URL HTTP/HTTPS válida.",
            }
        )
    if webdav_exposed and not webdav_tls and not tailscale_ip:
        warnings.append(
            {
                "code": "webdav-basic-auth-transport",
                "severity": "critical",
                "message": (
                    "WebDAV está publicado fora do loopback sem URL HTTPS nem indicação "
                    "de Tailscale. Basic Auth não protege credenciais em HTTP público."
                ),
            }
        )

    warnings.extend(_trusted_proxy_warnings())
    return warnings
