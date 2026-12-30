from __future__ import annotations

import hmac
import io
import json
import mimetypes
import os
import shutil
from datetime import timedelta
from functools import wraps
from pathlib import Path

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password, make_password
from django.core.paginator import Paginator
from django.db.models import Count, Max, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncDate
from django.http import FileResponse, Http404, HttpResponse, HttpResponseNotFound, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .middleware import TOTP_SESSION_KEY
from .models import (
    ApiToken,
    AuditEvent,
    BackgroundJob,
    Conflict,
    Device,
    Game,
    IgnoreRule,
    SaveVersion,
    ScanRun,
    TitleSerial,
    TrackedFile,
    UserAccessProfile,
)
from .services.archive import (
    build_conflict_zip_bundle,
    build_saves_zip_bundle,
    cleanup_sync_conflict_files,
    compress_existing_snapshots,
    compute_sha256,
    diff_zip_versions,
    inspect_zip_entries,
    is_zip_version,
    read_blob_bytes,
    read_version_bytes,
    resolve_state_screenshot_path,
    restore_version_to_active,
    safe_resolve_under,
    UploadBaseChanged,
)
from .services.audit import (
    authenticate_api_token,
    create_api_token,
    get_or_create_access_profile,
    is_user_readonly,
    record_audit,
)
from .services.backup_manager import (
    SUPPORTED_S3_PROVIDERS,
    build_full_backup_zip_bundle,
    build_pc_backup_script,
    compute_next_scheduled_backup,
    delete_rclone_remote,
    discover_local_backup_mounts,
    list_remote_backup_archives,
    save_rclone_s3_remote,
    save_rclone_webdav_remote,
    test_backup_destination,
    verify_external_backup_now,
)
from .services.converters import (
    CONVERSION_SPECS,
    convert_save_bytes,
    suggest_conversions_for_filename,
)
from .services.covers import (
    apply_cover_from_url,
    apply_uploaded_cover,
    fetch_banner_for_game,
    fetch_cover_for_game,
)
from .services.crypto import (
    build_otpauth_uri,
    decrypt_secret,
    encrypt_secret,
    generate_recovery_codes,
    generate_totp_secret,
    verify_totp_code,
)
from .services.deployment_diagnostics import get_deployment_diagnostics
from .services.desktop_launcher import render_pc_desktop_assistant
from .services.htpasswd import (
    delete_htpasswd_user,
    get_htpasswd_path,
    htpasswd_file_active,
    list_htpasswd_users,
    upsert_htpasswd_user,
)
from .services.integrity import check_save_bytes_integrity
from .services.jobs import (
    enqueue_job,
    is_scan_active,
    is_scanner_worker_alive,
    scanner_heartbeat_age_seconds,
)
from .services.maintenance import (
    backup_age_hours,
    get_panel_rclone_remotes,
    read_backup_status,
    read_snapshot_verify_status,
    save_rclone_remote_token,
)
from .services.notifications import (
    get_configured_notification_channels,
    send_test_notification,
)
from .services.observability import build_operational_report
from .services.providers import (
    DEFAULT_EMULATOR_FOLDER,
    DEFAULT_WEBDAV_USER,
    PASSWORD_PLACEHOLDER,
    PROVIDER_FOLDERS,
    build_steam_cloud_game_map,
    build_webdav_presets,
    extract_jksv_profile_from_relpath,
    get_pc_save_sync_agent_info,
    get_provider_folder_status,
    get_switch_pc_sync_agent_info,
    list_jksv_game_folders,
    list_jksv_profiles,
    list_jksv_profiles_for_folder,
    load_pc_save_sync_script,
    load_switch_pc_sync_script,
    normalize_origin,
    publish_pc_conflict_resolution,
    publish_switch_conflict_resolution,
    read_all_client_statuses,
    render_curl_test_cmd,
    render_jksv_pc_rclone_cmd,
    render_jksv_webdav_json,
    render_ludusavi_rclone_cmd,
    render_ludusavi_systemd_install_cmd,
    render_ludusavi_systemd_service,
    render_ludusavi_systemd_timer,
    render_pc_sync_all_in_one_installer,
    render_pc_sync_config_json,
    render_pc_sync_macos_installer,
    render_pc_sync_windows_installer,
    render_retroarch_cfg,
    render_standalone_rclone_cmd,
    render_switch_sync_all_in_one_installer,
    render_switch_sync_android_installer,
    render_switch_sync_json,
    render_switch_sync_launch_options,
    render_switch_sync_macos_installer,
    render_switch_sync_systemd_install_cmd,
    render_switch_sync_systemd_service,
    render_switch_sync_systemd_timer,
    render_switch_sync_windows_installer,
    resolve_game_jksv_folder,
    save_switch_sync_payload,
    trigger_remote_switch_scan,
)
from .services.redaction import redact_sensitive_text
from .services.retention import prune_old_versions
from .services.runtime_settings import (
    build_settings_context,
    count_plaintext_secrets,
    get_setting,
    reencrypt_plaintext_secrets,
    reset_all_runtime_settings,
    save_runtime_settings,
)
from .services.scanner import (
    publish_uploaded_save,
    cleanup_ignored_records,
    merge_games,
    rename_game,
    reprocess_serial_games,
    scan_saves,
)
from .services.serials import import_serial_catalog
from .services.storage import compute_storage_summary


def write_access_required(view_func):
    """Bloqueia ações mutáveis/sensíveis para usuários marcados como somente leitura."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if is_user_readonly(getattr(request, "user", None)):
            wants_json = (
                "application/json" in (request.META.get("HTTP_ACCEPT") or "")
                or request.META.get("HTTP_X_REQUESTED_WITH") == "XMLHttpRequest"
            )
            if wants_json:
                return JsonResponse(
                    {
                        "ok": False,
                        "detail": "Acesso negado: sua conta está em modo somente leitura.",
                    },
                    status=403,
                )
            return HttpResponse(
                "Acesso negado: sua conta está em modo somente leitura.",
                status=403,
                content_type="text/plain; charset=utf-8",
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


@require_GET
def healthz(request):
    import shutil

    db_ok = True
    games = 0
    versions = 0
    open_conflicts = 0
    pending_jobs = 0
    try:
        games = Game.objects.count()
        versions = SaveVersion.objects.count()
        open_conflicts = Conflict.objects.filter(resolved_at__isnull=True).count()
        pending_jobs = BackgroundJob.objects.filter(
            status__in=[BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING]
        ).count()
    except Exception:
        db_ok = False

    hb_age = scanner_heartbeat_age_seconds()
    disk_free = None
    try:
        disk_free = shutil.disk_usage(Path(settings.DATA_DIR)).free
    except OSError:
        pass

    from saves.services.observability import SCANNER_VERSION, _webdav_check
    from saves.version import get_version_info

    ver_info = get_version_info()
    payload = {
        "status": "ok" if db_ok else "degraded",
        "panel_version": ver_info["panel_version"],
        "panel_git_sha": ver_info["panel_git_sha"],
        "pwa_cache_name": ver_info["pwa_cache_name"],
        "db_ok": db_ok,
        "scanner_alive": is_scanner_worker_alive(),
        "scanner_version": SCANNER_VERSION,
        "scanner_heartbeat_age_s": round(hb_age, 1) if hb_age is not None else None,
        "webdav_health": _webdav_check().get("status", "unknown"),
        "games": games,
        "versions": versions,
        "open_conflicts": open_conflicts,
        "pending_jobs": pending_jobs,
        "disk_free_bytes": disk_free,
    }
    resp = JsonResponse(payload, status=200 if db_ok else 503)
    resp["Cache-Control"] = "no-store"
    return resp


def _diagnostics_json_payload(report: dict) -> dict:
    metrics = report["metrics"]
    if metrics is None:
        safe_metrics = None
    else:
        safe_metrics = {
            "last_scan": (
                {
                    "id": metrics["last_scan"].pk,
                    "status": metrics["last_scan"].status,
                    "started_at": metrics["last_scan"].started_at.isoformat(),
                    "finished_at": metrics["last_scan"].finished_at.isoformat()
                    if metrics["last_scan"].finished_at
                    else None,
                }
                if metrics["last_scan"]
                else None
            ),
            "last_success_scan_age_seconds": metrics["last_success_scan_age_seconds"],
            "last_error_scan_age_seconds": metrics["last_error_scan_age_seconds"],
            "scan_24h": metrics["scan_24h"],
            "jobs": metrics["jobs"],
            "conflicts_by_reason": metrics["conflicts_by_reason"],
            "average_conflict_resolution_hours_30d": metrics[
                "average_conflict_resolution_hours_30d"
            ],
            "storage": metrics["storage"],
            "backup": {
                "age_hours": metrics["backup"]["age_hours"],
                "successful_age_hours": metrics["backup"]["successful_age_hours"],
                "status": {
                    key: metrics["backup"]["status"].get(key)
                    for key in (
                        "status",
                        "started_at",
                        "finished_at",
                        "duration_seconds",
                        "sample_verified",
                        "sqlite_integrity",
                    )
                }
                if metrics["backup"]["status"]
                else None,
            },
            "snapshots": {
                "age_seconds": metrics["snapshots"]["age_seconds"],
                "status": {
                    key: metrics["snapshots"]["status"].get(key)
                    for key in (
                        "status",
                        "checked_at",
                        "finished_at",
                        "duration_seconds",
                        "blobs_found",
                        "blobs_checked",
                        "blobs_ok",
                        "corrupt_count",
                        "missing_count",
                        "ok",
                    )
                }
                if metrics["snapshots"]["status"]
                else None,
            },
        }
    return {
        "generated_at": report["generated_at"].isoformat(),
        "status": report["status"],
        "checks": report["checks"],
        "effective_config": report["effective_config"],
        "metrics": safe_metrics,
    }


@login_required
@require_GET
@write_access_required
def operations_dashboard(request):
    report = build_operational_report()
    return render(request, "saves/operations.html", {"report": report})


@login_required
@require_GET
@write_access_required
def diagnostics_api(request):
    payload = _diagnostics_json_payload(build_operational_report())
    response = JsonResponse(payload, status=503 if payload["status"] == "error" else 200)
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def pwa_manifest(request):
    """Web App Manifest para instalar o MemCard como PWA no celular, tablet e Steam Deck."""
    payload = {
        "name": "MemCard — Servidor de Sync de Saves",
        "short_name": "MemCard",
        "description": "Sincronize, versione e proteja seus saves entre Windows (Proton), jogos nativos/recompilados, Steam Deck e dispositivos móveis.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0d1117",
        "theme_color": "#0f141e",
        "lang": "pt-BR",
        "icons": [
            {
                "src": static("icons/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": static("icons/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": static("icons/icon.svg"),
                "sizes": "any",
                "type": "image/svg+xml",
            },
        ],
    }
    resp = HttpResponse(
        json.dumps(payload, indent=2, ensure_ascii=False),
        content_type="application/manifest+json; charset=utf-8",
    )
    resp["Cache-Control"] = "public, max-age=3600"
    return resp


@require_GET
def pwa_service_worker(request):
    """Service worker básico para instalação PWA e cache versionado de assets estáticos."""
    from saves.version import PWA_CACHE_NAME

    css_url = static("css/app.css")
    icon_192 = static("icons/icon-192.png")
    icon_svg = static("icons/icon.svg")
    js = f"""const CACHE_NAME = {json.dumps(PWA_CACHE_NAME)};
const STATIC_ASSETS = [{json.dumps(css_url)}, {json.dumps(icon_192)}, {json.dumps(icon_svg)}];

self.addEventListener("install", (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => null)
  );
  self.skipWaiting();
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
}});

self.addEventListener("fetch", (event) => {{
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/static/")) {{
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req).then((res) => {{
        const copy = res.clone();
        caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => null);
        return res;
      }}))
    );
    return;
  }}
  if (req.mode === "navigate") {{
    event.respondWith(
      fetch(req).catch(() =>
        new Response(
          "<!doctype html><html lang='pt-br'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><meta name='color-scheme' content='dark light'><title>MemCard — Offline</title><style>:root{{--bg:#0f1219;--fg:#e9eef7;--link:#5b8cff}}@media(prefers-color-scheme:light){{:root{{--bg:#f4f6fb;--fg:#182032;--link:#2f6bff}}}}body{{font-family:system-ui,sans-serif;background:var(--bg);color:var(--fg);display:grid;place-items:center;min-height:100vh;margin:0;padding:1.5rem;text-align:center}}main{{max-width:420px}}a{{color:var(--link)}}</style></head><body><main><h1>MemCard offline</h1><p>Não foi possível conectar ao servidor MemCard agora. Verifique sua rede/Tailscale e tente novamente.</p><p><a href='/'>Tentar novamente</a></p></main></body></html>",
          {{ status: 503, headers: {{ "Content-Type": "text/html; charset=utf-8" }} }}
        )
      )
    );
  }}
}});
"""
    resp = HttpResponse(js, content_type="application/javascript; charset=utf-8")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp


@login_required
@require_GET
def dashboard(request):
    query = request.GET.get("q", "").strip()
    platform_filter = request.GET.get("platform", "").strip()
    device_filter = request.GET.get("device", "").strip()
    kind_filter = request.GET.get("kind", "").strip()
    only_conflicts = request.GET.get("conflicts") == "1"
    only_favorites = request.GET.get("favorites") == "1"
    sort_by = request.GET.get("sort", "recent")
    view_mode = "list" if request.GET.get("view") == "list" else "grid"

    latest_version_qs = SaveVersion.objects.filter(game=OuterRef("pk")).order_by(
        "-modified_at", "-detected_at"
    )

    games = Game.objects.annotate(
        version_count=Count("versions", distinct=True),
        pinned_count=Count("versions", filter=Q(versions__pinned=True), distinct=True),
        last_modified=Max("versions__modified_at"),
        last_device_name=Subquery(latest_version_qs.values("device__name")[:1]),
        last_kind=Subquery(latest_version_qs.values("kind")[:1]),
        open_conflicts=Count(
            "conflicts",
            filter=Q(conflicts__resolved_at__isnull=True),
            distinct=True,
        ),
    )

    if query:
        games = games.filter(
            Q(name__icontains=query)
            | Q(platform__icontains=query)
            | Q(core__icontains=query)
        )

    if platform_filter:
        games = games.filter(platform=platform_filter)

    if device_filter.isdigit():
        games = games.filter(versions__device_id=int(device_filter)).distinct()

    if kind_filter:
        games = games.filter(versions__kind=kind_filter).distinct()

    if only_conflicts:
        games = games.filter(open_conflicts__gt=0)

    if only_favorites:
        games = games.filter(is_favorite=True)

    if sort_by == "name":
        games = games.order_by("-is_favorite", "name")
    elif sort_by == "versions":
        games = games.order_by("-is_favorite", "-version_count", "name")
    else:
        games = games.order_by("-is_favorite", "-last_modified", "name")

    paginator = Paginator(games, 24)
    page_obj = paginator.get_page(request.GET.get("page"))

    connected_clients = read_all_client_statuses()
    steam_cloud_map = build_steam_cloud_game_map(connected_clients)

    page_game_ids = [g.pk for g in page_obj.object_list]
    jksv_folders: dict[int, str] = {}
    if page_game_ids:
        for game_id, rel in SaveVersion.objects.filter(
            game_id__in=page_game_ids, relative_path__istartswith="jksv/"
        ).values_list("game_id", "relative_path"):
            if game_id in jksv_folders:
                continue
            parts = [p for p in str(rel).split("/") if p]
            if len(parts) >= 2 and not parts[1].startswith("."):
                jksv_folders[game_id] = parts[1]

    for g in page_obj.object_list:
        jksv_folder = jksv_folders.get(g.pk)
        sc_info = steam_cloud_map.get(jksv_folder.lower()) if jksv_folder else None
        if sc_info is None:
            sc_info = steam_cloud_map.get(g.name.lower())
        g.steam_cloud = sc_info

    query_params = request.GET.copy()
    query_params.pop("page", None)
    base_qs = query_params.urlencode()

    platforms = (
        Game.objects.values_list("platform", flat=True)
        .distinct()
        .order_by("platform")
    )
    devices = Device.objects.all()

    stats = {
        "total_games": Game.objects.count(),
        "total_versions": SaveVersion.objects.count(),
        "open_conflicts": Conflict.objects.filter(resolved_at__isnull=True).count(),
        "total_devices": devices.count(),
        "favorites_count": Game.objects.filter(is_favorite=True).count(),
        "online_agents": sum(1 for c in connected_clients if c.get("is_online")),
    }

    return render(
        request,
        "saves/dashboard.html",
        {
            "games": page_obj,
            "page_obj": page_obj,
            "base_qs": base_qs,
            "platforms": platforms,
            "devices": devices,
            "kind_choices": SaveVersion.Kind.choices,
            "stats": stats,
            "query": query,
            "platform_filter": platform_filter,
            "device_filter": device_filter,
            "kind_filter": kind_filter,
            "only_conflicts": only_conflicts,
            "only_favorites": only_favorites,
            "sort_by": sort_by,
            "view_mode": view_mode,
            "connected_clients": connected_clients,
            "outdated_clients": [c for c in connected_clients if c.get("agent_outdated")],
            "last_scan": ScanRun.objects.order_by("-started_at").first(),
        },
    )


@login_required
@write_access_required
@require_POST
def trigger_scan(request):
    full = request.POST.get("full") == "1"
    sync_requested = request.POST.get("sync") == "1"
    import saves.views as views_package

    started, detail = views_package.enqueue_scan(
        full=full,
        async_mode=False if sync_requested else None,
    )
    if started:
        messages.success(request, detail)
    else:
        messages.warning(request, detail)
    next_url = request.POST.get("next") or "saves:dashboard"
    if next_url.startswith("/"):
        return redirect(next_url)
    return redirect("saves:dashboard")


@login_required
@require_GET
def scan_status(request):
    last_scan = ScanRun.objects.order_by("-started_at").first()
    payload = {
        "running": is_scan_active(),
        "last_scan": (
            {
                "id": last_scan.pk,
                "status": last_scan.status,
                "files_seen": last_scan.files_seen,
                "files_hashed": last_scan.files_hashed,
                "files_skipped": last_scan.files_skipped,
                "files_ignored": last_scan.files_ignored,
                "bytes_processed": last_scan.bytes_processed,
                "new_versions": last_scan.new_versions,
                "conflicts_opened": last_scan.conflicts_opened,
                "started_at": last_scan.started_at.isoformat(),
                "duration_seconds": last_scan.duration_seconds,
                "finished_at": (
                    last_scan.finished_at.isoformat()
                    if last_scan.finished_at
                    else None
                ),
            }
            if last_scan
            else None
        ),
    }
    resp = JsonResponse(payload)
    resp["Cache-Control"] = "no-store"
    return resp


def _extract_bearer_token(request) -> str:
    auth = request.META.get("HTTP_AUTHORIZATION", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.META.get("HTTP_X_MEMCARD_TOKEN", "").strip()


def _parse_bool_flag(raw, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


@csrf_exempt
@require_POST
def api_trigger_scan(request):
    expected = str(get_setting("SCAN_WEBHOOK_TOKEN", "") or "")
    has_scoped_tokens = ApiToken.objects.filter(
        revoked_at__isnull=True, scopes__icontains="scan"
    ).exists()
    if not expected and not has_scoped_tokens:
        return JsonResponse(
            {
                "status": "disabled",
                "detail": "Webhook desativado: crie um Token de API (escopo scan) ou defina SCAN_WEBHOOK_TOKEN.",
            },
            status=503,
        )

    provided = _extract_bearer_token(request)
    authorized = False
    if provided:
        if expected and hmac.compare_digest(provided, expected):
            authorized = True
        elif authenticate_api_token(provided, "scan") is not None:
            authorized = True

    if not authorized:
        return JsonResponse(
            {"status": "unauthorized", "detail": "Token inválido ou ausente."},
            status=401,
        )

    body: dict = {}
    if request.content_type and "application/json" in request.content_type.lower():
        try:
            parsed = json.loads(request.body.decode("utf-8") or "{}")
            if isinstance(parsed, dict):
                body = parsed
        except ValueError:
            return JsonResponse(
                {"status": "bad_request", "detail": "Corpo JSON inválido."},
                status=400,
            )
    else:
        body = request.POST

    full = _parse_bool_flag(body.get("full"), default=False)
    notify = _parse_bool_flag(body.get("notify"), default=True)
    prune = _parse_bool_flag(body.get("prune"), default=False)
    fetch_covers = _parse_bool_flag(body.get("fetch_covers"), default=False)
    check_alerts = _parse_bool_flag(body.get("check_alerts"), default=False)

    import saves.views as views_package

    started, detail = views_package.enqueue_scan(
        full=full,
        notify=notify,
        prune=prune,
        fetch_covers=fetch_covers,
        check_alerts=check_alerts,
    )
    resp = JsonResponse(
        {"status": "accepted" if started else "already_running", "detail": detail},
        status=202 if started else 409,
    )
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@require_GET
def game_detail(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    kind_filter = request.GET.get("kind", "").strip()
    profile_filter = request.GET.get("profile", "").strip()

    versions_qs = game.versions.select_related("device").order_by(
        "-modified_at", "-detected_at"
    )
    if kind_filter:
        versions_qs = versions_qs.filter(kind=kind_filter)
    if profile_filter:
        prof_low = profile_filter.lower()
        matching_ids = [
            vid
            for vid, rel in versions_qs.values_list("id", "relative_path")
            if extract_jksv_profile_from_relpath(rel).lower() == prof_low
        ]
        versions_qs = versions_qs.filter(id__in=matching_ids)

    paginator = Paginator(versions_qs, 30)
    page_obj = paginator.get_page(request.GET.get("page"))
    versions = list(page_obj.object_list)
    for ver in versions:
        ver.has_screenshot = resolve_state_screenshot_path(ver) is not None
        ver.jksv_profile = extract_jksv_profile_from_relpath(ver.relative_path)
        ver.is_zip = is_zip_version(ver)
        ver.conversions = suggest_conversions_for_filename(ver.filename, game.platform)

    zip_versions = [
        v
        for v in game.versions.filter(pruned_at__isnull=True).order_by(
            "-modified_at", "-detected_at"
        )[:40]
        if is_zip_version(v)
    ]

    jksv_folder = resolve_game_jksv_folder(game)
    jksv_profiles = (
        list_jksv_profiles_for_folder(jksv_folder, game=game) if jksv_folder else []
    )
    connected_clients = read_all_client_statuses()
    steam_cloud_map = build_steam_cloud_game_map(connected_clients)
    steam_cloud = steam_cloud_map.get(jksv_folder.lower()) if jksv_folder else None
    if steam_cloud is None:
        steam_cloud = steam_cloud_map.get(game.name.lower())

    open_conflicts = game.conflicts.filter(resolved_at__isnull=True).prefetch_related(
        "versions"
    )
    kind_counts = {
        row["kind"]: row["total"]
        for row in game.versions.values("kind").annotate(total=Count("id"))
    }
    devices = Device.objects.all()
    same_platform_games = list(
        Game.objects.filter(platform=game.platform)
        .exclude(pk=game.pk)
        .order_by("name")
    )
    other_platform_games = list(
        Game.objects.exclude(platform=game.platform)
        .exclude(pk=game.pk)
        .order_by("platform", "name")
    )

    target_paths = {
        v.canonical_target_path for v in game.versions.only("relative_path", "origin_path")
    }
    active_save_paths = TrackedFile.objects.filter(
        relative_path__in=target_paths, missing=False,
    ).order_by("relative_path").values_list("relative_path", "last_sha256")

    return render(
        request,
        "saves/game_detail.html",
        {
            "game": game,
            "versions": versions,
            "page_obj": page_obj,
            "kind_filter": kind_filter,
            "profile_filter": profile_filter,
            "kind_counts": kind_counts,
            "kind_choices": SaveVersion.Kind.choices,
            "open_conflicts": open_conflicts,
            "devices": devices,
            "total_versions": game.versions.count(),
            "aliases": game.aliases.all(),
            "merge_candidates": same_platform_games + other_platform_games,
            "active_save_paths": active_save_paths,
            "jksv_profiles": jksv_profiles,
            "steam_cloud": steam_cloud,
            "zip_versions": zip_versions,
            "default_keep_saves": get_setting("RETENTION_KEEP_SAVES", 20),
            "retention_policy": get_setting("RETENTION_POLICY", "gfs"),
        },
    )


@login_required
@write_access_required
@require_POST
def game_upload_save(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not settings.ALLOW_RESTORE:
        messages.warning(
            request,
            "Upload direto de save está desativado (ALLOW_RESTORE=False).",
        )
        return redirect("saves:game_detail", game_id=game.pk)

    # Keep each revision paired to its own path, even with scripting disabled.
    base = None
    if "versioned_target" in request.POST:
        base, _, target_rel = request.POST["versioned_target"].partition(":")
    else:
        target_rel = request.POST.get("target_path", "").strip()
    uploaded = request.FILES.get("save_file")
    force_corrupt = request.POST.get("force_corrupt") == "1"
    if uploaded is not None:
        raw_preview = uploaded.read(64 * 1024 * 1024 + 1)
        if hasattr(uploaded, "seek"):
            uploaded.seek(0)
        prev_ver = (
            SaveVersion.objects.filter(relative_path=target_rel.lstrip("/"))
            .order_by("-modified_at", "-id")
            .only("size")
            .first()
        )
        sanity = check_save_bytes_integrity(
            raw_preview,
            filename=getattr(uploaded, "name", "") or target_rel,
            previous_size=prev_ver.size if prev_ver else None,
        )
        if sanity.is_corrupt and not force_corrupt:
            messages.error(
                request,
                f"Upload bloqueado pelo Save Sanity Check: {sanity.detail} "
                "Marque a opção de forçar envio apenas se tiver certeza de que o arquivo é válido.",
            )
            return redirect("saves:game_detail", game_id=game.pk)
        if sanity.status == "warning":
            messages.warning(request, f"Aviso de integridade: {sanity.detail}")

    try:
        if uploaded is None:
            raise ValueError("Selecione um arquivo de save para enviar.")
        publish_uploaded_save(game, target_rel, raw_preview, base_sha256=base)
        record_audit(
            request,
            AuditEvent.Action.SAVE_UPLOAD,
            target=target_rel,
            detail=f"Jogo: {game.name}",
        )
        messages.success(
            request,
            f"Save enviado para {target_rel}. A versão anterior foi preservada no histórico.",
        )
        if target_rel.startswith("retroarch/"):
            messages.info(
                request,
                "RetroArch Cloud Sync: o arquivo manifest.server foi atualizado automaticamente "
                "(quando presente) para refletir o novo hash do save.",
            )
    except UploadBaseChanged as exc:
        messages.error(request, str(exc))
    except (ValueError, PermissionError) as exc:
        messages.error(request, redact_sensitive_text(exc))
    except Exception as exc:
        messages.error(request, f"Erro ao gravar save enviado: {redact_sensitive_text(exc)}")
    return redirect("saves:game_detail", game_id=game.pk)


def _latest_versions_per_path(qs) -> list[SaveVersion]:
    seen_paths: set[str] = set()
    selected: list[SaveVersion] = []
    for ver in qs.select_related("game", "device").order_by(
        "-modified_at", "-detected_at", "-id"
    ):
        if ver.relative_path in seen_paths:
            continue
        seen_paths.add(ver.relative_path)
        selected.append(ver)
    return selected


@login_required
@require_GET
def game_download_zip(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    include_all = request.GET.get("all") == "1"
    base_qs = game.versions.filter(pruned_at__isnull=True)
    if include_all:
        versions = list(
            base_qs.select_related("game", "device").order_by(
                "-modified_at", "-detected_at", "-id"
            )
        )
    else:
        versions = _latest_versions_per_path(base_qs.filter(is_deleted_copy=False))
        if not versions:
            versions = _latest_versions_per_path(base_qs)

    if not versions:
        raise Http404("Nenhum save disponível para exportar.")

    spooled, count = build_saves_zip_bundle(
        versions, bundle_title=f"game:{game.canonical_key}"
    )
    if count == 0:
        spooled.close()
        raise Http404("Nenhum arquivo físico disponível para download.")

    suffix = "historico" if include_all else "saves"
    return FileResponse(
        spooled,
        as_attachment=True,
        filename=f"{game.canonical_key}-{suffix}.zip",
        content_type="application/zip",
    )


@login_required
@require_GET
def export_saves_zip(request):
    platform_filter = request.GET.get("platform", "").strip()
    qs = SaveVersion.objects.filter(pruned_at__isnull=True, is_deleted_copy=False)
    if platform_filter:
        qs = qs.filter(game__platform=platform_filter)

    versions = _latest_versions_per_path(qs)
    if not versions:
        raise Http404("Nenhum save disponível para exportar com este filtro.")

    title = f"platform:{platform_filter}" if platform_filter else "all-saves"
    spooled, count = build_saves_zip_bundle(versions, bundle_title=title)
    if count == 0:
        spooled.close()
        raise Http404("Nenhum arquivo físico disponível para exportar.")

    from django.utils.text import slugify

    slug = slugify(platform_filter) if platform_filter else "completo"
    return FileResponse(
        spooled,
        as_attachment=True,
        filename=f"memcard-saves-{slug or 'completo'}.zip",
        content_type="application/zip",
    )


@login_required
@write_access_required
@require_POST
def game_rename(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    old_name = game.name
    new_name = request.POST.get("name", "").strip()
    try:
        rename_game(game, new_name)
        record_audit(
            request,
            AuditEvent.Action.GAME_RENAME,
            target=game.name,
            detail=f"{old_name} → {game.name}",
        )
        messages.success(
            request,
            f"Jogo renomeado para '{game.name}'. O nome antigo foi salvo como alias para futuras varreduras.",
        )
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@write_access_required
@require_POST
def game_merge(request, game_id: int):
    source = get_object_or_404(Game, pk=game_id)
    target_id = request.POST.get("target_game_id", "").strip()
    if not target_id.isdigit():
        messages.error(request, "Selecione um jogo de destino válido para mesclar.")
        return redirect("saves:game_detail", game_id=source.pk)

    target = get_object_or_404(Game, pk=int(target_id))
    source_name = source.name
    try:
        result = merge_games(source, target)
        record_audit(
            request,
            AuditEvent.Action.GAME_MERGE,
            target=target.name,
            detail=f"Origem: {source_name} ({result['versions_moved']} versões)",
        )
        messages.success(
            request,
            f"'{source_name}' foi mesclado em '{target.name}' "
            f"({result['versions_moved']} versão(ões) e {result['conflicts_moved']} conflito(s) movidos).",
        )
        return redirect("saves:game_detail", game_id=target.pk)
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect("saves:game_detail", game_id=source.pk)


@login_required
@require_GET
def game_cover_search(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not get_setting("STEAMGRIDDB_API_KEY", ""):
        return JsonResponse(
            {
                "error": "Configure STEAMGRIDDB_API_KEY no ambiente para buscar capas.",
                "candidates": [],
            },
            status=400,
        )
    query = request.GET.get("q", "").strip() or game.name
    import saves.views as views_package

    candidates = views_package.search_cover_candidates(query, platform=game.platform)
    return JsonResponse({"query": query, "candidates": candidates})


@login_required
@write_access_required
@require_POST
def game_cover_select(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    image_url = request.POST.get("image_url", "").strip()
    sgdb_game_id = request.POST.get("sgdb_game_id", "").strip()
    try:
        ok = apply_cover_from_url(game, image_url, sgdb_game_id=sgdb_game_id)
        if ok:
            messages.success(request, f"Capa atualizada para {game.name}.")
        else:
            messages.warning(request, "Não foi possível baixar a capa selecionada.")
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@write_access_required
@require_POST
def game_cover_upload(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    uploaded = request.FILES.get("cover")
    try:
        apply_uploaded_cover(game, uploaded)
        messages.success(request, f"Capa personalizada enviada para {game.name}.")
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_GET
def version_screenshot(request, version_id: int):
    version = get_object_or_404(SaveVersion, pk=version_id)
    shot_path = resolve_state_screenshot_path(version)
    if not shot_path:
        raise Http404("Miniatura de save state não encontrada.")
    try:
        raw_shot = read_blob_bytes(shot_path)
    except OSError as exc:
        raise Http404("Miniatura de save state não pôde ser lida.") from exc
    response = FileResponse(
        io.BytesIO(raw_shot),
        content_type="image/png",
    )
    response["Cache-Control"] = "private, max-age=3600"
    return response


@login_required
@require_GET
def game_cover(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not game.cover:
        raise Http404("Capa não encontrada")
    cover_path = Path(game.cover.path)
    if not cover_path.is_file():
        raise Http404("Arquivo de capa ausente")
    content_type, _ = mimetypes.guess_type(str(cover_path))
    response = FileResponse(
        cover_path.open("rb"),
        content_type=content_type or "image/png",
    )
    response["Cache-Control"] = "private, max-age=86400"
    return response


@login_required
@require_GET
def game_banner(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not game.banner:
        raise Http404("Banner não encontrado")
    banner_path = Path(game.banner.path)
    if not banner_path.is_file():
        raise Http404("Arquivo de banner ausente")
    content_type, _ = mimetypes.guess_type(str(banner_path))
    response = FileResponse(
        banner_path.open("rb"),
        content_type=content_type or "image/png",
    )
    response["Cache-Control"] = "private, max-age=86400"
    return response


@login_required
@write_access_required
@require_POST
def game_fetch_banner(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not get_setting("STEAMGRIDDB_API_KEY", ""):
        return JsonResponse(
            {"ok": False, "detail": "Configure STEAMGRIDDB_API_KEY para buscar banners."},
            status=400,
        )

    force = request.POST.get("force") == "1"
    updated = fetch_banner_for_game(game, force=force)
    game.refresh_from_db()
    if not game.banner:
        return JsonResponse(
            {"ok": False, "detail": "Nenhum banner encontrado para este jogo."},
            status=404,
        )
    if force and not updated:
        response = JsonResponse(
            {
                "ok": False,
                "banner_url": reverse("saves:game_banner", args=[game.pk]),
                "detail": "Não foi possível atualizar o banner; a imagem anterior foi mantida.",
            },
            status=502,
        )
        response["Cache-Control"] = "no-store"
        return response

    response = JsonResponse(
        {
            "ok": True,
            "updated": updated,
            "banner_url": reverse("saves:game_banner", args=[game.pk]),
        }
    )
    response["Cache-Control"] = "no-store"
    return response


@login_required
@write_access_required
@require_POST
def game_fetch_cover(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not get_setting("STEAMGRIDDB_API_KEY", ""):
        messages.warning(
            request,
            "Configure STEAMGRIDDB_API_KEY no ambiente para baixar capas automaticamente.",
        )
        return redirect("saves:game_detail", game_id=game.pk)

    import saves.views as views_package

    started, detail = views_package.enqueue_cover_fetch(game.pk, force=True)
    if started:
        messages.success(request, detail)
    else:
        messages.warning(request, detail)
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_GET
def version_download(request, version_id: int):
    version = get_object_or_404(
        SaveVersion.objects.select_related("game"), pk=version_id
    )
    raw_bytes = read_version_bytes(version)
    if raw_bytes is None:
        raise Http404("Arquivo desta versão não está mais disponível para download.")

    original_name = Path(version.canonical_target_path).name
    stem = Path(original_name).stem
    suffix = Path(original_name).suffix
    download_name = f"{stem}_{version.short_hash}{suffix}"

    return FileResponse(
        io.BytesIO(raw_bytes),
        as_attachment=True,
        filename=download_name,
        content_type="application/octet-stream",
    )


@login_required
@write_access_required
@require_POST
def version_restore(request, version_id: int):
    version = get_object_or_404(
        SaveVersion.objects.select_related("game"), pk=version_id
    )
    if not settings.ALLOW_RESTORE:
        messages.warning(
            request,
            "Restauração direta está desativada (montagem somente leitura). "
            "Baixe a versão desejada e coloque-a manualmente na pasta de saves.",
        )
        return redirect("saves:game_detail", game_id=version.game_id)

    try:
        restore_version_to_active(version)
        scan_saves()
        record_audit(
            request,
            AuditEvent.Action.SAVE_RESTORE,
            target=version.canonical_target_path,
            detail=f"Jogo: {version.game.name} · versão {version.short_hash}",
        )
        messages.success(
            request,
            f"Versão {version.short_hash} restaurada para {version.canonical_target_path}. "
            "As versões anteriores continuam preservadas no histórico.",
        )
        if version.canonical_target_path.startswith("retroarch/"):
            messages.info(
                request,
                "RetroArch Cloud Sync: o arquivo manifest.server foi atualizado automaticamente "
                "(quando presente) para que os dispositivos baixem esta versão no próximo sync.",
            )
    except Exception as exc:
        messages.error(
            request, f"Não foi possível restaurar a versão: {redact_sensitive_text(exc)}"
        )

    return redirect("saves:game_detail", game_id=version.game_id)


@login_required
@write_access_required
@require_POST
def version_set_device(request, version_id: int):
    version = get_object_or_404(SaveVersion, pk=version_id)
    device_id = request.POST.get("device_id", "").strip()
    new_device_name = request.POST.get("new_device_name", "").strip()

    if new_device_name:
        device, _ = Device.objects.get_or_create(name=new_device_name[:50])
        version.device = device
    elif device_id:
        version.device = Device.objects.filter(pk=device_id).first()
    else:
        version.device = None

    version.save(update_fields=["device"])
    messages.success(request, "Dispositivo da versão atualizado.")
    return redirect("saves:game_detail", game_id=version.game_id)


@login_required
@require_GET
def conflict_list(request):
    show = request.GET.get("status", "open")
    qs = Conflict.objects.select_related("game", "chosen").prefetch_related(
        "versions"
    )
    if show == "resolved":
        qs = qs.filter(resolved_at__isnull=False).order_by("-resolved_at")
    elif show == "all":
        qs = qs.order_by("resolved_at", "-detected_at")
    else:
        show = "open"
        qs = qs.filter(resolved_at__isnull=True).order_by("-detected_at")

    open_count = Conflict.objects.filter(resolved_at__isnull=True).count()
    resolved_count = Conflict.objects.filter(resolved_at__isnull=False).count()

    return render(
        request,
        "saves/conflict_list.html",
        {
            "conflicts": qs,
            "show": show,
            "open_count": open_count,
            "resolved_count": resolved_count,
        },
    )


def _format_size_delta(delta_bytes: int) -> str:
    if delta_bytes == 0:
        return "Mesmo tamanho"
    sign = "+" if delta_bytes > 0 else "-"
    val = float(abs(delta_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            if unit == "B":
                return f"{sign}{int(val)} B"
            return f"{sign}{val:.1f} {unit}"
        val /= 1024
    return f"{sign}{abs(delta_bytes)} B"


def _format_time_delta(delta_seconds: float) -> str:
    total = int(round(abs(delta_seconds)))
    if total < 2:
        return "Mesmo horário"
    sign = "+" if delta_seconds > 0 else "-"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}min")
    if not parts:
        parts.append(f"{seconds}s")
    return f"{sign}{' '.join(parts[:2])}"


@login_required
@require_GET
def conflict_detail(request, conflict_id: int):
    conflict = get_object_or_404(
        Conflict.objects.select_related("game", "chosen"), pk=conflict_id
    )
    candidates = list(
        conflict.versions.select_related("device").order_by(
            "-modified_at", "-detected_at"
        )
    )

    live_disk_sha = ""
    live_disk_path = safe_resolve_under(Path(settings.SAVES_ROOT), conflict.relative_path)
    if live_disk_path and live_disk_path.is_file():
        try:
            live_disk_sha = compute_sha256(live_disk_path)
        except OSError:
            live_disk_sha = ""

    baseline = next(
        (v for v in candidates if live_disk_sha and v.sha256 == live_disk_sha),
        candidates[0] if candidates else None,
    )
    has_sync_conflict_files = False

    for ver in candidates:
        ver.has_screenshot = resolve_state_screenshot_path(ver) is not None
        ver.is_active_on_disk = bool(live_disk_sha and ver.sha256 == live_disk_sha)
        ver.is_zip = is_zip_version(ver)
        ver.zip_entries = inspect_zip_entries(ver) if ver.is_zip else None
        if ".sync-conflict-" in ver.relative_path.lower():
            sc_live = safe_resolve_under(Path(settings.SAVES_ROOT), ver.relative_path)
            if sc_live and sc_live.is_file():
                has_sync_conflict_files = True
        if baseline and ver.pk == baseline.pk:
            ver.size_delta_label = "Referência"
            ver.time_delta_label = "Referência"
        elif baseline:
            ver.size_delta_label = _format_size_delta(ver.size - baseline.size)
            ver.time_delta_label = _format_time_delta(
                (ver.modified_at - baseline.modified_at).total_seconds()
            )
        else:
            ver.size_delta_label = ""
            ver.time_delta_label = ""

    zip_candidates = [v for v in candidates if getattr(v, "zip_entries", None) is not None]
    zip_diff = (
        diff_zip_versions(zip_candidates[1], zip_candidates[0])
        if len(zip_candidates) >= 2
        else None
    )

    post_resolution_hint = ""
    if conflict.reason == Conflict.Reason.SWITCH_CONFLICT or conflict.relative_path.startswith("jksv/"):
        post_resolution_hint = (
            "Nativos / Recompilados: feche o jogo, aguarde o agente publicar a resolução "
            "e sincronize novamente antes de abrir o jogo."
        )
    elif conflict.reason == Conflict.Reason.PC_CONFLICT or conflict.relative_path.startswith("pc/"):
        post_resolution_hint = (
            "PC/Ludusavi: feche o jogo, execute o agente uma vez e confirme que o save local convergiu "
            "com a versão escolhida antes de reativar o watcher."
        )
    elif conflict.relative_path.startswith("retroarch/"):
        post_resolution_hint = (
            "RetroArch: atualize o aparelho com a versão escolhida, feche o emulador e confirme o "
            "manifest.server antes do próximo Cloud Sync."
        )

    return render(
        request,
        "saves/conflict_detail.html",
        {
            "conflict": conflict,
            "candidates": candidates,
            "has_sync_conflict_files": has_sync_conflict_files,
            "live_disk_sha": live_disk_sha,
            "zip_diff": zip_diff,
            "post_resolution_hint": post_resolution_hint,
        },
    )


@login_required
@require_GET
def conflict_download_bundle(request, conflict_id: int):
    conflict = get_object_or_404(
        Conflict.objects.select_related("game"), pk=conflict_id
    )
    candidates = list(
        conflict.versions.select_related("device").order_by(
            "-modified_at", "-detected_at"
        )
    )
    spooled, count = build_conflict_zip_bundle(conflict, candidates)
    if count == 0:
        spooled.close()
        raise Http404("Nenhum arquivo de versão disponível para download.")
    return FileResponse(
        spooled,
        as_attachment=True,
        filename=f"conflito-{conflict.pk}-{conflict.game.canonical_key}.zip",
        content_type="application/zip",
    )


@login_required
@write_access_required
@require_POST
def conflict_resolve(request, conflict_id: int):
    conflict = get_object_or_404(
        Conflict.objects.select_related("game"), pk=conflict_id
    )
    chosen_id = request.POST.get("chosen_version_id")
    action = request.POST.get("action", "mark")
    note = request.POST.get("note", "").strip()[:300]
    reason = request.POST.get("resolution_reason", "manual").strip()[:40]
    cleanup_sync = request.POST.get("cleanup_sync_conflicts") == "1"
    confirmed = request.POST.get("confirm_text", "").strip().upper() == "CONFIRMAR"

    if (action == "restore" or cleanup_sync) and not confirmed:
        messages.warning(
            request,
            "Confirmação reforçada necessária: digite CONFIRMAR para restaurar ou limpar conflitos do disco.",
        )
        return redirect("saves:conflict_detail", conflict_id=conflict.pk)

    chosen = get_object_or_404(conflict.versions, pk=chosen_id)

    if action == "restore":
        if not settings.ALLOW_RESTORE:
            messages.warning(
                request,
                "A restauração direta está desativada (ALLOW_RESTORE=False). "
                "Baixe a versão escolhida, copie manualmente e marque o conflito como resolvido.",
            )
            return redirect("saves:conflict_detail", conflict_id=conflict.pk)
        try:
            restore_version_to_active(chosen)
        except Exception as exc:
            messages.error(
                request, f"Erro ao copiar versão escolhida: {redact_sensitive_text(exc)}"
            )
            return redirect("saves:conflict_detail", conflict_id=conflict.pk)

    conflict.chosen = chosen
    conflict.resolved_at = timezone.now()
    conflict.resolution_note = note
    conflict.resolution_reason = reason
    conflict.save(update_fields=["chosen", "resolved_at", "resolution_note", "resolution_reason"])
    record_audit(
        request,
        AuditEvent.Action.CONFLICT_RESOLVE,
        target=conflict.relative_path,
        detail=(
            f"Conflito #{conflict.pk} ({conflict.game.name}) · versão {chosen.short_hash} · "
            f"ação={action} · motivo={reason or 'manual'} · limpeza_sync={cleanup_sync}"
        ),
    )

    switch_res_note = ""
    if conflict.reason == Conflict.Reason.SWITCH_CONFLICT or conflict.relative_path.startswith(
        "jksv/"
    ):
        jksv_folder = resolve_game_jksv_folder(conflict.game) or conflict.game.name
        game_slug = ""
        cdir = Path(settings.SAVES_ROOT) / "jksv" / ".memcard-conflicts"
        if cdir.is_dir():
            for desc_file in sorted(cdir.glob("*.json")):
                if desc_file.name.endswith(".resolved.json"):
                    continue
                try:
                    desc = json.loads(desc_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(desc, dict) and (
                    str(desc.get("jksv_folder") or "").strip().lower() == jksv_folder.lower()
                ):
                    game_slug = str(desc.get("slug") or desc_file.stem).strip()
                    break
        if not game_slug:
            game_slug = slugify(jksv_folder or conflict.game.name) or "game"
        chosen_side = "pc" if chosen.kind == SaveVersion.Kind.PC else "switch"
        presets = build_webdav_presets(request_host=request.get_host())
        origin = presets[0]["url"] if presets else None
        published, _method = publish_switch_conflict_resolution(
            game_slug=game_slug,
            jksv_folder=jksv_folder,
            chosen_side=chosen_side,
            chosen_zip=chosen.filename,
            conflict_id=conflict.pk,
            origin=origin,
            username=settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
            password=settings.WEBDAV_PASS or None,
        )
        if published:
            switch_res_note = (
                f" Diretiva ({chosen_side.upper()}) publicada para o agente Switch Sync aplicar automaticamente."
            )
    elif conflict.reason == Conflict.Reason.PC_CONFLICT or conflict.relative_path.startswith(
        "pc/"
    ):
        pc_folder = conflict.game.name
        game_slug = ""
        cdir = Path(settings.SAVES_ROOT) / "pc" / ".memcard-conflicts"
        if cdir.is_dir():
            for desc_file in sorted(cdir.glob("*.json")):
                if desc_file.name.endswith(".resolved.json"):
                    continue
                try:
                    desc = json.loads(desc_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(desc, dict) and (
                    str(desc.get("pc_folder") or desc.get("game") or "").strip().lower()
                    == pc_folder.lower()
                ):
                    game_slug = str(desc.get("slug") or desc_file.stem).strip()
                    pc_folder = str(desc.get("pc_folder") or pc_folder).strip()
                    break
        if not game_slug:
            game_slug = slugify(pc_folder) or "game"
        chosen_side = "local" if chosen.is_deleted_copy else "remote"
        presets = build_webdav_presets(request_host=request.get_host())
        origin = presets[0]["url"] if presets else None
        published, _method = publish_pc_conflict_resolution(
            game_slug=game_slug,
            pc_folder=pc_folder,
            chosen_side=chosen_side,
            conflict_id=conflict.pk,
            origin=origin,
            username=settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
            password=settings.WEBDAV_PASS or None,
        )
        if published:
            switch_res_note = (
                f" Diretiva ({chosen_side.upper()}) publicada para o agente memcard-pc-sync aplicar automaticamente."
            )

    cleaned_count = 0
    if cleanup_sync and settings.ALLOW_RESTORE:
        try:
            cleaned_count = cleanup_sync_conflict_files(conflict)
        except Exception as exc:
            messages.warning(
                request, f"Conflito resolvido, mas erro ao limpar .sync-conflict-*: {exc}"
            )

    if action == "restore":
        # Re-scan registers the restored active file after conflict is marked resolved
        scan_saves(wait_for_lock=True)

    cleanup_note = (
        f" {cleaned_count} arquivo(s) .sync-conflict-* removido(s) da pasta ativa (snapshots preservados)."
        if cleaned_count
        else ""
    )

    if action == "restore":
        messages.success(
            request,
            f"Conflito resolvido: versão {chosen.short_hash} aplicada ao caminho ativo "
            f"e todas as outras versões foram mantidas no histórico.{cleanup_note}{switch_res_note}",
        )
        if chosen.canonical_target_path.startswith("retroarch/"):
            messages.info(
                request,
                "RetroArch Cloud Sync: o arquivo manifest.server foi atualizado automaticamente "
                "(quando presente) para refletir a versão escolhida.",
            )
    else:
        messages.success(
            request,
            f"Conflito marcado como resolvido com a versão {chosen.short_hash}.{cleanup_note}{switch_res_note}",
        )
    return redirect("saves:conflict_list")


@login_required
@require_GET
def scan_history(request):
    runs = ScanRun.objects.order_by("-started_at")[:50]
    return render(
        request,
        "saves/scan_history.html",
        {
            "runs": runs,
            "saves_root": str(settings.SAVES_ROOT),
            "conflict_window": get_setting("CONFLICT_WINDOW_MINUTES", 30),
            "scan_is_running": is_scan_active(),
            "has_webhook_token": bool(get_setting("SCAN_WEBHOOK_TOKEN", "")),
            "ignore_rules": IgnoreRule.objects.all(),
            "env_ignore_patterns": get_setting("EXTRA_IGNORED_PATTERNS", []),
            "title_serials": TitleSerial.objects.all(),
            "notification_channels": get_configured_notification_channels(),
            "background_jobs": list(BackgroundJob.objects.all()[:20]),
            "scanner_alive": is_scanner_worker_alive(),
        },
    )


@login_required
@write_access_required
@require_POST
def test_notification(request):
    channels = get_configured_notification_channels()
    if not channels:
        messages.warning(
            request,
            "Nenhum canal de notificação configurado (.env: TELEGRAM_BOT_TOKEN/CHAT_ID, "
            "DISCORD_WEBHOOK_URL ou NTFY_URL).",
        )
        return redirect("saves:scan_history")

    succeeded, failed = send_test_notification()
    if succeeded and not failed:
        messages.success(
            request,
            f"Alerta de teste enviado com sucesso para: {', '.join(succeeded)}.",
        )
    elif succeeded and failed:
        messages.warning(
            request,
            f"Alerta enviado para {', '.join(succeeded)}, mas falhou em: {', '.join(failed)}.",
        )
    else:
        messages.error(
            request,
            f"Falha ao enviar alerta de teste em: {', '.join(failed)}. Verifique as credenciais no .env.",
        )
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def ignore_rule_add(request):
    pattern = request.POST.get("pattern", "").strip()
    notes = request.POST.get("notes", "").strip()[:200]
    if not pattern:
        messages.error(request, "Informe um padrão (ex.: .bsv, retroarch/custom/ ou *.bak).")
        return redirect("saves:scan_history")
    rule, created = IgnoreRule.objects.get_or_create(
        pattern=pattern[:200],
        defaults={"notes": notes, "enabled": True},
    )
    if created:
        messages.success(request, f"Regra de exclusão '{rule.pattern}' adicionada.")
    else:
        if not rule.enabled:
            rule.enabled = True
            rule.save(update_fields=["enabled"])
        messages.info(request, f"A regra '{rule.pattern}' já existia e está ativa.")
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def ignore_rule_toggle(request, rule_id: int):
    rule = get_object_or_404(IgnoreRule, pk=rule_id)
    rule.enabled = not rule.enabled
    rule.save(update_fields=["enabled"])
    state = "ativada" if rule.enabled else "desativada"
    messages.success(request, f"Regra '{rule.pattern}' {state}.")
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def ignore_rule_delete(request, rule_id: int):
    rule = get_object_or_404(IgnoreRule, pk=rule_id)
    pat = rule.pattern
    rule.delete()
    messages.success(request, f"Regra '{pat}' removida.")
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def cleanup_ignored(request):
    summary = cleanup_ignored_records()
    messages.success(
        request,
        f"Limpeza concluída: {summary['games_deleted']} jogo(s), "
        f"{summary['versions_deleted']} versão(ões), "
        f"{summary['conflicts_deleted']} conflito(s) e "
        f"{summary['tracked_deleted']} rastreado(s) removidos.",
    )
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def title_serial_add(request):
    serial = request.POST.get("serial", "").strip().upper()
    title = request.POST.get("title", "").strip()[:200]
    platform = request.POST.get("platform", "").strip()[:50]
    if not serial or not title:
        messages.error(request, "Informe o serial (ex.: SLUS-20624) e o título do jogo.")
        return redirect("saves:scan_history")
    obj, _ = TitleSerial.objects.update_or_create(
        serial=serial[:64],
        defaults={"title": title, "platform": platform},
    )
    messages.success(request, f"Serial '{obj.serial}' mapeado para '{obj.title}'.")
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def title_serial_delete(request, serial_id: int):
    obj = get_object_or_404(TitleSerial, pk=serial_id)
    code = obj.serial
    obj.delete()
    messages.success(request, f"Mapeamento do serial '{code}' removido.")
    return redirect("saves:scan_history")


@login_required
@write_access_required
@require_POST
def reprocess_serials(request):
    res = reprocess_serial_games()
    messages.success(
        request,
        f"Seriais aplicados aos jogos existentes: {res['renamed']} renomeado(s), {res['merged']} mesclado(s).",
    )
    return redirect("saves:scan_history")


@login_required
@require_GET
def connect_hub(request):
    presets = build_webdav_presets(request_host=request.get_host())
    default_origin = presets[0]["url"]
    devices_with_webdav = list(
        Device.objects.exclude(webdav_username="").order_by("name")
    )
    selected_device = None
    sel_dev_id = request.GET.get("device", "").strip()
    if sel_dev_id.isdigit():
        selected_device = next(
            (d for d in devices_with_webdav if d.pk == int(sel_dev_id)),
            None,
        )
    webdav_user = (
        selected_device.webdav_username
        if selected_device and selected_device.webdav_username
        else (settings.WEBDAV_USER or DEFAULT_WEBDAV_USER)
    )
    folder_status = get_provider_folder_status()
    missing_folders = [
        name for name, info in folder_status.items() if not info["exists"]
    ]

    from saves.services.app_releases import get_app_releases
    from saves.version import get_version_info
    from saves.views.device_pairing import resolve_panel_pairing_origin

    advanced = request.GET.get("advanced") == "1"
    jksv_folders = list_jksv_game_folders() if advanced else []
    jksv_profiles = list_jksv_profiles() if advanced else []
    app_releases = get_app_releases()
    panel_pairing_origin, _ = resolve_panel_pairing_origin(request)
    if not panel_pairing_origin:
        panel_pairing_origin = (
            f"https://{request.get_host()}"
            if request.is_secure()
            else f"http://{request.get_host()}"
        )
    panel_loopback_only = str(getattr(settings, "PANEL_BIND_IP", "") or "").strip() in {
        "127.0.0.1",
        "localhost",
        "::1",
    }
    context = {
        "presets": presets,
        "default_origin": default_origin,
        "panel_pairing_origin": panel_pairing_origin,
        "panel_loopback_only": panel_loopback_only,
        "webdav_user": webdav_user,
        "devices_with_webdav": devices_with_webdav,
        "selected_device": selected_device,
        "htpasswd_active": htpasswd_file_active(),
        "password_placeholder": PASSWORD_PLACEHOLDER,
        "has_webdav_pass": bool(settings.WEBDAV_PASS),
        "default_emulator": DEFAULT_EMULATOR_FOLDER,
        "folder_status": folder_status,
        "folder_status_list": list(folder_status.values()),
        "missing_folders": missing_folders,
        "saves_root": str(settings.SAVES_ROOT),
        "jksv_folders": jksv_folders,
        "jksv_profiles": jksv_profiles,
        "app_releases": app_releases,
        "version_info": get_version_info(),
        "deep_link_url": reverse("saves:connect_desktop_deep_link"),
        "advanced": advanced,
        "snippets": {"retroarch": render_retroarch_cfg(default_origin, webdav_user, PASSWORD_PLACEHOLDER)},
    }
    if not advanced:
        return render(request, "saves/connect.html", context)
    context.update({
        "switch_agent_info": get_switch_pc_sync_agent_info(),
        "connected_clients": read_all_client_statuses(
            origin=default_origin, username=webdav_user, password=settings.WEBDAV_PASS or None,
        ),
        "snippets": {
            "retroarch": render_retroarch_cfg(
                default_origin, webdav_user, PASSWORD_PLACEHOLDER
            ),
            "jksv": render_jksv_webdav_json(
                default_origin, webdav_user, PASSWORD_PLACEHOLDER
            ),
            "jksv_pc_rclone": render_jksv_pc_rclone_cmd(
                default_origin, webdav_user, PASSWORD_PLACEHOLDER
            ),
            "switch_sync_json": render_switch_sync_json(jksv_folders),
            "switch_sync_launch_options": render_switch_sync_launch_options(
                jksv_folders[0] if jksv_folders else "Super Mario Odyssey"
            ),
            "switch_sync_service": render_switch_sync_systemd_service(),
            "switch_sync_timer": render_switch_sync_systemd_timer(),
            "switch_sync_install": render_switch_sync_systemd_install_cmd(),
            "ludusavi_rclone": render_ludusavi_rclone_cmd(
                default_origin, webdav_user, PASSWORD_PLACEHOLDER
            ),
            "ludusavi_service": render_ludusavi_systemd_service(),
            "ludusavi_timer": render_ludusavi_systemd_timer(),
            "ludusavi_systemd_install": render_ludusavi_systemd_install_cmd(),
            "standalone_rclone": render_standalone_rclone_cmd(
                default_origin,
                webdav_user,
                PASSWORD_PLACEHOLDER,
                DEFAULT_EMULATOR_FOLDER,
            ),
            "curl_test": render_curl_test_cmd(
                default_origin, webdav_user, PASSWORD_PLACEHOLDER, "retroarch"
            ),
        },
    })
    context["editable_configs"] = [
        {"label": label, "artifact": key, "content": context["snippets"][key]}
        for key, label in (("jksv", "JKSV"), ("retroarch", "RetroArch"))
    ]
    context["steam_downloads"] = [
        {"artifact": "steam-rom-manager-preset", "name": "preset JSON"},
        {"artifact": "steam-rom-manager-script", "name": "memcard-srm.sh"},
        {"artifact": "steam-rom-manager-desktop", "name": "memcard-srm-desktop.py"},
    ]
    context["outdated_clients"] = [
        c for c in context["connected_clients"] if c.get("agent_outdated")
    ]
    return render(request, "saves/connect.html", context)


@login_required
@require_GET
def connect_download_app(request, platform: str):
    """Serve o binário local de fallback ou redireciona para a release oficial no GitHub."""
    from saves.services.app_releases import get_app_releases, resolve_local_release_file

    if platform not in {"pc-appimage", "mobile-apk"}:
        return HttpResponseNotFound("Plataforma não suportada.")

    releases = get_app_releases()
    entry = releases.get("pc_appimage" if platform == "pc-appimage" else "mobile_apk") or {}
    if entry.get("source") == "github" and str(entry.get("download_url") or "").startswith("https://"):
        return redirect(entry["download_url"])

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
    return FileResponse(
        local_path.open("rb"),
        as_attachment=True,
        filename=local_path.name,
        content_type="application/octet-stream",
    )


@login_required
@require_GET
def updates_hub(request):
    """Sub-aba Configurações › Atualizações (Painel Web, releases oficiais e dispositivos)."""
    from saves.services.app_releases import get_app_releases
    from saves.services.observability import SCANNER_VERSION
    from saves.version import get_version_info

    force_refresh = request.GET.get("refresh") == "1"
    releases = get_app_releases(force_refresh=force_refresh)
    ver_info = get_version_info()
    presets = build_webdav_presets(request_host=request.get_host())
    default_origin = presets[0]["url"]
    connected_clients = read_all_client_statuses(
        origin=default_origin,
        username=settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
        password=settings.WEBDAV_PASS or None,
    )
    devices = list(Device.objects.order_by("name"))
    return render(
        request,
        "saves/updates.html",
        {
            "version_info": ver_info,
            "scanner_version": SCANNER_VERSION,
            "app_releases": releases,
            "devices": devices,
            "connected_clients": connected_clients,
            "panel_image": os.environ.get(
                "MEMCARD_PANEL_IMAGE",
                f"ghcr.io/{ver_info['github_repo']}/memcard-panel:latest",
            ),
            "watchtower_enabled": os.environ.get("AUTO_UPDATE_ENABLED", "0") == "1",
        },
    )


@require_GET
def connect_switch_sync_agent(request):
    """Serve o script cliente `switch-pc-sync.py` (com headers de versão/SHA-256 e proteção opcional por token)."""
    if bool(get_setting("REQUIRE_AGENT_TOKEN", False)):
        user_ok = bool(
            getattr(request, "user", None) and request.user.is_authenticated
        )
        if not user_ok:
            provided = (
                _extract_bearer_token(request)
                or request.GET.get("token", "").strip()
            )
            legacy_expected = str(get_setting("SCAN_WEBHOOK_TOKEN", "") or "")
            token_ok = bool(
                provided
                and (
                    authenticate_api_token(provided, "agent") is not None
                    or (legacy_expected and hmac.compare_digest(provided, legacy_expected))
                )
            )
            if not token_ok:
                return JsonResponse(
                    {
                        "status": "unauthorized",
                        "detail": "Token de API (escopo 'agent') obrigatório para baixar o agente.",
                    },
                    status=401,
                )

    info = get_switch_pc_sync_agent_info()
    if request.GET.get("meta") == "1" or request.GET.get("format") == "json":
        resp = JsonResponse(info)
        resp["Cache-Control"] = "no-store"
        return resp
    script_src = load_switch_pc_sync_script()
    resp = HttpResponse(script_src, content_type="text/x-python; charset=utf-8")
    resp["Content-Disposition"] = 'inline; filename="switch-pc-sync.py"'
    resp["X-MemCard-Agent-Version"] = str(info["version"])
    resp["X-MemCard-Agent-SHA256"] = str(info["sha256"])
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@require_GET
def connect_pc_save_sync_agent(request):
    """Serve o script cliente `pc-save-sync.py` (memcard-pc-sync) com headers de versão/SHA-256."""
    if bool(get_setting("REQUIRE_AGENT_TOKEN", False)):
        user_ok = bool(
            getattr(request, "user", None) and request.user.is_authenticated
        )
        if not user_ok:
            provided = (
                _extract_bearer_token(request)
                or request.GET.get("token", "").strip()
            )
            legacy_expected = str(get_setting("SCAN_WEBHOOK_TOKEN", "") or "")
            token_ok = bool(
                provided
                and (
                    authenticate_api_token(provided, "agent") is not None
                    or (legacy_expected and hmac.compare_digest(provided, legacy_expected))
                )
            )
            if not token_ok:
                return JsonResponse(
                    {
                        "status": "unauthorized",
                        "detail": "Token de API (escopo 'agent') obrigatório para baixar o agente.",
                    },
                    status=401,
                )

    info = get_pc_save_sync_agent_info()
    if request.GET.get("meta") == "1" or request.GET.get("format") == "json":
        resp = JsonResponse(info)
        resp["Cache-Control"] = "no-store"
        return resp
    script_src = load_pc_save_sync_script()
    resp = HttpResponse(script_src, content_type="text/x-python; charset=utf-8")
    resp["Content-Disposition"] = 'inline; filename="pc-save-sync.py"'
    resp["X-MemCard-Agent-Version"] = str(info["version"])
    resp["X-MemCard-Agent-SHA256"] = str(info["sha256"])
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@login_required
@write_access_required
@require_POST
def connect_reveal_password(request):
    record_audit(
        request,
        AuditEvent.Action.REVEAL_PASSWORD,
        target="WEBDAV_PASS",
        detail="Senha WebDAV revelada na aba Conectar.",
    )
    if not settings.WEBDAV_PASS:
        response = JsonResponse(
            {"configured": False, "password": ""}, status=200
        )
    else:
        response = JsonResponse(
            {"configured": True, "password": settings.WEBDAV_PASS}, status=200
        )
    response["Cache-Control"] = "no-store"
    return response


CONNECT_DOWNLOAD_SPECS: dict[str, tuple[str, str]] = {
    "steam-rom-manager-preset": (
        "memcard-steam-rom-manager.json",
        "application/json; charset=utf-8",
    ),
    "steam-rom-manager-script": (
        "memcard-srm.sh",
        "text/x-shellscript; charset=utf-8",
    ),
    "steam-rom-manager-desktop": (
        "memcard-srm-desktop.py",
        "text/x-python; charset=utf-8",
    ),
    "jksv": ("webdav.json", "application/json; charset=utf-8"),
    "jksv-pc-rclone": ("jksv-pc-rclone.sh", "text/x-shellscript; charset=utf-8"),
    "switch-sync-config": ("switch-sync.json", "application/json; charset=utf-8"),
    "switch-sync-service": ("switch-sync.service", "text/plain; charset=utf-8"),
    "switch-sync-timer": ("switch-sync.timer", "text/plain; charset=utf-8"),
    "switch-sync-install": ("install-switch-sync-timer.sh", "text/x-shellscript; charset=utf-8"),
    "switch-sync-all-in-one": ("instalar-switch-sync.sh", "text/x-shellscript; charset=utf-8"),
    "switch-sync-windows": ("instalar-switch-sync.ps1", "text/plain; charset=utf-8"),
    "switch-sync-macos": ("instalar-switch-sync-macos.sh", "text/x-shellscript; charset=utf-8"),
    "switch-sync-android": ("instalar-switch-sync-android.sh", "text/x-shellscript; charset=utf-8"),
    "retroarch": ("retroarch.cfg.snippet", "text/plain; charset=utf-8"),
    "ludusavi-rclone": ("ludusavi-rclone.sh", "text/x-shellscript; charset=utf-8"),
    "ludusavi-service": ("ludusavi-sync.service", "text/plain; charset=utf-8"),
    "ludusavi-timer": ("ludusavi-sync.timer", "text/plain; charset=utf-8"),
    "ludusavi-install": ("install-ludusavi-timer.sh", "text/x-shellscript; charset=utf-8"),
    "pc-sync-all-in-one": ("instalar-pc-sync.sh", "text/x-shellscript; charset=utf-8"),
    "pc-desktop-assistant": ("criar-atalho-memcard.sh", "text/x-shellscript; charset=utf-8"),
    "pc-sync-windows": ("instalar-pc-sync.ps1", "text/plain; charset=utf-8"),
    "pc-sync-macos": ("instalar-pc-sync-macos.sh", "text/x-shellscript; charset=utf-8"),
    "pc-sync-config": ("pc-sync.json", "application/json; charset=utf-8"),
    "standalone-rclone": ("standalone-rclone.sh", "text/x-shellscript; charset=utf-8"),
}
MAX_CUSTOM_CONFIG_BYTES = 65536


@login_required
@require_POST
def connect_download(request, artifact: str):
    spec = CONNECT_DOWNLOAD_SPECS.get(artifact)
    if spec is None:
        raise Http404("Arquivo de configuração não suportado.")
    filename, content_type = spec

    if artifact == "steam-rom-manager-preset":
        custom_content = (
            Path(__file__).parent
            / "presets"
            / "steam-rom-manager-memcard.json"
        ).read_text(encoding="utf-8")
    elif artifact == "steam-rom-manager-script":
        script = (
            Path(__file__).parent
            / "client_scripts"
            / "memcard_srm.sh"
        ).read_text(encoding="utf-8")
        parsers = json.loads(
            (
                Path(__file__).parent
                / "presets"
                / "steam-rom-manager-memcard.json"
            ).read_text(encoding="utf-8")
        )
        if not isinstance(parsers, list) or len(parsers) != 1:
            raise ValueError("O preset SRM do MemCard deve conter exatamente um parser.")
        custom_content = script.replace(
            "__MEMCARD_PRESET_JSON__",
            json.dumps(parsers[0], ensure_ascii=False, indent=2),
        )
    elif artifact == "steam-rom-manager-desktop":
        custom_content = (
            Path(__file__).parent
            / "client_scripts"
            / "memcard_srm_desktop.py"
        ).read_text(encoding="utf-8")
    else:
        custom_content = request.POST.get("custom_content")
    if custom_content is not None and custom_content.strip():
        normalized = custom_content.replace("\r\n", "\n").replace("\r", "\n")
        if len(normalized.encode("utf-8")) > MAX_CUSTOM_CONFIG_BYTES:
            return HttpResponse(
                "Conteúdo do arquivo excede o limite permitido.", status=400
            )
        if not normalized.endswith("\n"):
            normalized += "\n"
        content = normalized
    else:
        presets = build_webdav_presets(request_host=request.get_host())
        origin = normalize_origin(
            request.POST.get("origin", ""), fallback=presets[0]["url"]
        )
        username = (
            request.POST.get("username", "").strip()
            or settings.WEBDAV_USER
            or DEFAULT_WEBDAV_USER
        )
        custom_password = request.POST.get("password", "")
        use_env_password = request.POST.get("use_env_password") == "1"

        if custom_password:
            password = custom_password
        elif use_env_password and settings.WEBDAV_PASS:
            password = settings.WEBDAV_PASS
        else:
            password = PASSWORD_PLACEHOLDER

        emulator = request.POST.get("emulator", "") or DEFAULT_EMULATOR_FOLDER

        if artifact == "jksv":
            content = render_jksv_webdav_json(origin, username, password)
        elif artifact == "jksv-pc-rclone":
            content = render_jksv_pc_rclone_cmd(origin, username, password)
        elif artifact == "switch-sync-config":
            content = render_switch_sync_json()
        elif artifact == "switch-sync-service":
            content = render_switch_sync_systemd_service()
        elif artifact == "switch-sync-timer":
            content = render_switch_sync_systemd_timer()
        elif artifact == "switch-sync-install":
            content = render_switch_sync_systemd_install_cmd()
        elif artifact == "switch-sync-all-in-one":
            cfg_override = request.POST.get("config_json", "").strip()
            if cfg_override:
                if len(cfg_override.encode("utf-8")) > MAX_CUSTOM_CONFIG_BYTES:
                    return HttpResponse(
                        "Configuração JSON excede o limite permitido.", status=400
                    )
                try:
                    cfg_override = save_switch_sync_payload(
                        cfg_override,
                        origin=origin,
                        username=username,
                        password=password if password != PASSWORD_PLACEHOLDER else None,
                    )
                except ValueError:
                    return HttpResponse("JSON de configuração inválido.", status=400)
            agent_url = request.build_absolute_uri(
                reverse("saves:connect_switch_sync_agent")
            )
            content = render_switch_sync_all_in_one_installer(
                origin,
                username,
                password,
                config_json=cfg_override or None,
                agent_url=agent_url,
            )
        elif artifact == "switch-sync-windows":
            agent_url = request.build_absolute_uri(
                reverse("saves:connect_switch_sync_agent")
            )
            cfg_override = request.POST.get("config_json", "").strip()
            content = render_switch_sync_windows_installer(
                origin,
                username,
                password,
                config_json=cfg_override or None,
                agent_url=agent_url,
            )
        elif artifact == "switch-sync-macos":
            agent_url = request.build_absolute_uri(
                reverse("saves:connect_switch_sync_agent")
            )
            cfg_override = request.POST.get("config_json", "").strip()
            content = render_switch_sync_macos_installer(
                origin,
                username,
                password,
                config_json=cfg_override or None,
                agent_url=agent_url,
            )
        elif artifact == "switch-sync-android":
            emu_name = request.POST.get("android_emu_name", "").strip() or "Eden Android"
            emu_dir = (
                request.POST.get("android_emu_dir", "").strip()
                or "/storage/emulated/0/Eden/nand/user/save/0000000000000000"
            )
            create_missing = request.POST.get("android_create_missing", "1") == "1"
            agent_url = request.build_absolute_uri(
                reverse("saves:connect_switch_sync_agent")
            )
            content = render_switch_sync_android_installer(
                origin,
                username,
                password,
                emu_name=emu_name,
                emu_root_dir=emu_dir,
                create_missing=create_missing,
                agent_url=agent_url,
            )
        elif artifact == "retroarch":
            content = render_retroarch_cfg(origin, username, password)
        elif artifact == "ludusavi-rclone":
            content = render_ludusavi_rclone_cmd(origin, username, password)
        elif artifact == "ludusavi-service":
            content = render_ludusavi_systemd_service()
        elif artifact == "ludusavi-timer":
            content = render_ludusavi_systemd_timer()
        elif artifact == "ludusavi-install":
            content = render_ludusavi_systemd_install_cmd()
        elif artifact == "pc-sync-all-in-one":
            pc_agent_url = request.build_absolute_uri(
                reverse("saves:connect_pc_save_sync_agent")
            )
            content = render_pc_sync_all_in_one_installer(
                origin, username, password, agent_url=pc_agent_url
            )
        elif artifact == "pc-desktop-assistant":
            content = render_pc_desktop_assistant()
        elif artifact == "pc-sync-windows":
            pc_agent_url = request.build_absolute_uri(
                reverse("saves:connect_pc_save_sync_agent")
            )
            content = render_pc_sync_windows_installer(
                origin, username, password, agent_url=pc_agent_url
            )
        elif artifact == "pc-sync-macos":
            pc_agent_url = request.build_absolute_uri(
                reverse("saves:connect_pc_save_sync_agent")
            )
            content = render_pc_sync_macos_installer(
                origin, username, password, agent_url=pc_agent_url
            )
        elif artifact == "pc-sync-config":
            pc_agent_url = request.build_absolute_uri(
                reverse("saves:connect_pc_save_sync_agent")
            )
            content = render_pc_sync_config_json(agent_url=pc_agent_url)
        elif artifact == "standalone-rclone":
            content = render_standalone_rclone_cmd(origin, username, password, emulator)
        else:
            raise Http404("Arquivo de configuração não suportado.")

    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@write_access_required
@require_POST
def connect_save_switch_sync(request):
    raw_json = request.POST.get("config_json", "").strip()
    if not raw_json or len(raw_json.encode("utf-8")) > MAX_CUSTOM_CONFIG_BYTES:
        return JsonResponse(
            {"ok": False, "detail": "Configuração vazia ou excede o limite."},
            status=400,
        )
    presets = build_webdav_presets(request_host=request.get_host())
    origin = normalize_origin(
        request.POST.get("origin", ""), fallback=presets[0]["url"]
    )
    username = (
        request.POST.get("username", "").strip()
        or settings.WEBDAV_USER
        or DEFAULT_WEBDAV_USER
    )
    custom_password = request.POST.get("password", "")
    password = custom_password or settings.WEBDAV_PASS or ""
    try:
        _, published, method = save_switch_sync_payload(
            raw_json,
            origin=origin,
            username=username,
            password=password or None,
            return_meta=True,
        )
    except ValueError as exc:
        return JsonResponse({"ok": False, "detail": str(exc)}, status=400)
    if published:
        detail = (
            "Configuração salva no painel e publicada em /jksv/ — "
            "o PC já vai receber a atualização automaticamente sem precisar baixar o instalador de novo!"
        )
    else:
        detail = "Lista de jogos salva no painel! Na próxima vez ela já abrirá preenchida."
    resp = JsonResponse({"ok": True, "published": published, "method": method, "detail": detail})
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@require_POST
def connect_test_webdav(request):
    presets = build_webdav_presets(request_host=request.get_host())
    origin = normalize_origin(
        request.POST.get("origin", ""), fallback=presets[0]["url"]
    )
    username = (
        request.POST.get("username", "").strip()
        or settings.WEBDAV_USER
        or DEFAULT_WEBDAV_USER
    )
    custom_password = request.POST.get("password", "")
    use_env_password = request.POST.get("use_env_password") == "1"
    if custom_password:
        password = custom_password
    elif use_env_password and settings.WEBDAV_PASS:
        password = settings.WEBDAV_PASS
    else:
        password = settings.WEBDAV_PASS or ""

    allowed_folders = {name for name, _ in PROVIDER_FOLDERS}
    folder = request.POST.get("folder", "retroarch").strip().lower()
    if folder not in allowed_folders:
        folder = "retroarch"

    target_url = f"{origin}/{folder}/"
    try:
        resp = requests.request(
            "PROPFIND",
            target_url,
            auth=(username, password),
            headers={"Depth": "0", "User-Agent": "MemCard-Diagnostic/1.0"},
            timeout=6,
        )
        ok = resp.status_code in {200, 207}
        if ok:
            detail = f"Conexão WebDAV OK (HTTP {resp.status_code}) em {target_url}."
        elif resp.status_code == 401:
            detail = f"Autenticação recusada (HTTP 401) em {target_url}. Confira usuário e senha."
        elif resp.status_code == 404:
            detail = f"Servidor respondeu, mas a pasta /{folder}/ não existe (HTTP 404)."
        else:
            detail = f"Resposta inesperada HTTP {resp.status_code} em {target_url}."
        payload = {"ok": ok, "status_code": resp.status_code, "url": target_url, "detail": detail}
    except Exception as exc:
        payload = {
            "ok": False,
            "status_code": None,
            "url": target_url,
            "detail": f"Não foi possível conectar em {target_url}: {exc}",
        }

    response = JsonResponse(payload)
    response["Cache-Control"] = "no-store"
    return response


@login_required
@write_access_required
@require_POST
def connect_create_folders(request):
    saves_root = Path(settings.SAVES_ROOT)
    created: list[str] = []
    try:
        for folder, _ in PROVIDER_FOLDERS:
            target = saves_root / folder
            if not target.exists():
                target.mkdir(parents=True, exist_ok=True)
                created.append(folder)
        if created:
            messages.success(
                request,
                f"Pasta(s) criada(s) em SAVES_ROOT: {', '.join(f'/{f}/' for f in created)}.",
            )
        else:
            messages.info(request, "Todas as pastas de provedores já existem em SAVES_ROOT.")
    except OSError as exc:
        messages.warning(
            request,
            f"Não foi possível criar pastas (SAVES_ROOT provavelmente montado em somente leitura): {exc}",
        )
    return redirect("saves:connect_hub")


@login_required
@require_GET
def device_list(request):
    devices = list(
        Device.objects.prefetch_related("api_tokens")
        .annotate(
            version_count=Count("versions", distinct=True),
            last_seen=Max("versions__modified_at"),
        )
        .order_by("name")
    )
    ht_users = list_htpasswd_users()
    ht_map = {u["username"].lower(): u for u in ht_users}
    for dev in devices:
        info = ht_map.get((dev.webdav_username or "").lower())
        dev.has_htpasswd = info is not None
        dev.htpasswd_scheme = info["scheme"] if info else ""
        dev.active_api_tokens = [
            tok for tok in dev.api_tokens.all() if tok.revoked_at is None
        ]
    return render(
        request,
        "saves/devices.html",
        {
            "devices": devices,
            "htpasswd_users": ht_users,
            "htpasswd_active": htpasswd_file_active(),
            "htpasswd_path": str(get_htpasswd_path()),
        },
    )


@login_required
@write_access_required
@require_POST
def device_create(request):
    name = request.POST.get("name", "").strip()[:50]
    notes = request.POST.get("notes", "").strip()[:200]
    if not name:
        messages.error(request, "Informe o nome do dispositivo.")
        return redirect("saves:device_list")
    if Device.objects.filter(name__iexact=name).exists():
        messages.warning(request, f"Já existe um dispositivo chamado '{name}'.")
        return redirect("saves:device_list")
    Device.objects.create(name=name, notes=notes)
    messages.success(request, f"Dispositivo '{name}' criado.")
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def device_update(request, device_id: int):
    device = get_object_or_404(Device, pk=device_id)
    new_name = request.POST.get("name", "").strip()[:50]
    notes = request.POST.get("notes", "").strip()[:200]
    if not new_name:
        messages.error(request, "O nome do dispositivo não pode ficar vazio.")
        return redirect("saves:device_list")
    if Device.objects.filter(name__iexact=new_name).exclude(pk=device.pk).exists():
        messages.error(request, f"Já existe outro dispositivo chamado '{new_name}'.")
        return redirect("saves:device_list")
    device.name = new_name
    device.slug = slugify(new_name) or device.slug
    device.notes = notes
    device.save(update_fields=["name", "slug", "notes"])
    messages.success(request, f"Dispositivo '{device.name}' atualizado.")
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def device_revoke_access(request, device_id: int):
    device = get_object_or_404(Device, pk=device_id)
    now = timezone.now()
    tokens_revoked = ApiToken.objects.filter(
        device=device, revoked_at__isnull=True
    ).update(revoked_at=now)
    username = (device.webdav_username or "").strip()
    webdav_removed = False
    if username:
        webdav_removed = bool(delete_htpasswd_user(username))
        device.webdav_username = ""
        device.save(update_fields=["webdav_username"])
    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target=f"device:{device.pk}",
        detail=(
            f"Acesso revogado de '{device.name}' "
            f"(tokens={tokens_revoked}, webdav_removed={webdav_removed})"
        ),
    )
    messages.success(
        request,
        f"Acesso de '{device.name}' revogado ({tokens_revoked} token(s) API).",
    )
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def device_delete(request, device_id: int):
    device = get_object_or_404(Device, pk=device_id)
    name = device.name
    now = timezone.now()
    tokens_revoked = ApiToken.objects.filter(
        device=device, revoked_at__isnull=True
    ).update(revoked_at=now)
    username = (device.webdav_username or "").strip()
    webdav_removed = False
    if username:
        webdav_removed = bool(delete_htpasswd_user(username))
    device.delete()
    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target=f"device:{device_id}",
        detail=(
            f"Dispositivo '{name}' removido "
            f"(tokens={tokens_revoked}, webdav_removed={webdav_removed})"
        ),
    )
    messages.success(
        request,
        f"Dispositivo '{name}' removido (todos os saves associados foram preservados).",
    )
    return redirect("saves:device_list")


@login_required
@require_GET
def storage_dashboard(request):
    summary = compute_storage_summary()
    return render(
        request,
        "saves/storage.html",
        {
            **summary,
            "keep_saves": get_setting("RETENTION_KEEP_SAVES", 20),
            "keep_states": get_setting("RETENTION_KEEP_STATES", 5),
            "keep_other": get_setting("RETENTION_KEEP_OTHER", 15),
            "retention_policy": get_setting("RETENTION_POLICY", "gfs"),
            "gfs_daily_days": get_setting("RETENTION_GFS_DAILY_DAYS", 14),
            "gfs_weekly_weeks": get_setting("RETENTION_GFS_WEEKLY_WEEKS", 12),
            "snapshot_compression": getattr(settings, "SNAPSHOT_COMPRESSION", "gzip"),
            "backup_dest": str(get_setting("BACKUP_DEST", "") or "").strip(),
            "backup_status": read_backup_status(),
            "backup_age_hours": backup_age_hours(),
            "backup_required": get_setting("BACKUP_REQUIRED", settings.BACKUP_REQUIRED),
            "snapshot_verify_status": read_snapshot_verify_status(),
            "snapshot_verify_interval_days": get_setting(
                "SNAPSHOT_VERIFY_INTERVAL_DAYS",
                settings.SNAPSHOT_VERIFY_INTERVAL_DAYS,
            ),
            "prune_preview": None,
        },
    )


@login_required
@write_access_required
@require_POST
def storage_prune(request):
    def _parse_int(key: str, default: int) -> int:
        raw = request.POST.get(key, "").strip()
        try:
            val = int(raw)
            return max(1, val)
        except (TypeError, ValueError):
            return default

    keep_saves = _parse_int("keep_saves", int(get_setting("RETENTION_KEEP_SAVES", 20)))
    keep_states = _parse_int("keep_states", int(get_setting("RETENTION_KEEP_STATES", 5)))
    gc_orphans = request.POST.get("gc_orphans") == "1"
    dry_run = request.POST.get("mode", "dry_run") != "apply"
    if not dry_run and request.POST.get("confirm_destructive") != "1":
        messages.error(request, "Confirme explicitamente a exclusão antes de aplicar a retenção/GC.")
        return redirect("saves:storage_dashboard")

    report = prune_old_versions(
        keep_saves=keep_saves,
        keep_states=keep_states,
        dry_run=dry_run,
        gc_orphans=gc_orphans,
    )
    if dry_run:
        summary = compute_storage_summary()
        return render(
            request,
            "saves/storage.html",
            {
                **summary,
                "keep_saves": keep_saves,
                "keep_states": keep_states,
                "keep_other": get_setting("RETENTION_KEEP_OTHER", 15),
                "retention_policy": get_setting("RETENTION_POLICY", "gfs"),
                "gfs_daily_days": get_setting("RETENTION_GFS_DAILY_DAYS", 14),
                "gfs_weekly_weeks": get_setting("RETENTION_GFS_WEEKLY_WEEKS", 12),
                "snapshot_compression": getattr(settings, "SNAPSHOT_COMPRESSION", "gzip"),
                "backup_dest": str(get_setting("BACKUP_DEST", "") or "").strip(),
                "backup_status": read_backup_status(),
                "backup_age_hours": backup_age_hours(),
                "backup_required": get_setting("BACKUP_REQUIRED", settings.BACKUP_REQUIRED),
                "snapshot_verify_status": read_snapshot_verify_status(),
                "snapshot_verify_interval_days": get_setting(
                    "SNAPSHOT_VERIFY_INTERVAL_DAYS",
                    settings.SNAPSHOT_VERIFY_INTERVAL_DAYS,
                ),
                "gc_orphans": gc_orphans,
                "prune_preview": report,
            },
        )

    total_freed = report.bytes_freed + report.orphan_bytes_freed
    record_audit(
        request,
        AuditEvent.Action.STORAGE_MAINTENANCE,
        target="retention_gc" if gc_orphans else "retention",
        detail=(
            f"{report.versions_pruned} versão(ões), {report.blobs_deleted} blob(s) "
            f"e {report.orphan_blobs_deleted} órfão(s) removidos; {total_freed} bytes."
        ),
    )
    messages.success(
        request,
        f"Limpeza concluída: {report.versions_pruned} versão(ões) podada(s), "
        f"{report.blobs_deleted} snapshot(s) + {report.orphan_blobs_deleted} órfão(s) removidos "
        f"({total_freed} bytes liberados).",
    )
    return redirect("saves:storage_dashboard")


@login_required
@write_access_required
def settings_hub(request):
    if request.method == "POST":
        if request.POST.get("action") == "reset_all":
            removed = reset_all_runtime_settings()
            record_audit(
                request,
                AuditEvent.Action.SETTINGS_CHANGE,
                target="reset_all",
                detail=f"{removed} sobrescrita(s) removida(s).",
            )
            messages.success(
                request,
                f"{removed} sobrescrita(s) removida(s). Todas as configurações voltaram para os valores do .env.",
            )
            return redirect("saves:settings_hub")

        changed, errors = save_runtime_settings(request.POST)
        if errors:
            for err in errors:
                messages.error(request, err)
        elif changed:
            record_audit(
                request,
                AuditEvent.Action.SETTINGS_CHANGE,
                target="runtime_settings",
                detail=f"{changed} alteração(ões) salva(s) no painel.",
            )
            messages.success(
                request,
                f"Configurações salvas ({changed} alteração(ões) aplicada(s) imediatamente).",
            )
        else:
            messages.info(request, "Nenhuma alteração detectada.")
        return redirect("saves:settings_hub")

    ctx = build_settings_context()
    ctx["notification_channels"] = get_configured_notification_channels()
    ctx["conversion_specs"] = CONVERSION_SPECS
    ctx["title_serial_count"] = TitleSerial.objects.count()
    ctx["plaintext_secrets_count"] = count_plaintext_secrets()
    saves_path = Path(settings.SAVES_ROOT)
    disk_target = saves_path if saves_path.exists() else Path(settings.BASE_DIR)
    try:
        disk_free_bytes = shutil.disk_usage(disk_target).free
    except OSError:
        disk_free_bytes = None
    ctx["settings_kpis"] = {
        "server_status": "Online",
        "last_scan": ScanRun.objects.order_by("-started_at").first(),
        "disk_free_bytes": disk_free_bytes,
        "open_conflicts": Conflict.objects.filter(resolved_at__isnull=True).count(),
    }
    return render(request, "saves/settings.html", ctx)


# ---------------------------------------------------------------------------
# Seção 2 — Favoritos, Pinning/Notas, Inspetor ZIP, Bulk Actions, Atividade, Busca
# ---------------------------------------------------------------------------


@login_required
@write_access_required
@require_POST
def game_toggle_favorite(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    game.is_favorite = not game.is_favorite
    game.save(update_fields=["is_favorite", "updated_at"])

    wants_json = (
        "application/json" in (request.META.get("HTTP_ACCEPT") or "")
        or request.META.get("HTTP_X_REQUESTED_WITH") == "XMLHttpRequest"
    )
    if wants_json:
        return JsonResponse(
            {"ok": True, "game_id": game.pk, "is_favorite": game.is_favorite}
        )
    label = "adicionado aos favoritos" if game.is_favorite else "removido dos favoritos"
    messages.success(request, f"{game.name} {label}.")
    next_url = request.POST.get("next", "")
    if next_url.startswith("/"):
        return redirect(next_url)
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@write_access_required
@require_POST
def version_update_pin(request, version_id: int):
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    action = request.POST.get("action", "toggle").strip().lower()
    if action == "pin":
        version.pinned = True
    elif action == "unpin":
        version.pinned = False
    elif action == "note":
        pass
    else:
        version.pinned = not version.pinned

    if "note" in request.POST:
        version.note = request.POST.get("note", "").strip()[:240]
        if version.note and action == "note":
            version.pinned = True

    version.save(update_fields=["pinned", "note"])
    wants_json = (
        "application/json" in (request.META.get("HTTP_ACCEPT") or "")
        or request.META.get("HTTP_X_REQUESTED_WITH") == "XMLHttpRequest"
    )
    if wants_json:
        return JsonResponse(
            {
                "ok": True,
                "version_id": version.pk,
                "pinned": version.pinned,
                "note": version.note,
            }
        )
    if version.pinned:
        messages.success(
            request,
            f"Versão {version.short_hash} fixada e protegida contra retenção automática.",
        )
    else:
        messages.info(request, f"Versão {version.short_hash} desfixada.")
    return redirect("saves:game_detail", game_id=version.game_id)


@login_required
@require_GET
def version_inspect_zip(request, version_id: int):
    version = get_object_or_404(SaveVersion, pk=version_id)
    entries = inspect_zip_entries(version)
    if entries is None:
        return JsonResponse(
            {"ok": False, "detail": "Arquivo não é um .zip válido ou não está disponível."},
            status=400,
        )
    resp = JsonResponse(
        {
            "ok": True,
            "version_id": version.pk,
            "filename": version.filename,
            "short_hash": version.short_hash,
            "total_files": len(entries),
            "entries": entries,
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@require_GET
def version_diff_zip(request):
    a_id = request.GET.get("a", "").strip()
    b_id = request.GET.get("b", "").strip()
    if not (a_id.isdigit() and b_id.isdigit()):
        return JsonResponse(
            {"ok": False, "detail": "Informe os IDs numéricos 'a' e 'b'."},
            status=400,
        )
    ver_a = get_object_or_404(SaveVersion, pk=int(a_id))
    ver_b = get_object_or_404(SaveVersion, pk=int(b_id))
    diff = diff_zip_versions(ver_a, ver_b)
    if diff is None:
        return JsonResponse(
            {"ok": False, "detail": "Ambas as versões precisam ser arquivos .zip válidos."},
            status=400,
        )
    resp = JsonResponse({"ok": True, **diff})
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@write_access_required
@require_POST
def games_bulk_action(request):
    action = request.POST.get("bulk_action", "").strip().lower()
    raw_ids = request.POST.getlist("game_ids")
    game_ids = [int(i) for i in raw_ids if str(i).isdigit()]
    if not game_ids:
        messages.warning(request, "Selecione pelo menos um jogo para executar uma ação em lote.")
        return redirect("saves:dashboard")

    selected_games = list(Game.objects.filter(pk__in=game_ids).order_by("name"))
    if not selected_games:
        messages.warning(request, "Nenhum jogo válido selecionado.")
        return redirect("saves:dashboard")

    if action == "export_zip":
        versions_qs = (
            SaveVersion.objects.filter(
                game_id__in=[g.pk for g in selected_games],
                pruned_at__isnull=True,
                is_deleted_copy=False,
            )
            .select_related("game", "device")
            .order_by("relative_path", "-modified_at", "-detected_at")
        )
        seen_paths: set[str] = set()
        latest_versions: list[SaveVersion] = []
        for v in versions_qs:
            if v.relative_path in seen_paths:
                continue
            seen_paths.add(v.relative_path)
            latest_versions.append(v)
        spooled, written = build_saves_zip_bundle(
            latest_versions, bundle_title="memcard-selecionados"
        )
        if written == 0:
            spooled.close()
            messages.warning(request, "Nenhum save disponível para exportar nos jogos selecionados.")
            return redirect("saves:dashboard")
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
        return FileResponse(
            spooled,
            as_attachment=True,
            filename=f"memcard-selecionados-{stamp}.zip",
            content_type="application/zip",
        )

    if action == "fetch_covers":
        fetched = 0
        for g in selected_games:
            try:
                if fetch_cover_for_game(g, force=True):
                    fetched += 1
            except Exception:
                continue
        messages.success(
            request,
            f"Busca de capas concluída para {len(selected_games)} jogo(s): {fetched} capa(s) atualizada(s).",
        )
        return redirect("saves:dashboard")

    if action == "merge":
        if len(selected_games) < 2:
            messages.warning(request, "Selecione pelo menos 2 jogos para mesclar duplicados.")
            return redirect("saves:dashboard")
        target_id = request.POST.get("merge_target_id", "").strip()
        target = next(
            (g for g in selected_games if target_id.isdigit() and g.pk == int(target_id)),
            selected_games[0],
        )
        merged_count = 0
        for g in selected_games:
            if g.pk == target.pk:
                continue
            merge_games(g, target)
            merged_count += 1
        messages.success(
            request,
            f"{merged_count} jogo(s) mesclado(s) dentro de '{target.name}'.",
        )
        return redirect("saves:game_detail", game_id=target.pk)

    if action in {"favorite", "unfavorite"}:
        flag = action == "favorite"
        updated = Game.objects.filter(pk__in=[g.pk for g in selected_games]).update(
            is_favorite=flag
        )
        messages.success(
            request,
            f"{updated} jogo(s) {'favoritado(s)' if flag else 'desfavoritado(s)'}.",
        )
        return redirect("saves:dashboard")

    messages.error(request, "Ação em lote desconhecida.")
    return redirect("saves:dashboard")


@login_required
@write_access_required
@require_POST
def conflicts_bulk_resolve(request):
    strategy = request.POST.get("strategy", "keep_newest").strip().lower()
    if strategy == "keep_newest_restore" and request.POST.get("confirm_text", "").strip().upper() != "CONFIRMAR":
        messages.warning(
            request,
            "Confirmação reforçada necessária: digite CONFIRMAR para restaurar vários conflitos.",
        )
        return redirect("saves:conflict_list")
    raw_ids = request.POST.getlist("conflict_ids")
    conflict_ids = [int(i) for i in raw_ids if str(i).isdigit()]
    if not conflict_ids:
        messages.warning(request, "Selecione pelo menos um conflito aberto.")
        return redirect("saves:conflict_list")

    open_conflicts = list(
        Conflict.objects.filter(pk__in=conflict_ids, resolved_at__isnull=True)
        .select_related("game")
        .prefetch_related("versions")
    )
    resolved_count = 0
    now = timezone.now()
    for conflict in open_conflicts:
        candidates = list(conflict.versions.all())
        if not candidates:
            continue
        if strategy == "keep_largest":
            chosen = max(candidates, key=lambda v: (v.size, v.modified_at))
            note = "Resolvido em lote: mantida versão maior."
        else:
            chosen = max(candidates, key=lambda v: (v.modified_at, v.detected_at))
            note = "Resolvido em lote: mantida versão mais recente."

        if strategy == "keep_newest_restore" and settings.ALLOW_RESTORE:
            try:
                restore_version_to_active(chosen)
                note = "Resolvido em lote: versão mais recente restaurada."
            except Exception:
                continue

        conflict.chosen = chosen
        conflict.resolved_at = now
        conflict.resolution_note = note
        conflict.resolution_reason = "bulk"
        conflict.convergence_status = "pending"
        conflict.save(
            update_fields=[
                "chosen",
                "resolved_at",
                "resolution_note",
                "resolution_reason",
                "convergence_status",
            ]
        )
        from saves.api_v1_writes import _publish_conflict_directive

        _publish_conflict_directive(request, conflict, chosen)
        resolved_count += 1

    if strategy == "keep_newest_restore" and settings.ALLOW_RESTORE and resolved_count:
        scan_saves()

    if resolved_count:
        record_audit(
            request,
            AuditEvent.Action.CONFLICT_RESOLVE,
            target=f"bulk:{resolved_count}",
            detail=f"Resolução em lote ({strategy}): {resolved_count} conflito(s).",
        )
    messages.success(request, f"{resolved_count} conflito(s) resolvido(s) em lote.")
    return redirect("saves:conflict_list")


@login_required
@require_GET
def activity_feed(request):
    platform_filter = request.GET.get("platform", "").strip()
    device_filter = request.GET.get("device", "").strip()

    qs = SaveVersion.objects.select_related("game", "device").order_by(
        "-detected_at", "-modified_at"
    )
    if platform_filter:
        qs = qs.filter(game__platform=platform_filter)
    if device_filter.isdigit():
        qs = qs.filter(device_id=int(device_filter))

    paginator = Paginator(qs, 40)
    page_obj = paginator.get_page(request.GET.get("page"))
    # Calcula variação de tamanho em 1 única query (sem N+1 por versão)
    items = list(page_obj.object_list)
    if items:
        from django.db.models import OuterRef, Subquery

        item_ids = [ver.pk for ver in items]
        prev_size_subq = (
            SaveVersion.objects.filter(
                relative_path=OuterRef("relative_path"),
                modified_at__lt=OuterRef("modified_at"),
            )
            .order_by("-modified_at", "-id")
            .values("size")[:1]
        )
        prev_sizes = dict(
            SaveVersion.objects.filter(pk__in=item_ids)
            .annotate(prev_size=Subquery(prev_size_subq))
            .values_list("pk", "prev_size")
        )
        for ver in items:
            prev_sz = prev_sizes.get(ver.pk)
            ver.size_delta_label = (
                _format_size_delta(ver.size - prev_sz) if prev_sz is not None else "1ª versão"
            )

    # Estatísticas por plataforma
    plat_rows = list(
        SaveVersion.objects.values("game__platform")
        .annotate(total=Count("id"), total_bytes=Sum("size"))
        .order_by("-total")[:12]
    )
    max_plat = max((r["total"] for r in plat_rows), default=1)
    platform_stats = [
        {
            "label": r["game__platform"],
            "total": r["total"],
            "total_bytes": r["total_bytes"] or 0,
            "pct": int(round((r["total"] / max_plat) * 100)) if max_plat else 0,
        }
        for r in plat_rows
    ]

    # Estatísticas por dispositivo
    dev_rows = list(
        SaveVersion.objects.values("device__name")
        .annotate(total=Count("id"), total_bytes=Sum("size"))
        .order_by("-total")[:10]
    )
    max_dev = max((r["total"] for r in dev_rows), default=1)
    device_stats = [
        {
            "label": r["device__name"] or "WebDAV (não identificado)",
            "total": r["total"],
            "total_bytes": r["total_bytes"] or 0,
            "pct": int(round((r["total"] / max_dev) * 100)) if max_dev else 0,
        }
        for r in dev_rows
    ]

    # Atividade diária nos últimos 14 dias
    today = timezone.localdate()
    start_day = today - timedelta(days=13)
    daily_raw = (
        SaveVersion.objects.filter(detected_at__date__gte=start_day)
        .annotate(day=TruncDate("detected_at"))
        .values("day")
        .annotate(total=Count("id"))
    )
    daily_map = {row["day"]: row["total"] for row in daily_raw}
    daily_counts = [
        {"day": start_day + timedelta(days=i), "total": daily_map.get(start_day + timedelta(days=i), 0)}
        for i in range(14)
    ]
    max_daily = max((d["total"] for d in daily_counts), default=1) or 1
    for d in daily_counts:
        d["pct"] = max(4, int(round((d["total"] / max_daily) * 100))) if d["total"] else 0

    platforms = (
        Game.objects.values_list("platform", flat=True).distinct().order_by("platform")
    )
    devices = Device.objects.all()

    return render(
        request,
        "saves/activity.html",
        {
            "items": items,
            "page_obj": page_obj,
            "platform_stats": platform_stats,
            "device_stats": device_stats,
            "daily_counts": daily_counts,
            "platforms": platforms,
            "devices": devices,
            "platform_filter": platform_filter,
            "device_filter": device_filter,
            "total_versions": SaveVersion.objects.count(),
            "pinned_versions": SaveVersion.objects.filter(pinned=True).count(),
        },
    )


@login_required
@require_GET
def api_quick_search(request):
    q = request.GET.get("q", "").strip()
    q_low = q.lower()

    games_qs = Game.objects.all().order_by("-is_favorite", "name")
    if q:
        games_qs = games_qs.filter(
            Q(name__icontains=q) | Q(platform__icontains=q) | Q(core__icontains=q)
        )
    games_results = [
        {
            "title": g.name,
            "subtitle": f"{g.platform}" + (f" · {g.core}" if g.core else ""),
            "url": reverse("saves:game_detail", args=[g.pk]),
            "favorite": g.is_favorite,
        }
        for g in games_qs[:8]
    ]

    conflicts_qs = Conflict.objects.filter(resolved_at__isnull=True).select_related("game")
    if q:
        conflicts_qs = conflicts_qs.filter(
            Q(game__name__icontains=q) | Q(relative_path__icontains=q)
        )
    conflicts_results = [
        {
            "title": f"Conflito: {c.game.name}",
            "subtitle": c.relative_path,
            "url": reverse("saves:conflict_detail", args=[c.pk]),
        }
        for c in conflicts_qs[:5]
    ]

    devices_qs = Device.objects.all()
    if q:
        devices_qs = devices_qs.filter(Q(name__icontains=q) | Q(notes__icontains=q))
    devices_results = [
        {
            "title": d.name,
            "subtitle": d.notes or "Dispositivo",
            "url": f"{reverse('saves:dashboard')}?device={d.pk}",
        }
        for d in devices_qs[:5]
    ]

    quick_pages = [
        {"title": "Jogos (Dashboard)", "subtitle": "Catálogo principal", "url": reverse("saves:dashboard")},
        {"title": "Atividade Recente", "subtitle": "Feed global e estatísticas", "url": reverse("saves:activity_feed")},
        {"title": "Conflitos de Save", "subtitle": "Revisar divergências", "url": reverse("saves:conflict_list")},
        {"title": "Conectar Dispositivos", "subtitle": "WebDAV, Switch Sync, RetroArch", "url": reverse("saves:connect_hub")},
        {"title": "Armazenamento e Retenção", "subtitle": "Snapshots, limpeza e GC", "url": reverse("saves:storage_dashboard")},
        {"title": "Dispositivos", "subtitle": "Gerenciar aparelhos", "url": reverse("saves:device_list")},
        {"title": "Varreduras", "subtitle": "Histórico do scanner", "url": reverse("saves:scan_history")},
        {"title": "Configurações", "subtitle": "Alertas, retenção, exclusões e seriais", "url": reverse("saves:settings_hub")},
        {"title": "Segurança & Auditoria", "subtitle": "2FA, Tokens de API, Usuários e Auditoria", "url": reverse("saves:security_hub")},
    ]
    if q:
        quick_pages = [
            p
            for p in quick_pages
            if q_low in p["title"].lower() or q_low in p["subtitle"].lower()
        ]

    resp = JsonResponse(
        {
            "q": q,
            "games": games_results,
            "conflicts": conflicts_results,
            "devices": devices_results,
            "pages": quick_pages[:6],
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@write_access_required
@require_POST
def connect_trigger_remote_scan(request):
    presets = build_webdav_presets(request_host=request.get_host())
    origin = normalize_origin(
        request.POST.get("origin", ""), fallback=presets[0]["url"]
    )
    username = (
        request.POST.get("username", "").strip()
        or settings.WEBDAV_USER
        or DEFAULT_WEBDAV_USER
    )
    password = request.POST.get("password", "") or settings.WEBDAV_PASS or ""
    published, method, requested_at = trigger_remote_switch_scan(
        origin=origin, username=username, password=password or None
    )
    detail = (
        "Sinal de --scan remoto publicado em /jksv/.memcard-switch-sync.json — "
        "o agente no PC executará nova descoberta no próximo ciclo!"
        if published
        else "Sinal de --scan registrado no painel (WebDAV indisponível para publicação imediata)."
    )
    return JsonResponse(
        {
            "ok": True,
            "published": published,
            "method": method,
            "requested_at": requested_at,
            "detail": detail,
        }
    )


# ---------------------------------------------------------------------------
# Seção 3 — Retenção por jogo, Conversor de formatos, Importação de seriais, Compressão
# ---------------------------------------------------------------------------


@login_required
@write_access_required
@require_POST
def game_set_retention(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    raw_val = request.POST.get("retention_keep_override", "").strip()
    if not raw_val:
        game.retention_keep_override = None
        game.save(update_fields=["retention_keep_override", "updated_at"])
        messages.success(
            request,
            f"Retenção de '{game.name}' voltou ao padrão global.",
        )
        return redirect("saves:game_detail", game_id=game.pk)

    try:
        parsed = int(raw_val)
    except ValueError:
        messages.error(request, "Informe um número inteiro positivo (1 a 500) ou deixe em branco.")
        return redirect("saves:game_detail", game_id=game.pk)

    if parsed < 1 or parsed > 500:
        messages.error(request, "A retenção por jogo deve ficar entre 1 e 500 versões.")
        return redirect("saves:game_detail", game_id=game.pk)

    game.retention_keep_override = parsed
    game.save(update_fields=["retention_keep_override", "updated_at"])
    messages.success(
        request,
        f"Retenção personalizada de '{game.name}' definida para {parsed} versão(ões) recentes.",
    )
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_GET
def version_convert_download(request, version_id: int):
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    target = request.GET.get("target", "").strip()
    n64_type = request.GET.get("n64_type", "auto").strip() or "auto"
    swap32 = request.GET.get("swap32") == "1"
    strip_rtc = request.GET.get("strip_rtc", "1") != "0"

    raw_bytes = read_version_bytes(version)
    if raw_bytes is None:
        raise Http404("Arquivo desta versão não está mais disponível.")

    try:
        out_bytes, out_name, _desc = convert_save_bytes(
            raw_bytes,
            source_name=version.filename,
            conversion=target,
            n64_type=n64_type,
            swap32=swap32,
            strip_rtc=strip_rtc,
        )
    except ValueError as exc:
        messages.error(request, f"Erro ao converter save: {redact_sensitive_text(exc)}")
        return redirect("saves:game_detail", game_id=version.game_id)

    return FileResponse(
        io.BytesIO(out_bytes),
        as_attachment=True,
        filename=out_name,
        content_type="application/octet-stream",
    )


@login_required
@require_POST
def tools_convert_upload(request):
    uploaded = request.FILES.get("save_file")
    conversion = request.POST.get("conversion", "").strip()
    n64_type = request.POST.get("n64_type", "auto").strip() or "auto"
    swap32 = request.POST.get("swap32") == "1"
    strip_rtc = request.POST.get("strip_rtc", "1") != "0"

    if uploaded is None:
        messages.error(request, "Selecione um arquivo de save para converter.")
        return redirect("saves:settings_hub")

    max_bytes = 16 * 1024 * 1024
    raw_bytes = uploaded.read(max_bytes + 1)
    if not raw_bytes or len(raw_bytes) > max_bytes:
        messages.error(request, "Arquivo vazio ou maior que o limite de 16 MB.")
        return redirect("saves:settings_hub")

    try:
        out_bytes, out_name, _desc = convert_save_bytes(
            raw_bytes,
            source_name=uploaded.name,
            conversion=conversion,
            n64_type=n64_type,
            swap32=swap32,
            strip_rtc=strip_rtc,
        )
    except ValueError as exc:
        messages.error(
            request, f"Não foi possível converter o arquivo: {redact_sensitive_text(exc)}"
        )
        return redirect("saves:settings_hub")

    return FileResponse(
        io.BytesIO(out_bytes),
        as_attachment=True,
        filename=out_name,
        content_type="application/octet-stream",
    )


@login_required
@write_access_required
@require_POST
def title_serial_import(request):
    platform_hint = request.POST.get("platform_hint", "").strip()[:50]
    next_target = request.POST.get("next", "").strip()
    redirect_to = "saves:scan_history" if next_target == "scan_history" else "saves:settings_hub"

    raw_text = ""
    uploaded = request.FILES.get("catalog_file")
    if uploaded is not None:
        max_bytes = 16 * 1024 * 1024
        blob = uploaded.read(max_bytes + 1)
        if len(blob) > max_bytes:
            messages.error(request, "Arquivo de catálogo excede o limite de 16 MB.")
            return redirect(redirect_to)
        raw_text = blob.decode("utf-8", errors="replace")
    else:
        raw_text = request.POST.get("catalog_text", "")

    if not raw_text.strip():
        messages.error(
            request,
            "Envie um arquivo (GameTDB .txt, Switch TitleDB .json ou .csv) ou cole o texto do catálogo.",
        )
        return redirect(redirect_to)

    try:
        res = import_serial_catalog(raw_text, platform_hint=platform_hint)
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect(redirect_to)

    messages.success(
        request,
        f"Catálogo importado: {res['parsed']} entrada(s) lida(s), "
        f"{res['created']} novo(s) serial(is) e {res['updated']} atualizado(s).",
    )
    return redirect(redirect_to)


@login_required
@write_access_required
@require_POST
def storage_compress_snapshots(request):
    dry_run = request.POST.get("dry_run") == "1"
    if not dry_run and request.POST.get("confirm_destructive") != "1":
        messages.error(request, "Confirme explicitamente a compressão retroativa de snapshots.")
        return redirect("saves:storage_dashboard")
    stats = compress_existing_snapshots(dry_run=dry_run)
    saved_kb = stats["bytes_saved"] / 1024.0
    if dry_run:
        messages.info(
            request,
            f"Simulação: {stats['compressed']} de {stats['scanned']} snapshot(s) seriam comprimidos "
            f"(economia estimada de {saved_kb:.1f} KB).",
        )
    else:
        record_audit(
            request,
            AuditEvent.Action.STORAGE_MAINTENANCE,
            target="snapshot_compression",
            detail=(
                f"{stats['compressed']} snapshot(s) comprimido(s); "
                f"{stats['bytes_saved']} bytes economizados."
            ),
        )
        messages.success(
            request,
            f"Compressão concluída: {stats['compressed']} snapshot(s) comprimido(s), "
            f"economizando {saved_kb:.1f} KB.",
        )
    return redirect("saves:storage_dashboard")


# ---------------------------------------------------------------------------
# Seção 4 — WebDAV htpasswd, Tokens de API, 2FA (TOTP), Multi-usuário e Auditoria
# ---------------------------------------------------------------------------


@login_required
@write_access_required
@require_POST
def device_webdav_upsert(request, device_id: int):
    device = get_object_or_404(Device, pk=device_id)
    username = (
        request.POST.get("webdav_username", "").strip()
        or device.webdav_username
        or device.slug
        or slugify(device.name)
    )
    password = request.POST.get("webdav_password", "")
    try:
        res = upsert_htpasswd_user(username, password, seed_default=True)
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect("saves:device_list")

    if device.webdav_username != res["username"]:
        device.webdav_username = str(res["username"])
        device.save(update_fields=["webdav_username"])

    record_audit(
        request,
        AuditEvent.Action.WEBDAV_USER,
        target=str(res["username"]),
        detail=f"Dispositivo: {device.name} · esquema={res['scheme']} · criado={res['created']}",
    )
    extra = (
        " O usuário padrão do .env também foi preservado no webdav.htpasswd."
        if res.get("seeded_default")
        else ""
    )
    messages.success(
        request,
        f"Credencial WebDAV '{res['username']}' salva para '{device.name}' ({res['scheme']}).{extra}",
    )
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def device_webdav_revoke(request, device_id: int):
    device = get_object_or_404(Device, pk=device_id)
    username = (device.webdav_username or "").strip()
    if not username:
        messages.info(request, f"O dispositivo '{device.name}' não possui credencial WebDAV vinculada.")
        return redirect("saves:device_list")
    removed = delete_htpasswd_user(username)
    device.webdav_username = ""
    device.save(update_fields=["webdav_username"])
    record_audit(
        request,
        AuditEvent.Action.WEBDAV_USER,
        target=username,
        detail=f"Credencial revogada do dispositivo {device.name} (removida_do_arquivo={removed})",
    )
    messages.success(request, f"Credencial WebDAV '{username}' revogada de '{device.name}'.")
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def webdav_user_upsert(request):
    username = request.POST.get("username", "").strip()
    password = request.POST.get("password", "")
    try:
        res = upsert_htpasswd_user(username, password, seed_default=True)
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect("saves:device_list")
    record_audit(
        request,
        AuditEvent.Action.WEBDAV_USER,
        target=str(res["username"]),
        detail=f"Usuário avulso em webdav.htpasswd ({res['scheme']})",
    )
    messages.success(request, f"Usuário WebDAV '{res['username']}' salvo em webdav.htpasswd.")
    return redirect("saves:device_list")


@login_required
@write_access_required
@require_POST
def webdav_user_delete(request):
    username = request.POST.get("username", "").strip()
    if delete_htpasswd_user(username):
        Device.objects.filter(webdav_username__iexact=username).update(webdav_username="")
        record_audit(
            request,
            AuditEvent.Action.WEBDAV_USER,
            target=username,
            detail="Usuário removido de webdav.htpasswd",
        )
        messages.success(request, f"Usuário WebDAV '{username}' removido.")
    else:
        messages.warning(request, f"Usuário WebDAV '{username}' não encontrado.")
    return redirect("saves:device_list")


@login_required
@require_GET
def security_hub(request):
    profile = get_or_create_access_profile(request.user)
    readonly_me = is_user_readonly(request.user)

    pending_secret = request.session.get("pending_totp_secret", "")
    pending_uri = (
        build_otpauth_uri(pending_secret, request.user.username)
        if pending_secret
        else ""
    )
    fresh_recovery_codes = request.session.pop("fresh_recovery_codes", None)
    fresh_api_token = request.session.pop("fresh_api_token", None)

    action_filter = request.GET.get("action", "").strip()
    actor_filter = request.GET.get("actor", "").strip()

    tokens = []
    panel_users = []
    audit_page = None
    if not readonly_me:
        tokens = list(ApiToken.objects.select_related("created_by").all()[:50])
        User = get_user_model()
        users_qs = User.objects.all().order_by("username")
        profiles_map = {
            p.user_id: p for p in UserAccessProfile.objects.all()
        }
        for u in users_qs:
            prof = profiles_map.get(u.pk)
            panel_users.append(
                {
                    "user": u,
                    "role": (
                        UserAccessProfile.Role.ADMIN
                        if u.is_superuser
                        else (prof.role if prof else UserAccessProfile.Role.ADMIN)
                    ),
                    "totp_enabled": bool(prof and prof.totp_enabled),
                }
            )

        audit_qs = AuditEvent.objects.all()
        if action_filter:
            audit_qs = audit_qs.filter(action=action_filter)
        if actor_filter:
            audit_qs = audit_qs.filter(actor_username__icontains=actor_filter)
        audit_page = Paginator(audit_qs, 30).get_page(request.GET.get("page"))

    return render(
        request,
        "saves/security.html",
        {
            "profile": profile,
            "pending_totp_secret": pending_secret,
            "pending_totp_uri": pending_uri,
            "fresh_recovery_codes": fresh_recovery_codes,
            "fresh_api_token": fresh_api_token,
            "tokens": tokens,
            "valid_scopes": ApiToken.VALID_SCOPES,
            "require_agent_token": bool(get_setting("REQUIRE_AGENT_TOKEN", False)),
            "panel_users": panel_users,
            "audit_page": audit_page,
            "audit_action_choices": AuditEvent.Action.choices,
            "action_filter": action_filter,
            "actor_filter": actor_filter,
            "plaintext_secrets_count": count_plaintext_secrets(),
            "trusted_proxies": get_setting("TRUSTED_PROXIES", []),
            "deployment_diagnostics": (
                get_deployment_diagnostics() if not readonly_me else []
            ),
        },
    )


@login_required
@require_POST
def totp_setup(request):
    secret = generate_totp_secret()
    request.session["pending_totp_secret"] = secret
    messages.info(
        request,
        "Segredo 2FA gerado! Cadastre-o no seu aplicativo autenticador e confirme com o código de 6 dígitos.",
    )
    return redirect("saves:security_hub")


@login_required
@require_POST
def totp_enable(request):
    secret = request.session.get("pending_totp_secret", "").strip()
    code = request.POST.get("code", "").strip()
    if not secret:
        messages.error(request, "Inicie a configuração do 2FA antes de confirmar o código.")
        return redirect("saves:security_hub")
    step = verify_totp_code(secret, code)
    if step is None:
        messages.error(request, "Código TOTP inválido. Confira o relógio do aparelho e tente novamente.")
        return redirect("saves:security_hub")

    recovery_plain = generate_recovery_codes(8)
    recovery_hashed = [make_password(c) for c in recovery_plain]

    profile = get_or_create_access_profile(request.user)
    profile.totp_secret_encrypted = encrypt_secret(secret)
    profile.totp_enabled = True
    profile.totp_confirmed_at = timezone.now()
    profile.totp_last_used_step = step
    profile.recovery_codes_json = json.dumps(recovery_hashed)
    profile.save()

    request.session.pop("pending_totp_secret", None)
    request.session[TOTP_SESSION_KEY] = request.user.pk
    request.session["fresh_recovery_codes"] = recovery_plain
    record_audit(
        request,
        AuditEvent.Action.TOTP_CHANGE,
        target=request.user.username,
        detail="2FA (TOTP) ativado.",
    )
    messages.success(
        request,
        "2FA (TOTP) ativado! Guarde os códigos de recuperação exibidos abaixo em local seguro.",
    )
    return redirect("saves:security_hub")


@login_required
@require_POST
def totp_disable(request):
    profile = get_or_create_access_profile(request.user)
    profile.totp_enabled = False
    profile.totp_secret_encrypted = ""
    profile.totp_confirmed_at = None
    profile.totp_last_used_step = None
    profile.recovery_codes_json = ""
    profile.save()
    request.session.pop("pending_totp_secret", None)
    request.session.pop(TOTP_SESSION_KEY, None)
    record_audit(
        request,
        AuditEvent.Action.TOTP_CHANGE,
        target=request.user.username,
        detail="2FA (TOTP) desativado.",
    )
    messages.success(request, "2FA (TOTP) desativado para sua conta.")
    return redirect("saves:security_hub")


@login_required
def totp_verify(request):
    profile = get_or_create_access_profile(request.user)
    next_url = request.GET.get("next") or request.POST.get("next") or ""
    if not next_url.startswith("/"):
        next_url = reverse("saves:dashboard")

    if not profile.totp_enabled:
        request.session[TOTP_SESSION_KEY] = request.user.pk
        return redirect(next_url)

    if request.method == "POST":
        raw_code = request.POST.get("code", "").strip()
        secret = decrypt_secret(profile.totp_secret_encrypted)
        matched_step = verify_totp_code(
            secret,
            raw_code,
            last_used_step=profile.totp_last_used_step,
        )
        if matched_step is not None:
            profile.totp_last_used_step = matched_step
            profile.save(update_fields=["totp_last_used_step", "updated_at"])
            request.session[TOTP_SESSION_KEY] = request.user.pk
            record_audit(
                request,
                AuditEvent.Action.LOGIN_2FA,
                target=request.user.username,
                detail="Código TOTP validado.",
            )
            return redirect(next_url)

        # Tenta código de recuperação de uso único
        normalized_rec = raw_code.upper().strip()
        try:
            hashed_list = json.loads(profile.recovery_codes_json or "[]")
        except ValueError:
            hashed_list = []
        matched_idx = None
        for idx, h in enumerate(hashed_list):
            if check_password(normalized_rec, h):
                matched_idx = idx
                break
        if matched_idx is not None:
            hashed_list.pop(matched_idx)
            profile.recovery_codes_json = json.dumps(hashed_list)
            profile.save(update_fields=["recovery_codes_json", "updated_at"])
            request.session[TOTP_SESSION_KEY] = request.user.pk
            record_audit(
                request,
                AuditEvent.Action.LOGIN_2FA,
                target=request.user.username,
                detail=f"Código de recuperação usado (restam {len(hashed_list)}).",
            )
            messages.warning(
                request,
                f"Login confirmado via código de recuperação (restam {len(hashed_list)}).",
            )
            return redirect(next_url)

        messages.error(request, "Código TOTP ou de recuperação inválido.")

    return render(request, "registration/totp_verify.html", {"next": next_url})


@login_required
@write_access_required
@require_POST
def api_token_create(request):
    name = request.POST.get("name", "").strip()
    scopes = request.POST.getlist("scopes")
    try:
        token_obj, raw_token = create_api_token(
            name=name, scopes=scopes, created_by=request.user
        )
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect("saves:security_hub")

    request.session["fresh_api_token"] = {
        "name": token_obj.name,
        "scopes": token_obj.scopes,
        "raw": raw_token,
    }
    record_audit(
        request,
        AuditEvent.Action.API_TOKEN,
        target=f"{token_obj.name} ({token_obj.prefix}…)",
        detail=f"Escopos: {token_obj.scopes}",
    )
    messages.success(
        request,
        f"Token '{token_obj.name}' criado! Copie o valor exibido abaixo — ele não será mostrado novamente.",
    )
    return redirect("saves:security_hub")


@login_required
@write_access_required
@require_POST
def api_token_revoke(request, token_id: int):
    token_obj = get_object_or_404(ApiToken, pk=token_id)
    if token_obj.revoked_at is None:
        token_obj.revoked_at = timezone.now()
        token_obj.save(update_fields=["revoked_at"])
        record_audit(
            request,
            AuditEvent.Action.API_TOKEN,
            target=f"{token_obj.name} ({token_obj.prefix}…)",
            detail="Token revogado.",
        )
        messages.success(request, f"Token '{token_obj.name}' revogado.")
    return redirect("saves:security_hub")


@login_required
@write_access_required
@require_POST
def panel_user_create(request):
    User = get_user_model()
    username = request.POST.get("username", "").strip()[:150]
    password = request.POST.get("password", "")
    role = request.POST.get("role", UserAccessProfile.Role.READONLY).strip().lower()
    if role not in {UserAccessProfile.Role.ADMIN, UserAccessProfile.Role.READONLY}:
        role = UserAccessProfile.Role.READONLY

    if not username or len(password) < 6:
        messages.error(request, "Informe usuário e senha com pelo menos 6 caracteres.")
        return redirect("saves:security_hub")
    if User.objects.filter(username__iexact=username).exists():
        messages.error(request, f"Já existe um usuário chamado '{username}'.")
        return redirect("saves:security_hub")

    new_user = User.objects.create_user(
        username=username,
        password=password,
        is_staff=(role == UserAccessProfile.Role.ADMIN),
    )
    UserAccessProfile.objects.create(user=new_user, role=role)
    record_audit(
        request,
        AuditEvent.Action.USER_ROLE,
        target=new_user.username,
        detail=f"Usuário criado com papel={role}",
    )
    messages.success(request, f"Usuário '{new_user.username}' criado ({role}).")
    return redirect("saves:security_hub")


@login_required
@write_access_required
@require_POST
def panel_user_set_role(request, user_id: int):
    User = get_user_model()
    target_user = get_object_or_404(User, pk=user_id)
    if target_user.is_superuser:
        messages.warning(request, "Superusuários mantêm sempre acesso de Administrador.")
        return redirect("saves:security_hub")
    if target_user.pk == request.user.pk:
        messages.warning(request, "Você não pode alterar seu próprio papel.")
        return redirect("saves:security_hub")

    role = request.POST.get("role", UserAccessProfile.Role.READONLY).strip().lower()
    if role not in {UserAccessProfile.Role.ADMIN, UserAccessProfile.Role.READONLY}:
        role = UserAccessProfile.Role.READONLY
    profile = get_or_create_access_profile(target_user)
    profile.role = role
    profile.save(update_fields=["role", "updated_at"])
    record_audit(
        request,
        AuditEvent.Action.USER_ROLE,
        target=target_user.username,
        detail=f"Papel alterado para {role}",
    )
    messages.success(request, f"Papel de '{target_user.username}' atualizado para {profile.get_role_display()}.")
    return redirect("saves:security_hub")


@login_required
@write_access_required
@require_POST
def panel_user_delete(request, user_id: int):
    User = get_user_model()
    target_user = get_object_or_404(User, pk=user_id)
    if target_user.pk == request.user.pk or target_user.is_superuser:
        messages.error(request, "Não é permitido remover sua própria conta ou um superusuário.")
        return redirect("saves:security_hub")
    uname = target_user.username
    target_user.delete()
    record_audit(
        request,
        AuditEvent.Action.USER_ROLE,
        target=uname,
        detail="Usuário removido do painel.",
    )
    messages.success(request, f"Usuário '{uname}' removido.")
    return redirect("saves:security_hub")


@login_required
@write_access_required
@require_POST
def security_reencrypt_secrets(request):
    migrated = reencrypt_plaintext_secrets()
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target="AppSetting",
        detail=f"Re-criptografia em repouso: {migrated} segredo(s) migrado(s).",
    )
    messages.success(
        request,
        f"{migrated} segredo(s) em texto plano foram criptografados em repouso no banco.",
    )
    return redirect("saves:security_hub")


# ---------------------------------------------------------------------------
# Seção 5 — Fila Persistente de Jobs, Verificação de Snapshots e Backup Externo
# ---------------------------------------------------------------------------


@login_required
@require_GET
def jobs_status(request):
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
            "finished_at": j.finished_at.isoformat() if j.finished_at else None,
        }
        for j in BackgroundJob.objects.all()[:20]
    ]
    resp = JsonResponse(
        {
            "ok": True,
            "scanner_alive": is_scanner_worker_alive(),
            "has_active": any(j["status"] in {"pending", "running"} for j in jobs),
            "jobs": jobs,
        }
    )
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@write_access_required
@require_POST
def storage_verify_snapshots(request):
    started, msg, _job = enqueue_job(
        BackgroundJob.JobType.VERIFY_SNAPSHOTS,
        {"notify": True},
        dedupe_running=True,
    )
    if started:
        messages.success(request, msg)
    else:
        messages.warning(request, msg)
    return redirect("saves:storage_dashboard")


@login_required
def _maybe_enqueue_initial_backup(request, label: str) -> None:
    if request.POST.get("run_now") != "1":
        return
    started, msg, job = enqueue_job(
        BackgroundJob.JobType.BACKUP,
        {"initial": True},
        dedupe_running=True,
    )
    if started and job:
        record_audit(
            request,
            AuditEvent.Action.STORAGE_MAINTENANCE,
            target="backup",
            detail=f"1º backup após {label} enfileirado no job #{job.pk}.",
        )
        messages.info(request, f"1º backup enfileirado automaticamente (job #{job.pk}).")
    elif msg:
        messages.info(request, msg)


def _format_bytes_brief(num_bytes: int) -> str:
    value = float(max(0, int(num_bytes or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{int(num_bytes)} B"


def backup_hub(request):
    backup_keys = {
        "BACKUP_DEST",
        "BACKUP_SCHEDULE_HOURS",
        "BACKUP_ARCHIVE_KEEP_DAYS",
        "BACKUP_MAX_AGE_HOURS",
        "BACKUP_REQUIRED",
        "BACKUP_VERIFY_AFTER",
    }
    if request.method == "POST":
        if is_user_readonly(request.user):
            messages.error(request, "Conta em modo somente leitura não pode alterar configurações de backup.")
            return redirect("saves:backup_hub")
        action = request.POST.get("action") or ""
        if action == "clear_status":
            status_file = Path(settings.DATA_DIR) / "backup-status.json"
            status_file.unlink(missing_ok=True)
            if request.POST.get("clear_dest") == "1":
                save_runtime_settings({"setting_BACKUP_DEST": ""}, only_keys={"BACKUP_DEST"})
            messages.success(request, "Status de backup limpo.")
            return redirect("saves:backup_hub")
        if action == "save_rclone_token":
            dest_val = (request.POST.get("backup_dest") or "").strip()
            remote_name = (request.POST.get("remote_name") or (dest_val.split(":")[0] if ":" in dest_val else "gdrive")).strip()
            remote_type = (request.POST.get("remote_type") or "drive").strip()
            token_json = request.POST.get("rclone_token") or ""
            client_id = request.POST.get("client_id") or ""
            client_secret = request.POST.get("client_secret") or ""
            drive_id = request.POST.get("drive_id") or ""
            drive_type = request.POST.get("drive_type") or ""
            try:
                save_rclone_remote_token(
                    remote_name,
                    remote_type,
                    token_json,
                    client_id=client_id,
                    client_secret=client_secret,
                    drive_id=drive_id,
                    drive_type=drive_type,
                )
                if dest_val:
                    save_runtime_settings({"setting_BACKUP_DEST": dest_val}, only_keys={"BACKUP_DEST"})
                (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
                record_audit(
                    request,
                    AuditEvent.Action.SETTINGS_CHANGE,
                    target=f"rclone:{remote_name}",
                    detail=f"Provedor rclone '{remote_name}:' ({remote_type}) conectado no painel.",
                )
                messages.success(
                    request,
                    f"Provedor '{remote_name}:' conectado no painel! Agora você já pode clicar em 'Executar backup agora'.",
                )
                _maybe_enqueue_initial_backup(request, f"conectar {remote_name}:")
            except ValueError as exc:
                messages.error(request, redact_sensitive_text(exc))
            return redirect("saves:backup_hub")
        if action == "save_rclone_s3":
            remote_name = (request.POST.get("remote_name") or "s3").strip().rstrip(":")
            bucket_path = (request.POST.get("bucket_path") or "memcard-backup").strip().lstrip("/")
            dest_val = f"{remote_name}:{bucket_path}" if bucket_path else f"{remote_name}:"
            try:
                save_rclone_s3_remote(
                    remote_name,
                    provider=request.POST.get("s3_provider") or "AWS",
                    access_key_id=request.POST.get("access_key_id") or "",
                    secret_access_key=request.POST.get("secret_access_key") or "",
                    endpoint=request.POST.get("endpoint") or "",
                    region=request.POST.get("region") or "",
                )
                save_runtime_settings({"setting_BACKUP_DEST": dest_val}, only_keys={"BACKUP_DEST"})
                (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
                record_audit(
                    request,
                    AuditEvent.Action.SETTINGS_CHANGE,
                    target=f"rclone:{remote_name}",
                    detail=f"Provedor S3 '{remote_name}:' conectado no painel (destino={dest_val}).",
                )
                messages.success(request, f"Destino S3 '{dest_val}' conectado no painel!")
                _maybe_enqueue_initial_backup(request, f"conectar {remote_name}:")
            except ValueError as exc:
                messages.error(request, redact_sensitive_text(exc))
            return redirect("saves:backup_hub")
        if action == "save_rclone_webdav":
            remote_name = (request.POST.get("remote_name") or "nas").strip().rstrip(":")
            remote_folder = (request.POST.get("remote_folder") or "memcard-backup").strip().lstrip("/")
            dest_val = f"{remote_name}:{remote_folder}" if remote_folder else f"{remote_name}:"
            try:
                save_rclone_webdav_remote(
                    remote_name,
                    url=request.POST.get("webdav_url") or "",
                    username=request.POST.get("webdav_user") or "",
                    password=request.POST.get("webdav_password") or "",
                    vendor=request.POST.get("webdav_vendor") or "other",
                )
                save_runtime_settings({"setting_BACKUP_DEST": dest_val}, only_keys={"BACKUP_DEST"})
                (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
                record_audit(
                    request,
                    AuditEvent.Action.SETTINGS_CHANGE,
                    target=f"rclone:{remote_name}",
                    detail=f"Provedor WebDAV '{remote_name}:' conectado no painel (destino={dest_val}).",
                )
                messages.success(request, f"Destino WebDAV '{dest_val}' conectado no painel!")
                _maybe_enqueue_initial_backup(request, f"conectar {remote_name}:")
            except ValueError as exc:
                messages.error(request, redact_sensitive_text(exc))
            return redirect("saves:backup_hub")
        if action == "save_local_dest":
            local_dest = (request.POST.get("local_dest") or "").strip()
            if not local_dest or ":" in local_dest or not Path(local_dest).is_absolute() or ".." in Path(local_dest).parts:
                messages.error(request, "Informe um caminho local absoluto válido sem '..' (ex.: /mnt/hd-externo/memcard).")
                return redirect("saves:backup_hub")
            save_runtime_settings({"setting_BACKUP_DEST": local_dest}, only_keys={"BACKUP_DEST"})
            (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
            record_audit(
                request,
                AuditEvent.Action.SETTINGS_CHANGE,
                target="backup_local_dest",
                detail=f"Destino local de backup definido: {local_dest}.",
            )
            messages.success(request, f"Destino local '{local_dest}' salvo!")
            _maybe_enqueue_initial_backup(request, "definir pasta local")
            return redirect("saves:backup_hub")
        if action == "use_remote":
            remote_name = (request.POST.get("remote_name") or "").strip().rstrip(":")
            subpath = (request.POST.get("remote_folder") or "memcard-backup").strip().lstrip("/")
            remotes = get_panel_rclone_remotes()
            if remote_name not in remotes:
                messages.error(request, f"Remote '{remote_name}' não encontrado no painel.")
                return redirect("saves:backup_hub")
            dest_val = f"{remote_name}:{subpath}" if subpath else f"{remote_name}:"
            save_runtime_settings({"setting_BACKUP_DEST": dest_val}, only_keys={"BACKUP_DEST"})
            (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
            record_audit(
                request,
                AuditEvent.Action.SETTINGS_CHANGE,
                target=f"rclone:{remote_name}",
                detail=f"Destino ativo alterado para {dest_val}.",
            )
            messages.success(request, f"Destino ativo alterado para '{dest_val}'.")
            return redirect("saves:backup_hub")
        if action == "delete_remote":
            remote_name = (request.POST.get("remote_name") or "").strip().rstrip(":")
            try:
                removed = delete_rclone_remote(remote_name)
                if removed:
                    current_dest = str(get_setting("BACKUP_DEST", "") or "").strip()
                    if current_dest.startswith(f"{remote_name}:"):
                        save_runtime_settings({"setting_BACKUP_DEST": ""}, only_keys={"BACKUP_DEST"})
                        (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
                    record_audit(
                        request,
                        AuditEvent.Action.SETTINGS_CHANGE,
                        target=f"rclone:{remote_name}",
                        detail=f"Remote '{remote_name}:' removido do painel.",
                    )
                    messages.success(request, f"Destino '{remote_name}:' removido do painel.")
                else:
                    messages.info(request, f"Remote '{remote_name}:' já havia sido removido.")
            except ValueError as exc:
                messages.error(request, redact_sensitive_text(exc))
            return redirect("saves:backup_hub")

        changed, errors = save_runtime_settings(request.POST, only_keys=backup_keys)
        if errors:
            for err in errors:
                messages.error(request, err)
        elif changed:
            if "setting_BACKUP_DEST" in request.POST:
                (Path(settings.DATA_DIR) / "backup-status.json").unlink(missing_ok=True)
            record_audit(
                request,
                AuditEvent.Action.SETTINGS_CHANGE,
                target="backup_settings",
                detail=f"{changed} configuração(ões) de backup atualizada(s).",
            )
            messages.success(request, "Configurações de backup salvas e aplicadas imediatamente.")
        else:
            messages.info(request, "Nenhuma alteração detectada.")
        return redirect("saves:backup_hub")

    backup_dest = str(get_setting("BACKUP_DEST", "") or "").strip()
    schedule_hours = int(
        get_setting("BACKUP_SCHEDULE_HOURS", getattr(settings, "BACKUP_SCHEDULE_HOURS", 0))
    )
    archive_keep_days = int(get_setting("BACKUP_ARCHIVE_KEEP_DAYS", 30))
    max_age_hours = int(get_setting("BACKUP_MAX_AGE_HOURS", 48))
    backup_required = bool(get_setting("BACKUP_REQUIRED", settings.BACKUP_REQUIRED))
    backup_verify_after = bool(
        get_setting("BACKUP_VERIFY_AFTER", settings.BACKUP_VERIFY_AFTER)
    )
    backup_status = read_backup_status()
    recent_jobs = list(
        BackgroundJob.objects.filter(job_type=BackgroundJob.JobType.BACKUP)
        .order_by("-created_at")[:8]
    )
    active_backup_job = next(
        (j for j in recent_jobs if j.status in {BackgroundJob.Status.PENDING, BackgroundJob.Status.RUNNING}),
        None,
    )
    repo_root = str(Path(settings.BASE_DIR).parent)
    webdav_presets = build_webdav_presets(request_host=request.get_host())
    webdav_origin = webdav_presets[0]["url"] if webdav_presets else ""
    webdav_user = settings.WEBDAV_USER or DEFAULT_WEBDAV_USER
    panel_rclone_remotes = get_panel_rclone_remotes()
    active_remote_name = backup_dest.split(":")[0] if ":" in backup_dest else ""
    active_remote_connected = bool(
        active_remote_name
        and panel_rclone_remotes.get(active_remote_name, {}).get("configured")
    )
    summary = compute_storage_summary()
    total_backup_bytes = (
        summary["saves_usage"].total_bytes
        + summary["snapshots_usage"].total_bytes
        + summary["media_usage"].total_bytes
        + summary["db_usage"].total_bytes
    )
    local_mounts = discover_local_backup_mounts()
    for mount in local_mounts:
        mount["free_human"] = (
            _format_bytes_brief(mount["free_bytes"]) if mount["free_bytes"] is not None else "—"
        )
    return render(
        request,
        "saves/backup.html",
        {
            "backup_dest": backup_dest,
            "schedule_hours": schedule_hours,
            "next_schedule": compute_next_scheduled_backup(backup_status, schedule_hours),
            "scanner_alive": is_scanner_worker_alive(),
            "archive_keep_days": archive_keep_days,
            "max_age_hours": max_age_hours,
            "backup_status": backup_status,
            "backup_age_hours": backup_age_hours(backup_status),
            "backup_required": backup_required,
            "backup_verify_after": backup_verify_after,
            "recent_jobs": recent_jobs,
            "active_backup_job": active_backup_job,
            "panel_rclone_remotes": panel_rclone_remotes,
            "active_remote_connected": active_remote_connected,
            "s3_providers": list(SUPPORTED_S3_PROVIDERS.items()),
            "local_mounts": local_mounts,
            "storage_estimate": {
                "total_bytes": total_backup_bytes,
                "total_human": _format_bytes_brief(total_backup_bytes),
                "saves_human": _format_bytes_brief(summary["saves_usage"].total_bytes),
                "snapshots_human": _format_bytes_brief(summary["snapshots_usage"].total_bytes),
                "media_human": _format_bytes_brief(summary["media_usage"].total_bytes),
                "db_human": _format_bytes_brief(summary["db_usage"].total_bytes),
            },
            "repo_root": repo_root,
            "saves_root": str(settings.SAVES_ROOT),
            "webdav_origin": webdav_origin,
            "webdav_user": webdav_user,
            "has_webdav_pass": bool(settings.WEBDAV_PASS),
            "password_placeholder": PASSWORD_PLACEHOLDER,
        },
    )


@login_required
@write_access_required
@require_POST
def backup_test_dest(request):
    dest = (request.POST.get("dest") or "").strip() or None
    result = test_backup_destination(dest)
    if result.get("free_bytes") is not None:
        result["free_human"] = _format_bytes_brief(result["free_bytes"])
    return JsonResponse(result, status=200 if result.get("ok") else 400)


@login_required
@write_access_required
@require_POST
def backup_inspect_remote(request):
    dest = (request.POST.get("dest") or "").strip() or None
    result = list_remote_backup_archives(dest)
    return JsonResponse(result, status=200 if result.get("ok") else 400)


@login_required
@write_access_required
@require_POST
def backup_verify_now(request):
    try:
        res = verify_external_backup_now()
        details = []
        if res.get("sample_verified"):
            details.append("amostra de save OK")
        if res.get("sqlite_integrity") == "ok":
            details.append("SQLite OK")
        record_audit(
            request,
            AuditEvent.Action.STORAGE_MAINTENANCE,
            target="backup_verify",
            detail=f"Verificação avulsa de backup concluída ({', '.join(details) or 'ok'}).",
        )
        messages.success(
            request,
            f"Backup verificado com sucesso ({', '.join(details) or 'íntegro'})!",
        )
    except (ValueError, RuntimeError) as exc:
        messages.error(request, f"Falha ao verificar backup: {redact_sensitive_text(exc)}")
    return redirect("saves:backup_hub")


@login_required
@require_GET
def backup_download_full_zip(request):
    spooled, meta = build_full_backup_zip_bundle()
    if meta["saves_count"] == 0 and not meta["has_db"]:
        spooled.close()
        raise Http404("Nenhum save ou banco de dados disponível para exportar.")
    stamp = timezone.now().strftime("%Y%m%d-%H%M")
    return FileResponse(
        spooled,
        as_attachment=True,
        filename=f"memcard-backup-completo-{stamp}.zip",
        content_type="application/zip",
    )


@login_required
@write_access_required
@require_POST
def backup_download_pc_script(request):
    webdav_presets = build_webdav_presets(request_host=request.get_host())
    webdav_origin = webdav_presets[0]["url"] if webdav_presets else ""
    webdav_user = settings.WEBDAV_USER or DEFAULT_WEBDAV_USER
    local_dir = (request.POST.get("local_dir") or "~/memcard-backup").strip()
    try:
        script = build_pc_backup_script(
            webdav_origin=webdav_origin,
            webdav_user=webdav_user,
            webdav_pass=settings.WEBDAV_PASS or PASSWORD_PLACEHOLDER,
            local_dir=local_dir,
        )
    except ValueError as exc:
        messages.error(request, redact_sensitive_text(exc))
        return redirect("saves:backup_hub")
    response = HttpResponse(script, content_type="text/x-shellscript; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="memcard-backup-pc.sh"'
    response["Cache-Control"] = "no-store"
    return response


@login_required
@write_access_required
@require_POST
def storage_run_backup(request):
    next_target = request.POST.get("next", "")
    redirect_to = "saves:backup_hub" if next_target == "backup_hub" else "saves:storage_dashboard"
    if not str(get_setting("BACKUP_DEST", "") or "").strip():
        messages.error(
            request,
            "Defina o destino de backup (ex.: gdrive:memcard-backup) antes de executar o backup externo.",
        )
        return redirect(redirect_to)
    started, msg, job = enqueue_job(
        BackgroundJob.JobType.BACKUP,
        {},
        dedupe_running=True,
    )
    record_audit(
        request,
        AuditEvent.Action.STORAGE_MAINTENANCE,
        target="backup",
        detail=(
            f"Solicitação de backup enfileirada no job #{job.pk}."
            if started and job
            else f"Solicitação de backup recusada: {msg}"
        ),
    )
    if started:
        messages.success(request, msg)
    else:
        messages.warning(request, msg)
    return redirect(redirect_to)
