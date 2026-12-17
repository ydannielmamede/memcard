from __future__ import annotations

import hmac
import shutil
from pathlib import Path

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import BackgroundJob, Conflict, Game, SaveVersion, ScanRun
from .services.audit import authenticate_api_token
from .services.jobs import is_scanner_worker_alive, scanner_heartbeat_age_seconds
from .services.maintenance import read_backup_status, read_snapshot_verify_status
from .services.providers import read_all_client_statuses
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
                "conflicts": "/api/v1/conflicts/?status=open|resolved|all",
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
