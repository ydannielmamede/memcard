from __future__ import annotations

from datetime import timedelta
import hmac
import json
import mimetypes
from pathlib import Path
import re
import secrets
import shutil

from django.conf import settings
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import (
    AuditEvent,
    BackgroundJob,
    Conflict,
    Device,
    Game,
    PairingToken,
    SaveVersion,
    ScanRun,
)
from .services.audit import (
    authenticate_api_token,
    create_api_token,
    hash_api_token,
    is_user_readonly,
    record_audit,
)
from .services.htpasswd import upsert_htpasswd_user
from .services.jobs import is_scanner_worker_alive, scanner_heartbeat_age_seconds
from .services.maintenance import read_backup_status, read_snapshot_verify_status
from .services.providers import (
    build_webdav_presets,
    load_saved_switch_sync_payload,
    publish_switch_conflict_resolution,
    read_all_client_statuses,
    resolve_game_jksv_folder,
    save_switch_sync_payload,
)
from .services.runtime_settings import get_setting
from .services.storage import compute_storage_summary


def _extract_api_token(request) -> str:
    auth = request.META.get("HTTP_AUTHORIZATION", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (
        request.META.get("HTTP_X_MEMCARD_TOKEN", "").strip()
        or request.GET.get("token", "").strip()
    )


def _is_api_v1_authorized(request) -> bool:
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return True
    raw = _extract_api_token(request)
    if not raw:
        return False
    for scope in ("readonly", "scan", "agent"):
        if authenticate_api_token(raw, scope) is not None:
            return True
    legacy = str(get_setting("SCAN_WEBHOOK_TOKEN", "") or "")
    return bool(legacy and hmac.compare_digest(raw, legacy))


def _unauthorized_json() -> JsonResponse:
    resp = JsonResponse(
        {
            "ok": False,
            "error": "unauthorized",
            "detail": "Autenticação necessária (sessão ou Authorization: Bearer <ApiToken>).",
        },
        status=401,
    )
    resp["Cache-Control"] = "no-store"
    return resp


def _api_v1_required(view_func):
    def _wrapped(request, *args, **kwargs):
        if not _is_api_v1_authorized(request):
            return _unauthorized_json()
        resp = view_func(request, *args, **kwargs)
        resp["Cache-Control"] = "no-store"
        return resp

    return _wrapped


@require_GET
@_api_v1_required
def api_v1_index(request):
    """Schema/índice documentado da API REST v1 do MemCard."""
    return JsonResponse(
        {
            "ok": True,
            "api": "memcard-v1",
            "auth": [
                "Session cookie (Django login)",
                "Authorization: Bearer <ApiToken> (escopos: readonly, scan, agent)",
                "X-MemCard-Token: <ApiToken>",
            ],
            "endpoints": {
                "index": "/api/v1/",
                "games": "/api/v1/games/?q=&platform=&favorite=1&page=1&per_page=30",
                "game_detail": "/api/v1/games/<id>/",
                "game_cover": "/api/v1/games/<id>/cover/",
                "conflicts": "/api/v1/conflicts/?status=open|resolved|all",
                "conflict_resolve": "POST /api/v1/conflicts/<id>/resolve/",
                "sync_config": "GET|PATCH /api/v1/sync/config/",
                "pairing_create": "POST /api/v1/pairing/create/",
                "pairing_claim": "POST /api/v1/pairing/claim/",
                "storage": "/api/v1/storage/",
                "agents": "/api/v1/agents/",
                "jobs": "/api/v1/jobs/",
                "trigger_scan": "POST /api/scan/",
                "healthz": "/healthz/",
                "metrics": "/metrics",
            },
        }
    )


@require_GET
@_api_v1_required
def api_v1_games(request):
    q = request.GET.get("q", "").strip()
    platform = request.GET.get("platform", "").strip()
    fav_only = request.GET.get("favorite") == "1"
    try:
        per_page = min(100, max(1, int(request.GET.get("per_page", "30"))))
    except ValueError:
        per_page = 30

    qs = Game.objects.annotate(
        version_count=Count("versions", distinct=True),
        last_modified=Max("versions__modified_at"),
        open_conflicts_count=Count(
            "conflicts", filter=Q(conflicts__resolved_at__isnull=True), distinct=True
        ),
    ).order_by("-is_favorite", "-last_modified", "name")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(platform__icontains=q) | Q(core__icontains=q))
    if platform:
        qs = qs.filter(platform=platform)
    if fav_only:
        qs = qs.filter(is_favorite=True)

    page = Paginator(qs, per_page).get_page(request.GET.get("page"))
    items = [
        {
            "id": g.pk,
            "name": g.name,
            "canonical_key": g.canonical_key,
            "platform": g.platform,
            "core": g.core,
            "is_favorite": g.is_favorite,
            "retention_keep_override": g.retention_keep_override,
            "version_count": g.version_count,
            "open_conflicts": g.open_conflicts_count,
            "last_modified": g.last_modified.isoformat() if g.last_modified else None,
        }
        for g in page.object_list
    ]
    return JsonResponse(
        {
            "ok": True,
            "page": page.number,
            "num_pages": page.paginator.num_pages,
            "total": page.paginator.count,
            "games": items,
        }
    )


@require_GET
@_api_v1_required
def api_v1_game_detail(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    versions = [
        {
            "id": v.pk,
            "filename": v.filename,
            "relative_path": v.relative_path,
            "kind": v.kind,
            "size": v.size,
            "sha256": v.sha256,
            "device": v.device.name if v.device else None,
            "pinned": v.pinned,
            "note": v.note,
            "integrity_status": v.integrity_status,
            "integrity_detail": v.integrity_detail,
            "modified_at": v.modified_at.isoformat() if v.modified_at else None,
            "detected_at": v.detected_at.isoformat() if v.detected_at else None,
            "pruned": v.pruned_at is not None,
        }
        for v in game.versions.select_related("device").order_by("-modified_at", "-id")[:50]
    ]
    return JsonResponse(
        {
            "ok": True,
            "game": {
                "id": game.pk,
                "name": game.name,
                "platform": game.platform,
                "core": game.core,
                "is_favorite": game.is_favorite,
                "retention_keep_override": game.retention_keep_override,
            },
            "versions": versions,
        }
    )


@require_GET
@_api_v1_required
def api_v1_conflicts(request):
    status_filter = request.GET.get("status", "open").strip().lower()
    qs = Conflict.objects.select_related("game", "chosen").order_by("-detected_at")
    if status_filter == "open":
        qs = qs.filter(resolved_at__isnull=True)
    elif status_filter == "resolved":
        qs = qs.filter(resolved_at__isnull=False)

    items = [
        {
            "id": c.pk,
            "game_id": c.game_id,
            "game_name": c.game.name,
            "platform": c.game.platform,
            "relative_path": c.relative_path,
            "reason": c.reason,
            "reason_label": c.get_reason_display(),
            "is_open": c.is_open,
            "detected_at": c.detected_at.isoformat(),
            "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
            "chosen_version_id": c.chosen_id,
        }
        for c in qs[:100]
    ]
    return JsonResponse({"ok": True, "count": len(items), "conflicts": items})


@require_GET
@_api_v1_required
def api_v1_storage(request):
    summary = compute_storage_summary()
    return JsonResponse(
        {
            "ok": True,
            "saves": {
                "files": summary["saves_usage"].files_count,
                "bytes": summary["saves_usage"].total_bytes,
            },
            "snapshots": {
                "files": summary["snapshots_usage"].files_count,
                "bytes": summary["snapshots_usage"].total_bytes,
            },
            "media": {
                "files": summary["media_usage"].files_count,
                "bytes": summary["media_usage"].total_bytes,
            },
            "db_bytes": summary["db_usage"].total_bytes,
            "disk": summary["data_disk"],
            "backup_status": read_backup_status(),
            "snapshot_verify_status": read_snapshot_verify_status(),
        }
    )


@require_GET
@_api_v1_required
def api_v1_agents(request):
    clients = read_all_client_statuses()
    return JsonResponse(
        {
            "ok": True,
            "count": len(clients),
            "online_count": sum(1 for c in clients if c.get("is_online")),
            "agents": clients,
        }
    )


@require_GET
@_api_v1_required
def api_v1_jobs(request):
    jobs = [
        {
            "id": j.pk,
            "job_type": j.job_type,
            "label": j.get_job_type_display(),
            "status": j.status,
            "progress_pct": j.progress_pct,
            "progress_message": j.progress_message,
            "result_summary": j.result_summary,
            "error_message": j.error_message,
            "created_at": j.created_at.isoformat(),
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None,
        }
        for j in BackgroundJob.objects.all()[:30]
    ]
    return JsonResponse(
        {
            "ok": True,
            "scanner_alive": is_scanner_worker_alive(),
            "jobs": jobs,
        }
    )


@require_GET
def metrics_prometheus(request):
    """Exposição de métricas em formato Prometheus text v0.0.4 (opcionalmente protegido por METRICS_TOKEN)."""
    configured_token = str(get_setting("METRICS_TOKEN", "") or "").strip()
    if configured_token:
        user_ok = bool(getattr(request, "user", None) and request.user.is_authenticated)
        if not user_ok:
            provided = _extract_api_token(request)
            token_ok = bool(
                provided
                and (
                    hmac.compare_digest(provided, configured_token)
                    or authenticate_api_token(provided, "readonly") is not None
                )
            )
            if not token_ok:
                return HttpResponse(
                    "unauthorized\n", status=401, content_type="text/plain; charset=utf-8"
                )

    games_total = Game.objects.count()
    versions_total = SaveVersion.objects.count()
    conflicts_open = Conflict.objects.filter(resolved_at__isnull=True).count()
    jobs_pending = BackgroundJob.objects.filter(
        status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING]
    ).count()

    last_scan = ScanRun.objects.order_by("-started_at").first()
    last_scan_age = (
        max(0.0, (timezone.now() - last_scan.started_at).total_seconds())
        if last_scan
        else -1.0
    )
    hb_age = scanner_heartbeat_age_seconds()
    hb_age_val = hb_age if hb_age is not None else -1.0

    summary = compute_storage_summary()
    saves_bytes = summary["saves_usage"].total_bytes
    snapshots_bytes = summary["snapshots_usage"].total_bytes

    disk_free = -1
    try:
        disk_free = shutil.disk_usage(Path(settings.DATA_DIR)).free
    except OSError:
        pass

    clients = read_all_client_statuses()
    agents_total = len(clients)
    agents_online = sum(1 for c in clients if c.get("is_online"))

    lines = [
        "# HELP memcard_games_total Total de jogos catalogados no MemCard.",
        "# TYPE memcard_games_total gauge",
        f"memcard_games_total {games_total}",
        "# HELP memcard_versions_total Total de versões de saves registradas.",
        "# TYPE memcard_versions_total gauge",
        f"memcard_versions_total {versions_total}",
        "# HELP memcard_conflicts_open Conflitos de save atualmente abertos.",
        "# TYPE memcard_conflicts_open gauge",
        f"memcard_conflicts_open {conflicts_open}",
        "# HELP memcard_saves_bytes Espaço ocupado pelos saves ativos em SAVES_ROOT (bytes).",
        "# TYPE memcard_saves_bytes gauge",
        f"memcard_saves_bytes {saves_bytes}",
        "# HELP memcard_snapshots_bytes Espaço ocupado pelos snapshots arquivados (bytes).",
        "# TYPE memcard_snapshots_bytes gauge",
        f"memcard_snapshots_bytes {snapshots_bytes}",
        "# HELP memcard_disk_free_bytes Espaço livre em disco em DATA_DIR (bytes).",
        "# TYPE memcard_disk_free_bytes gauge",
        f"memcard_disk_free_bytes {disk_free}",
        "# HELP memcard_last_scan_age_seconds Segundos desde a última varredura (-1 se nunca executada).",
        "# TYPE memcard_last_scan_age_seconds gauge",
        f"memcard_last_scan_age_seconds {last_scan_age:.1f}",
        "# HELP memcard_scanner_heartbeat_age_seconds Idade do heartbeat do memcard-scanner em segundos (-1 se ausente).",
        "# TYPE memcard_scanner_heartbeat_age_seconds gauge",
        f"memcard_scanner_heartbeat_age_seconds {hb_age_val:.1f}",
        "# HELP memcard_agents_total Total de agentes de sincronização registrados.",
        "# TYPE memcard_agents_total gauge",
        f"memcard_agents_total {agents_total}",
        "# HELP memcard_agents_online Agentes de sincronização online no momento.",
        "# TYPE memcard_agents_online gauge",
        f"memcard_agents_online {agents_online}",
        "# HELP memcard_background_jobs_pending Tarefas pendentes ou em execução na fila persistente.",
        "# TYPE memcard_background_jobs_pending gauge",
        f"memcard_background_jobs_pending {jobs_pending}",
    ]
    resp = HttpResponse(
        "\n".join(lines) + "\n",
        content_type="text/plain; version=0.0.4; charset=utf-8",
    )
    resp["Cache-Control"] = "no-store"
    return resp


PAIRING_TTL_SECONDS = 300
_VALID_PAIRING_OS = {"android", "linux", "windows", "macos"}


def _is_agent_write_authorized(request) -> bool:
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and not is_user_readonly(user):
        return True
    raw = _extract_api_token(request)
    if not raw:
        return False
    return authenticate_api_token(raw, "agent") is not None


def _sanitize_webdav_user(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw or "").strip().lower()).strip("-._")
    if len(cleaned) < 2:
        cleaned = f"app-{secrets.token_hex(3)}"
    return cleaned[:48]


def _parse_json_body(request) -> dict | None:
    try:
        raw = (request.body or b"").decode("utf-8").strip()
        if not raw:
            return {}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


@require_POST
def api_v1_pairing_create(request):
    """Cria token efêmero de uso único (5 min) para pareamento por QR Code / código curto."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or is_user_readonly(user):
        return _unauthorized_json()

    now = timezone.now()
    expires_at = now + timedelta(seconds=PAIRING_TTL_SECONDS)
    raw_code = f"mc_pair_{secrets.token_urlsafe(24)}"
    PairingToken.objects.create(
        prefix=raw_code[:16],
        token_hash=hash_api_token(raw_code),
        created_by=user,
        expires_at=expires_at,
    )

    presets = build_webdav_presets(request_host=request.get_host())
    webdav_urls = [p["url"] for p in presets if p.get("url")]
    panel_origin = request.build_absolute_uri("/").rstrip("/")
    panel_urls = [panel_origin]
    public_panel = str(get_setting("PUBLIC_WEBDAV_URL", "") or "").strip()
    if public_panel and public_panel not in webdav_urls:
        webdav_urls.append(public_panel)

    qr_payload = {
        "v": 1,
        "code": raw_code,
        "webdav_urls": webdav_urls,
        "panel_urls": panel_urls,
    }
    record_audit(
        request,
        AuditEvent.Action.API_TOKEN,
        target=f"pairing:{raw_code[:16]}",
        detail=f"Token de pareamento gerado (expira em {PAIRING_TTL_SECONDS}s).",
    )
    resp = JsonResponse(
        {
            "ok": True,
            "code": raw_code,
            "expires_at": expires_at.isoformat(),
            "ttl_seconds": PAIRING_TTL_SECONDS,
            "qr_payload": qr_payload,
        },
        status=201,
    )
    resp["Cache-Control"] = "no-store"
    return resp


@csrf_exempt
@require_POST
def api_v1_pairing_claim(request):
    """Consome token efêmero de pareamento e provisiona Device + WebDAV htpasswd + ApiToken."""
    body = _parse_json_body(request)
    if body is None:
        return JsonResponse(
            {"ok": False, "error": "invalid_json", "detail": "Payload JSON inválido."},
            status=400,
        )

    raw_code = str(body.get("code") or "").strip()
    if not raw_code or not raw_code.startswith("mc_pair_"):
        return JsonResponse(
            {"ok": False, "error": "invalid_code", "detail": "Código de pareamento inválido."},
            status=400,
        )

    device_name = str(body.get("device_name") or body.get("hostname") or "MemCard App").strip()[:100]
    hostname = str(body.get("hostname") or device_name).strip()[:100]
    os_tag = str(body.get("os") or "android").strip().lower()
    if os_tag not in _VALID_PAIRING_OS:
        os_tag = "android"
    app_version = str(body.get("app_version") or "1.0.0").strip()[:32]

    now = timezone.now()
    digest = hash_api_token(raw_code)
    with transaction.atomic():
        token_obj = (
            PairingToken.objects.select_for_update()
            .filter(token_hash=digest)
            .first()
        )
        if token_obj is None:
            return JsonResponse(
                {"ok": False, "error": "not_found", "detail": "Código de pareamento não encontrado."},
                status=404,
            )
        if token_obj.used_at is not None:
            return JsonResponse(
                {"ok": False, "error": "already_used", "detail": "Este código já foi utilizado."},
                status=410,
            )
        if token_obj.expires_at <= now:
            return JsonResponse(
                {"ok": False, "error": "expired", "detail": "Código de pareamento expirado. Gere um novo no painel."},
                status=410,
            )
        token_obj.used_at = now
        token_obj.claimed_device_name = device_name
        token_obj.claimed_os = os_tag
        token_obj.save(update_fields=["used_at", "claimed_device_name", "claimed_os"])

    base_slug = slugify(hostname or device_name) or os_tag
    suffix = secrets.token_hex(3)
    device_id = f"{base_slug}-{suffix}"[:64]
    webdav_user = _sanitize_webdav_user(f"{base_slug}-{suffix}")
    webdav_pass = secrets.token_urlsafe(18)

    device, _ = Device.objects.get_or_create(
        name=device_name,
        defaults={
            "webdav_username": webdav_user,
        },
    )
    if not device.webdav_username:
        device.webdav_username = webdav_user
        device.save(update_fields=["webdav_username"])
    else:
        webdav_user = device.webdav_username

    upsert_htpasswd_user(webdav_user, webdav_pass)
    _, raw_api_token = create_api_token(
        name=f"{device_name} ({os_tag})"[:80],
        scopes=("agent", "readonly"),
        created_by=token_obj.created_by,
    )

    presets = build_webdav_presets(request_host=request.get_host())
    webdav_urls = [p["url"] for p in presets if p.get("url")]
    panel_origin = request.build_absolute_uri("/").rstrip("/")

    saved_cfg = load_saved_switch_sync_payload()
    pc_prefix = "Android - " if os_tag == "android" else "PC - "

    record_audit(
        request,
        AuditEvent.Action.WEBDAV_USER,
        target=webdav_user,
        detail=f"Pareamento concluído para {device_name} ({os_tag} v{app_version}).",
        actor=token_obj.created_by,
    )

    resp = JsonResponse(
        {
            "ok": True,
            "device_id": device_id,
            "webdav": {
                "urls": webdav_urls,
                "username": webdav_user,
                "password": webdav_pass,
            },
            "api": {
                "urls": [panel_origin],
                "token": raw_api_token,
            },
            "sync_defaults": {
                "pc_prefix": pc_prefix,
                "jksv_profile": saved_cfg.get("jksv_profile") or "",
                "game_profiles": saved_cfg.get("game_profiles") or {},
                "initial_conflict_policy": saved_cfg.get("initial_conflict_policy") or "newest",
            },
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
def api_v1_sync_config(request):
    """Lê ou atualiza configuração global de perfis/conflito para apps Android e Desktop."""
    if request.method == "GET":
        if not _is_api_v1_authorized(request):
            return _unauthorized_json()
        cfg = load_saved_switch_sync_payload()
        resp = JsonResponse(
            {
                "ok": True,
                "jksv_profile": cfg.get("jksv_profile") or "",
                "game_profiles": cfg.get("game_profiles") or {},
                "initial_conflict_policy": cfg.get("initial_conflict_policy") or "newest",
                "config_updated_at": cfg.get("config_updated_at") or "",
            }
        )
        resp["Cache-Control"] = "no-store"
        return resp

    if not _is_agent_write_authorized(request):
        return _unauthorized_json()

    body = _parse_json_body(request)
    if body is None:
        return JsonResponse(
            {"ok": False, "error": "invalid_json", "detail": "Payload JSON inválido."},
            status=400,
        )

    current = load_saved_switch_sync_payload()
    if "jksv_profile" in body:
        current["jksv_profile"] = str(body.get("jksv_profile") or "").strip()
    if "game_profiles" in body and isinstance(body["game_profiles"], dict):
        current["game_profiles"] = {
            str(k).strip(): str(v).strip()
            for k, v in body["game_profiles"].items()
            if str(k).strip()
        }
    if "initial_conflict_policy" in body:
        pol = str(body.get("initial_conflict_policy") or "").strip().lower()
        if pol in {"newest", "switch", "pc", "conflict"}:
            current["initial_conflict_policy"] = pol

    saved_raw = save_switch_sync_payload(json.dumps(current, ensure_ascii=False))
    saved_obj = json.loads(saved_raw)
    resp = JsonResponse(
        {
            "ok": True,
            "jksv_profile": saved_obj.get("jksv_profile") or "",
            "game_profiles": saved_obj.get("game_profiles") or {},
            "initial_conflict_policy": saved_obj.get("initial_conflict_policy") or "newest",
            "config_updated_at": saved_obj.get("config_updated_at") or "",
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@csrf_exempt
@require_POST
def api_v1_conflict_resolve(request, conflict_id: int):
    """Resolve um conflito aberto via API v1 (usado pelos apps Android e Desktop)."""
    if not _is_agent_write_authorized(request):
        return _unauthorized_json()

    body = _parse_json_body(request)
    if body is None:
        return JsonResponse(
            {"ok": False, "error": "invalid_json", "detail": "Payload JSON inválido."},
            status=400,
        )

    conflict = get_object_or_404(
        Conflict.objects.select_related("game").prefetch_related("versions"),
        pk=conflict_id,
    )
    chosen_side = str(body.get("chosen_side") or "").strip().lower()
    version_id = body.get("version_id")

    chosen_ver = None
    if version_id is not None:
        chosen_ver = conflict.versions.filter(pk=version_id).first()
    elif chosen_side in {"switch", "pc", "android"}:
        if chosen_side == "switch":
            chosen_ver = (
                conflict.versions.filter(kind=SaveVersion.Kind.JKSV)
                .order_by("-modified_at", "-id")
                .first()
            )
        else:
            chosen_ver = (
                conflict.versions.exclude(kind=SaveVersion.Kind.JKSV)
                .order_by("-modified_at", "-id")
                .first()
            )
            chosen_side = "pc"

    if chosen_side not in {"switch", "pc"}:
        if chosen_ver is not None:
            chosen_side = "switch" if chosen_ver.kind == SaveVersion.Kind.JKSV else "pc"
        else:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "invalid_choice",
                    "detail": "Informe chosen_side ('switch' ou 'pc'/'android') ou version_id válido.",
                },
                status=400,
            )

    jksv_folder = resolve_game_jksv_folder(conflict.game) or conflict.game.name
    game_slug = slugify(jksv_folder) or "game"
    chosen_zip = (
        Path(chosen_ver.relative_path).name
        if chosen_ver is not None
        else Path(conflict.relative_path).name
    )

    published, method = publish_switch_conflict_resolution(
        game_slug=game_slug,
        jksv_folder=jksv_folder,
        chosen_side=chosen_side,
        chosen_zip=chosen_zip,
        conflict_id=conflict.pk,
    )

    conflict.chosen = chosen_ver
    conflict.resolved_at = timezone.now()
    conflict.save(update_fields=["chosen", "resolved_at"])

    record_audit(
        request,
        AuditEvent.Action.CONFLICT_RESOLVE,
        target=f"conflict:{conflict.pk}",
        detail=f"Conflito resolvido via API v1 (side={chosen_side}, published={published}/{method}).",
    )

    resp = JsonResponse(
        {
            "ok": True,
            "conflict_id": conflict.pk,
            "chosen_side": chosen_side,
            "chosen_zip": chosen_zip,
            "published": published,
            "method": method,
            "resolved_at": conflict.resolved_at.isoformat(),
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@require_GET
@_api_v1_required
def api_v1_game_cover(request, game_id: int):
    """Serve a capa de um jogo autenticada por sessão ou ApiToken para os apps nativos."""
    game = get_object_or_404(Game, pk=game_id)
    if not game.cover:
        return JsonResponse(
            {"ok": False, "error": "no_cover", "detail": "Jogo sem capa cadastrada."},
            status=404,
        )
    try:
        cover_path = Path(game.cover.path)
    except Exception:
        return JsonResponse({"ok": False, "error": "no_cover"}, status=404)
    if not cover_path.is_file():
        return JsonResponse({"ok": False, "error": "no_cover"}, status=404)
    ctype, _ = mimetypes.guess_type(str(cover_path))
    resp = HttpResponse(cover_path.read_bytes(), content_type=ctype or "image/jpeg")
    resp["Cache-Control"] = "private, max-age=3600"
    return resp
