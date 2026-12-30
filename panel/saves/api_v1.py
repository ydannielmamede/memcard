from __future__ import annotations

import hashlib
import hmac
import shutil
from pathlib import Path

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, OuterRef, Q, Subquery
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET

from .middleware import is_session_totp_satisfied
from .models import BackgroundJob, Conflict, Game, SaveVersion, ScanRun, TrackedFile
from .services.audit import authenticate_api_token, authenticate_api_token_any
from .services.jobs import is_scanner_worker_alive, scanner_heartbeat_age_seconds
from .services.maintenance import read_backup_status, read_snapshot_verify_status
from .services.observability import (
    SCANNER_VERSION,
    _client_sync_summary,
    _webdav_check,
    build_operational_report,
    collect_operational_metrics,
)
from .services.providers import read_all_client_statuses
from .services.redaction import redact_sensitive_text
from .services.runtime_settings import get_setting
from .services.storage import compute_storage_summary


def _extract_api_token(request) -> str:
    auth = request.META.get("HTTP_AUTHORIZATION", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.META.get("HTTP_X_MEMCARD_TOKEN", "").strip()


def _is_api_v1_authorized(request) -> bool:
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return is_session_totp_satisfied(request)
    raw = _extract_api_token(request)
    if not raw:
        return False
    _tok, allowed = authenticate_api_token_any(
        raw, ("readonly", "scan", "agent", "write", "admin")
    )
    if allowed:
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
    from saves.version import get_version_info

    ver_info = get_version_info()
    return JsonResponse(
        {
            "ok": True,
            "api": "memcard-v1",
            "panel_version": ver_info["panel_version"],
            "panel_git_sha": ver_info["panel_git_sha"],
            "auth": [
                "Session cookie (Django login; CSRF obrigatório em POST)",
                "Authorization: Bearer <ApiToken> (escopos: readonly, scan, agent, write, admin)",
                "X-MemCard-Token: <ApiToken>",
            ],
            "endpoints": {
                "index": "/api/v1/",
                "me": "GET /api/v1/me/",
                "games": "GET /api/v1/games/?q=&platform=&favorite=1&page=1&per_page=30",
                "games_index": "GET /api/v1/games/index/",
                "save_sets": "GET/POST /api/v1/games/<id>/save-sets/<player>/<profile>/<format>/",
                "game_detail": "GET /api/v1/games/<id>/",
                "game_cover": "GET /api/v1/games/<id>/cover/",
                "game_banner": "GET /api/v1/games/<id>/banner/",
                "game_fetch_cover": "POST /api/v1/games/<id>/fetch-cover/ (escopos: write, admin)",
                "game_fetch_banner": "POST /api/v1/games/<id>/fetch-banner/ (escopos: write, admin)",
                "sgdb_search": "GET /api/v1/sgdb/search/?q=<query>",
                "sgdb_assets": "GET /api/v1/sgdb/assets/<sgdb_game_id>/",
                "game_favorite": "POST /api/v1/games/<id>/favorite/ (escopos: write, admin)",
                "game_retention": "POST /api/v1/games/<id>/retention/ (escopos: write, admin)",
                "game_upload_save": "POST /api/v1/games/<id>/upload-save/ (escopos: write, admin)",
                "game_delete": "POST /api/v1/games/<id>/delete/ (escopos: write, admin)",
                "version_download": "GET /api/v1/versions/<id>/download/",
                "version_pin": "POST /api/v1/versions/<id>/pin/ (escopos: write, admin)",
                "version_restore": "POST /api/v1/versions/<id>/restore/ (escopos: write, admin)",
                "version_delete": "POST /api/v1/versions/<id>/delete/ (escopos: write, admin)",
                "conflicts": "GET /api/v1/conflicts/?status=open|resolved|all",
                "conflict_detail": "GET /api/v1/conflicts/<id>/",
                "conflict_resolve": "POST /api/v1/conflicts/<id>/resolve/ (escopos: write, admin)",
                "storage": "GET /api/v1/storage/",
                "storage_prune": "POST /api/v1/storage/prune/ (escopos: write, admin)",
                "agents": "GET /api/v1/agents/",
                "jobs": "GET /api/v1/jobs/",
                "android_presets": "GET /api/v1/presets/android/",
                "releases": "GET /api/v1/releases/?refresh=1",
                "release_download": "GET /api/v1/releases/<platform>/download/",
                "devices": "GET|POST /api/v1/devices/ (POST: admin)",
                "tokens": "GET /api/v1/tokens/ (admin)",
                "token_revoke": "POST /api/v1/tokens/<id>/revoke/ (admin)",
                "shared_settings": "GET|POST /api/v1/settings/shared/ (POST: admin)",
                "audit": "GET /api/v1/audit/",
                "trigger_scan": "POST /api/scan/ (escopo: scan)",
                "healthz": "GET /healthz/",
                "metrics": "GET /metrics",
            },
        }
    )


@require_GET
@_api_v1_required
def api_v1_games_index(request):
    """Índice leve completo do catálogo para deduplicação e busca rápida no Desktop."""
    latest_ver = SaveVersion.objects.filter(game=OuterRef("pk")).order_by("-modified_at", "-id")
    qs = Game.objects.annotate(
        version_count=Count("versions", distinct=True),
        last_modified=Max("versions__modified_at"),
        open_conflicts_count=Count(
            "conflicts", filter=Q(conflicts__resolved_at__isnull=True), distinct=True
        ),
        latest_version_id=Subquery(latest_ver.values("pk")[:1]),
        latest_device=Subquery(latest_ver.values("device__name")[:1]),
        latest_sha256=Subquery(latest_ver.values("sha256")[:1]),
        latest_size=Subquery(latest_ver.values("size")[:1]),
        latest_relative_path=Subquery(latest_ver.values("relative_path")[:1]),
    ).order_by("-is_favorite", "-last_modified", "name")
    items = [
        {
            "id": g.pk,
            "name": g.name,
            "platform": g.platform,
            "is_favorite": g.is_favorite,
            "version_count": g.version_count,
            "open_conflicts": g.open_conflicts_count,
            "has_cover": bool(g.cover),
            "has_banner": bool(g.banner),
            "last_modified": g.last_modified.isoformat() if g.last_modified else None,
            "latest_version_id": g.latest_version_id,
            "latest_device": g.latest_device,
            "latest_sha256": g.latest_sha256,
            "latest_size": g.latest_size,
            "latest_relative_path": g.latest_relative_path,
            "latest_filename": (
                Path(g.latest_relative_path).name if g.latest_relative_path else None
            ),
        }
        for g in qs
    ]
    return JsonResponse({"ok": True, "total": len(items), "games": items})


@require_GET
@_api_v1_required
def api_v1_games(request):
    q = request.GET.get("q", "").strip()
    platform = request.GET.get("platform", "").strip()
    sort = request.GET.get("sort", "").strip().lower()
    fav_only = request.GET.get("favorite") == "1"
    try:
        per_page = min(100, max(1, int(request.GET.get("per_page", "30"))))
    except ValueError:
        per_page = 30

    latest_ver = SaveVersion.objects.filter(game=OuterRef("pk")).order_by("-modified_at", "-id")
    qs = Game.objects.annotate(
        version_count=Count("versions", distinct=True),
        last_modified=Max("versions__modified_at"),
        open_conflicts_count=Count(
            "conflicts", filter=Q(conflicts__resolved_at__isnull=True), distinct=True
        ),
        latest_version_id=Subquery(latest_ver.values("pk")[:1]),
        latest_device=Subquery(latest_ver.values("device__name")[:1]),
        latest_sha256=Subquery(latest_ver.values("sha256")[:1]),
        latest_size=Subquery(latest_ver.values("size")[:1]),
        latest_relative_path=Subquery(latest_ver.values("relative_path")[:1]),
    )
    if sort == "recent":
        qs = qs.order_by(F("last_modified").desc(nulls_last=True), "name")
    else:
        qs = qs.order_by("-is_favorite", "-last_modified", "name")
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
            "has_cover": bool(g.cover),
            "has_banner": bool(g.banner),
            "last_modified": g.last_modified.isoformat() if g.last_modified else None,
            "latest_version_id": g.latest_version_id,
            "latest_device": g.latest_device,
            "latest_sha256": g.latest_sha256,
            "latest_size": g.latest_size,
            "latest_filename": Path(g.latest_relative_path).name if g.latest_relative_path else None,
            "latest_relative_path": g.latest_relative_path,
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
    recent = list(game.versions.select_related("device").order_by("-modified_at", "-id")[:50])
    # Archive order is presentation only. The active file can differ from the newest version.
    bases = dict(TrackedFile.objects.filter(
        relative_path__in={v.canonical_target_path for v in recent}, missing=False,
    ).values_list("relative_path", "last_sha256"))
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
        for v in recent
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
                "has_cover": bool(game.cover),
                "has_banner": bool(game.banner),
                "cover_checked": game.cover_checked_at is not None,
                "banner_checked": game.banner_checked_at is not None,
                "steamgriddb_configured": bool(get_setting("STEAMGRIDDB_API_KEY", "")),
            },
            "upload_bases": bases,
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
            "scanner_version": SCANNER_VERSION,
            "webdav_health": _webdav_check(),
            "client_sync_summary": _client_sync_summary(),
        }
    )


@require_GET
@_api_v1_required
def api_v1_diagnostics(request):
    """Redacted operational diagnostics bundle accessible via ApiToken."""
    report = build_operational_report()
    safe_payload = {
        "ok": True,
        "scanner_version": SCANNER_VERSION,
        "status": report.get("status", "unknown"),
        "webdav_health": _webdav_check(),
        "client_sync_summary": _client_sync_summary(),
        "checks": [
            {
                "name": c.get("name"),
                "status": c.get("status"),
                "detail": redact_sensitive_text(c.get("detail", ""), redact_paths=True),
            }
            for c in (report.get("checks") or [])
        ],
    }
    return JsonResponse(safe_payload)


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
    last_scan = ScanRun.objects.order_by("-started_at").first()
    last_scan_age = (
        max(0.0, (timezone.now() - last_scan.started_at).total_seconds())
        if last_scan
        else -1.0
    )
    hb_age = scanner_heartbeat_age_seconds()
    hb_age_val = hb_age if hb_age is not None else -1.0

    summary = compute_storage_summary()
    operational = collect_operational_metrics(storage_summary=summary)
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
    jobs_pending = sum(job["pending"] for job in operational["jobs"].values())

    def metric(name: str, help_text: str, value: int | float) -> list[str]:
        return [
            f"# HELP {name} {help_text}",
            f"# TYPE {name} gauge",
            f"{name} {value}",
        ]

    scan_24h = operational["scan_24h"]
    storage = operational["storage"]
    backup = operational["backup"]
    snapshots = operational["snapshots"]
    backup_age = backup["successful_age_hours"]
    snapshot_age = snapshots["age_seconds"]
    last_success_age = operational["last_success_scan_age_seconds"]
    last_error_age = operational["last_error_scan_age_seconds"]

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
        *metric(
            "memcard_scan_last_success_age_seconds",
            "Segundos desde a última varredura bem-sucedida (-1 se ausente).",
            round(last_success_age, 1) if last_success_age is not None else -1,
        ),
        *metric(
            "memcard_scan_last_error_age_seconds",
            "Segundos desde a última varredura com erro (-1 se ausente).",
            round(last_error_age, 1) if last_error_age is not None else -1,
        ),
        *metric(
            "memcard_scan_duration_average_24h_seconds",
            "Duração média de varredura nas últimas 24 horas (-1 se ausente).",
            scan_24h["average_duration_seconds"]
            if scan_24h["average_duration_seconds"] is not None
            else -1,
        ),
        *metric(
            "memcard_scan_files_hashed_24h",
            "Arquivos hasheados em scans nas últimas 24 horas.",
            scan_24h["files_hashed"],
        ),
        *metric(
            "memcard_scan_files_ignored_24h",
            "Arquivos ignorados em scans nas últimas 24 horas.",
            scan_24h["files_ignored"],
        ),
        *metric(
            "memcard_scan_files_skipped_24h",
            "Arquivos sem hash recalculado em scans nas últimas 24 horas.",
            scan_24h["files_skipped"],
        ),
        *metric(
            "memcard_scan_bytes_processed_24h",
            "Bytes processados por scans nas últimas 24 horas.",
            scan_24h["bytes_processed"],
        ),
        *metric(
            "memcard_scan_new_versions_24h",
            "Novas versões criadas por scans nas últimas 24 horas.",
            scan_24h["new_versions"],
        ),
        *metric(
            "memcard_database_bytes",
            "Tamanho do arquivo do banco de dados SQLite em bytes.",
            storage["database_bytes"],
        ),
        *metric(
            "memcard_cache_bytes",
            "Espaço ocupado pelo cache local em bytes.",
            storage["cache_bytes"],
        ),
        *metric(
            "memcard_media_bytes",
            "Espaço ocupado pela mídia do painel em bytes.",
            storage["media_bytes"],
        ),
        *metric(
            "memcard_conflict_resolution_average_30d_hours",
            "Tempo médio até resolução de conflitos nos últimos 30 dias (-1 se ausente).",
            operational["average_conflict_resolution_hours_30d"]
            if operational["average_conflict_resolution_hours_30d"] is not None
            else -1,
        ),
        *metric(
            "memcard_backup_last_success_age_hours",
            "Idade em horas do último backup bem-sucedido (-1 se ausente).",
            round(backup_age, 2) if backup_age is not None else -1,
        ),
        *metric(
            "memcard_backup_last_result_ok",
            "Resultado do backup mais recente (1 sucesso, 0 falha, -1 sem registro).",
            1
            if backup["status"] and backup["status"].get("status") == "ok"
            else 0
            if backup["status"]
            else -1,
        ),
        *metric(
            "memcard_snapshot_verify_last_age_seconds",
            "Idade em segundos da última verificação de snapshots (-1 se ausente).",
            round(snapshot_age, 1) if snapshot_age is not None else -1,
        ),
        *metric(
            "memcard_snapshot_verify_last_result_ok",
            "Resultado da última verificação de snapshots (1 sucesso, 0 falha, -1 sem registro).",
            1
            if snapshots["status"] and snapshots["status"].get("ok") is True
            else 0
            if snapshots["status"]
            else -1,
        ),
    ]
    lines.extend(
        [
            "# HELP memcard_background_jobs_pending_by_type Jobs pendentes/em execução agrupados por tipo.",
            "# TYPE memcard_background_jobs_pending_by_type gauge",
            "# HELP memcard_background_jobs_oldest_pending_seconds Idade do job pendente mais antigo por tipo.",
            "# TYPE memcard_background_jobs_oldest_pending_seconds gauge",
            "# HELP memcard_background_job_duration_average_30d_seconds Duração média dos jobs concluídos nos últimos 30 dias.",
            "# TYPE memcard_background_job_duration_average_30d_seconds gauge",
            "# HELP memcard_background_jobs_result_30d Jobs terminados nos últimos 30 dias por tipo e resultado.",
            "# TYPE memcard_background_jobs_result_30d gauge",
            "# HELP memcard_conflicts_open_by_reason Conflitos abertos agrupados por motivo.",
            "# TYPE memcard_conflicts_open_by_reason gauge",
        ]
    )
    for job_type, job in operational["jobs"].items():
        lines.extend(
            [
                f'memcard_background_jobs_pending_by_type{{job_type="{job_type}"}} {job["pending"]}',
                f'memcard_background_jobs_oldest_pending_seconds{{job_type="{job_type}"}} {job["oldest_pending_seconds"]}',
                f'memcard_background_job_duration_average_30d_seconds{{job_type="{job_type}"}} '
                f'{job["average_duration_seconds"] if job["average_duration_seconds"] is not None else -1}',
            ]
        )
        for status, count in job["results_30d"].items():
            lines.append(
                f'memcard_background_jobs_result_30d{{job_type="{job_type}",status="{status}"}} {count}'
            )
    for reason, count in operational["conflicts_by_reason"].items():
        lines.append(
            f'memcard_conflicts_open_by_reason{{reason="{reason}"}} {count}'
        )
    resp = HttpResponse(
        "\n".join(lines) + "\n",
        content_type="text/plain; version=0.0.4; charset=utf-8",
    )
    resp["Cache-Control"] = "no-store"
    return resp


def _filter_sgdb_asset_list(items: list | None, *, limit: int = 8) -> list[dict]:
    from .services.covers import _is_allowed_cover_url

    out: list[dict] = []
    seen: set[str] = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        thumb = str(item.get("thumb") or url).strip()
        if not url or url in seen or not _is_allowed_cover_url(url):
            continue
        if thumb and not _is_allowed_cover_url(thumb):
            thumb = url
        seen.add(url)
        out.append(
            {
                "url": url,
                "thumb": thumb,
                "width": item.get("width"),
                "height": item.get("height"),
                "mime": item.get("mime") or "",
            }
        )
        if len(out) >= limit:
            break
    return out


@require_GET
@_api_v1_required
def api_v1_sgdb_search(request):
    """Proxy autenticado somente-leitura para busca de jogos no SteamGridDB."""
    from urllib.parse import quote

    from .services.covers import SGDB_API_BASE, _sgdb_get_json, rank_sgdb_results

    api_key = str(get_setting("STEAMGRIDDB_API_KEY", "") or "").strip()
    if not api_key:
        return JsonResponse({"ok": True, "configured": False, "results": []})

    query = request.GET.get("q", "").strip()
    if not query:
        return JsonResponse({"ok": True, "configured": True, "results": []})

    headers = {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "MemCard/1.0",
        "Accept": "application/json",
    }
    search_url = f"{SGDB_API_BASE}/search/autocomplete/{quote(query, safe='')}"
    payload = _sgdb_get_json(search_url, headers=headers)
    raw_results = (payload or {}).get("data") or []
    ranked = rank_sgdb_results(raw_results, query, request.GET.get("platform", ""))
    results = [
        {
            "id": item.get("id"),
            "name": str(item.get("name") or ""),
            "release_date": item.get("release_date"),
            "verified": bool(item.get("verified")),
        }
        for item in ranked[:6]
        if item.get("id")
    ]
    return JsonResponse({"ok": True, "configured": True, "results": results})


@require_GET
@_api_v1_required
def api_v1_sgdb_assets(request, sgdb_game_id: int):
    """Proxy autenticado somente-leitura para grids, heroes, logos e icons no SteamGridDB."""
    from .services.covers import SGDB_API_BASE, _sgdb_get_json

    api_key = str(get_setting("STEAMGRIDDB_API_KEY", "") or "").strip()
    if not api_key:
        return JsonResponse(
            {
                "ok": True,
                "configured": False,
                "sgdb_game_id": str(sgdb_game_id),
                "vertical_grids": [],
                "horizontal_grids": [],
                "heroes": [],
                "logos": [],
                "icons": [],
            }
        )

    headers = {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "MemCard/1.0",
        "Accept": "application/json",
    }
    v_payload = _sgdb_get_json(
        f"{SGDB_API_BASE}/grids/game/{sgdb_game_id}",
        headers=headers,
        params={"dimensions": "600x900,342x482,660x930", "types": "static"},
    )
    h_payload = _sgdb_get_json(
        f"{SGDB_API_BASE}/grids/game/{sgdb_game_id}",
        headers=headers,
        params={"dimensions": "920x430,460x215", "types": "static"},
    )
    heroes_payload = _sgdb_get_json(
        f"{SGDB_API_BASE}/heroes/game/{sgdb_game_id}",
        headers=headers,
        params={"types": "static"},
    )
    logos_payload = _sgdb_get_json(
        f"{SGDB_API_BASE}/logos/game/{sgdb_game_id}",
        headers=headers,
        params={"types": "static"},
    )
    icons_payload = _sgdb_get_json(
        f"{SGDB_API_BASE}/icons/game/{sgdb_game_id}",
        headers=headers,
        params={"types": "static"},
    )

    return JsonResponse(
        {
            "ok": True,
            "configured": True,
            "sgdb_game_id": str(sgdb_game_id),
            "vertical_grids": _filter_sgdb_asset_list((v_payload or {}).get("data")),
            "horizontal_grids": _filter_sgdb_asset_list((h_payload or {}).get("data")),
            "heroes": _filter_sgdb_asset_list((heroes_payload or {}).get("data")),
            "logos": _filter_sgdb_asset_list((logos_payload or {}).get("data")),
            "icons": _filter_sgdb_asset_list((icons_payload or {}).get("data")),
        }
    )


_ANDROID_PRESETS_PATH = Path(__file__).resolve().parent / "presets" / "android-presets.json"


@require_GET
@_api_v1_required
def api_v1_android_presets(request):
    """Retorna o catálogo mestre android-presets.json com ETag SHA-256 (suporta 304)."""
    if not _ANDROID_PRESETS_PATH.is_file():
        return JsonResponse(
            {"ok": False, "error": "presets_not_found", "detail": "android-presets.json ausente."},
            status=404,
        )
    raw_bytes = _ANDROID_PRESETS_PATH.read_bytes()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    etag = f'"{digest}"'
    inm = (request.META.get("HTTP_IF_NONE_MATCH") or "").strip()
    if inm and (inm == etag or inm == f"W/{etag}" or inm == digest):
        resp = HttpResponse(status=304)
        resp["ETag"] = etag
        return resp
    resp = HttpResponse(raw_bytes, content_type="application/json; charset=utf-8")
    resp["ETag"] = etag
    return resp


@require_GET
@_api_v1_required
def api_v1_releases(request):
    """Lista releases oficiais (pc-appimage / mobile-apk) via API v1 com Bearer token."""
    from .services.app_releases import get_app_releases

    force_refresh = request.GET.get("refresh") == "1"
    raw = get_app_releases(force_refresh=force_refresh)

    def _enrich(entry: dict, platform: str) -> dict:
        out = dict(entry)
        if out.get("available"):
            out["api_download_url"] = f"/api/v1/releases/{platform}/download/"
        return out

    return JsonResponse(
        {
            "ok": True,
            "repo": raw.get("repo", ""),
            "pc_appimage": _enrich(raw.get("pc_appimage") or {}, "pc-appimage"),
            "mobile_apk": _enrich(raw.get("mobile_apk") or {}, "mobile-apk"),
        }
    )


@require_GET
@_api_v1_required
def api_v1_release_download(request, platform: str):
    """Entrega binário local de release com X-MemCard-SHA256 ou redireciona para GitHub."""
    from django.http import FileResponse, HttpResponseRedirect

    from .services.app_releases import get_app_releases, resolve_local_release_file

    if platform not in {"pc-appimage", "mobile-apk"}:
        return JsonResponse(
            {
                "ok": False,
                "error": "invalid_platform",
                "detail": "Plataforma inválida (use 'pc-appimage' ou 'mobile-apk').",
            },
            status=404,
        )

    releases = get_app_releases()
    entry = releases.get("pc_appimage" if platform == "pc-appimage" else "mobile_apk") or {}
    if entry.get("source") == "github" and str(entry.get("download_url") or "").startswith(
        "https://"
    ):
        return HttpResponseRedirect(entry["download_url"])

    local_path = resolve_local_release_file(platform)
    if local_path is None or not local_path.is_file():
        return JsonResponse(
            {
                "ok": False,
                "error": "release_unavailable",
                "status": entry.get("status", "unavailable"),
            },
            status=404,
        )

    content_type = (
        "application/vnd.android.package-archive"
        if platform == "mobile-apk"
        else "application/octet-stream"
    )
    resp = FileResponse(
        local_path.open("rb"),
        as_attachment=True,
        filename=local_path.name,
        content_type=content_type,
    )
    resp["X-MemCard-SHA256"] = str(entry.get("sha256") or "")
    return resp
