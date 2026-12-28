from __future__ import annotations

import hashlib
import logging
import secrets

from django.db import OperationalError, ProgrammingError
from django.utils import timezone

from saves.models import ApiToken, AuditEvent, UserAccessProfile

logger = logging.getLogger(__name__)


def _resolve_request_ip(request) -> str:
    if request is None:
        return ""
    try:
        from saves.middleware import get_client_ip

        return get_client_ip(request)[:64]
    except Exception:
        return ""


def record_audit(
    request,
    action: str,
    *,
    target: str = "",
    detail: str = "",
    actor=None,
) -> AuditEvent | None:
    """Registra uma ação sensível em `AuditEvent` sem quebrar a requisição se o banco falhar."""
    user = actor
    if user is None and request is not None:
        req_user = getattr(request, "user", None)
        if req_user is not None and getattr(req_user, "is_authenticated", False):
            user = req_user

    username = getattr(user, "username", "") if user is not None else ""
    try:
        return AuditEvent.objects.create(
            actor=user,
            actor_username=str(username)[:150],
            action=action,
            target=str(target or "")[:255],
            detail=str(detail or "")[:2000],
            ip_address=_resolve_request_ip(request),
        )
    except (OperationalError, ProgrammingError) as exc:
        logger.debug("Ignorando AuditEvent (banco indisponível): %s", exc)
        return None


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_api_token(
    *,
    name: str,
    scopes: list[str] | tuple[str, ...],
    created_by=None,
    device=None,
) -> tuple[ApiToken, str]:
    clean_name = (name or "").strip()[:80]
    if not clean_name:
        raise ValueError("Informe um nome para o token de API.")
    valid_scopes = [
        s.strip().lower()
        for s in scopes
        if s and s.strip().lower() in ApiToken.VALID_SCOPES
    ]
    if not valid_scopes:
        raise ValueError(
            "Selecione pelo menos um escopo válido (scan, agent, readonly, write, admin)."
        )
    dedup_scopes = list(dict.fromkeys(valid_scopes))
    raw_token = f"mc_{secrets.token_urlsafe(32)}"
    token_obj = ApiToken.objects.create(
        name=clean_name,
        prefix=raw_token[:12],
        token_hash=hash_api_token(raw_token),
        scopes=",".join(dedup_scopes),
        created_by=created_by,
        device=device,
    )
    return token_obj, raw_token


def is_api_token_revoked(raw_token: str) -> bool:
    cleaned = (raw_token or "").strip()
    if not cleaned:
        return False
    digest = hash_api_token(cleaned)
    try:
        return ApiToken.objects.filter(
            token_hash=digest,
            revoked_at__isnull=False,
        ).exists()
    except (OperationalError, ProgrammingError):
        return False


TOKEN_LAST_USED_THROTTLE_SECONDS = 300


def _touch_token_last_used(token_obj: ApiToken) -> None:
    now = timezone.now()
    if (
        token_obj.last_used_at is not None
        and (now - token_obj.last_used_at).total_seconds() < TOKEN_LAST_USED_THROTTLE_SECONDS
    ):
        return
    ApiToken.objects.filter(pk=token_obj.pk).update(last_used_at=now)


def authenticate_api_token(raw_token: str, required_scope: str) -> ApiToken | None:
    cleaned = (raw_token or "").strip()
    if not cleaned:
        return None
    digest = hash_api_token(cleaned)
    try:
        token_obj = ApiToken.objects.filter(
            token_hash=digest,
            revoked_at__isnull=True,
        ).first()
    except (OperationalError, ProgrammingError):
        return None
    if token_obj is None or not token_obj.has_scope(required_scope):
        return None
    _touch_token_last_used(token_obj)
    return token_obj


def authenticate_api_token_any(
    raw_token: str, required_scopes: tuple[str, ...] | list[str]
) -> tuple[ApiToken | None, bool]:
    """Valida token ativo e informa separadamente se possui algum dos escopos exigidos.

    Retorna `(None, False)` quando o token é ausente/inválido/revogado (HTTP 401),
    `(token_obj, False)` quando é válido mas sem escopo suficiente (HTTP 403), e
    `(token_obj, True)` quando autorizado.
    """
    cleaned = (raw_token or "").strip()
    if not cleaned:
        return None, False
    digest = hash_api_token(cleaned)
    try:
        token_obj = ApiToken.objects.filter(
            token_hash=digest,
            revoked_at__isnull=True,
        ).first()
    except (OperationalError, ProgrammingError):
        return None, False
    if token_obj is None:
        return None, False
    normalized_required = {s.strip().lower() for s in required_scopes if s.strip()}
    token_scopes = set(token_obj.scope_list)
    if normalized_required and not (token_scopes & normalized_required):
        return token_obj, False
    _touch_token_last_used(token_obj)
    return token_obj, True


def get_or_create_access_profile(user) -> UserAccessProfile:
    profile, _ = UserAccessProfile.objects.get_or_create(
        user=user,
        defaults={"role": UserAccessProfile.Role.ADMIN},
    )
    return profile


def is_user_readonly(user) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return True
    if getattr(user, "is_superuser", False):
        return False
    try:
        profile = UserAccessProfile.objects.filter(user=user).only("role").first()
    except (OperationalError, ProgrammingError):
        return False
    if profile is None:
        return False
    return profile.role == UserAccessProfile.Role.READONLY
