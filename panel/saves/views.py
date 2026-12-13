from __future__ import annotations

import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import Conflict, Device, Game, SaveVersion, ScanRun
from .services.archive import resolve_download_path, restore_version_to_active
from .services.covers import fetch_cover_for_game
from .services.providers import (
    DEFAULT_EMULATOR_FOLDER,
    DEFAULT_WEBDAV_USER,
    PASSWORD_PLACEHOLDER,
    build_webdav_presets,
    get_provider_folder_status,
    normalize_origin,
    render_curl_test_cmd,
    render_jksv_pc_rclone_cmd,
    render_jksv_webdav_json,
    render_ludusavi_rclone_cmd,
    render_ludusavi_systemd_install_cmd,
    render_ludusavi_systemd_service,
    render_ludusavi_systemd_timer,
    render_retroarch_cfg,
    render_standalone_rclone_cmd,
    render_switch_sync_json,
    render_switch_sync_systemd_install_cmd,
    render_switch_sync_systemd_service,
    render_switch_sync_systemd_timer,
)
from .services.scanner import scan_saves


@require_GET
def healthz(request):
    return JsonResponse({"status": "ok"})


@login_required
@require_GET
def dashboard(request):
    query = request.GET.get("q", "").strip()
    platform_filter = request.GET.get("platform", "").strip()
    only_conflicts = request.GET.get("conflicts") == "1"
    sort_by = request.GET.get("sort", "recent")

    latest_version_qs = SaveVersion.objects.filter(game=OuterRef("pk")).order_by(
        "-modified_at", "-detected_at"
    )

    games = Game.objects.annotate(
        version_count=Count("versions", distinct=True),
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

    if only_conflicts:
        games = games.filter(open_conflicts__gt=0)

    if sort_by == "name":
        games = games.order_by("name")
    elif sort_by == "versions":
        games = games.order_by("-version_count", "name")
    else:
        games = games.order_by("-last_modified", "name")

    platforms = (
        Game.objects.values_list("platform", flat=True)
        .distinct()
        .order_by("platform")
    )

    stats = {
        "total_games": Game.objects.count(),
        "total_versions": SaveVersion.objects.count(),
        "open_conflicts": Conflict.objects.filter(resolved_at__isnull=True).count(),
        "total_devices": Device.objects.count(),
    }

    return render(
        request,
        "saves/dashboard.html",
        {
            "games": games,
            "platforms": platforms,
            "stats": stats,
            "query": query,
            "platform_filter": platform_filter,
            "only_conflicts": only_conflicts,
            "sort_by": sort_by,
            "last_scan": ScanRun.objects.order_by("-started_at").first(),
        },
    )


@login_required
@require_POST
def trigger_scan(request):
    full = request.POST.get("full") == "1"
    run = scan_saves(full=full)
    if run.status == ScanRun.Status.OK:
        messages.success(
            request,
            f"Varredura concluída: {run.files_seen} arquivos vistos, "
            f"{run.new_versions} nova(s) versão(ões), "
            f"{run.conflicts_opened} novo(s) conflito(s).",
        )
    else:
        messages.error(request, f"Erro na varredura: {run.error_message}")
    next_url = request.POST.get("next") or "saves:dashboard"
    if next_url.startswith("/"):
        return redirect(next_url)
    return redirect("saves:dashboard")


@login_required
@require_GET
def game_detail(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    kind_filter = request.GET.get("kind", "").strip()

    versions_qs = game.versions.select_related("device").order_by(
        "-modified_at", "-detected_at"
    )
    if kind_filter:
        versions_qs = versions_qs.filter(kind=kind_filter)

    open_conflicts = game.conflicts.filter(resolved_at__isnull=True).prefetch_related(
        "versions"
    )
    kind_counts = {
        row["kind"]: row["total"]
        for row in game.versions.values("kind").annotate(total=Count("id"))
    }
    devices = Device.objects.all()

    return render(
        request,
        "saves/game_detail.html",
        {
            "game": game,
            "versions": versions_qs,
            "kind_filter": kind_filter,
            "kind_counts": kind_counts,
            "kind_choices": SaveVersion.Kind.choices,
            "open_conflicts": open_conflicts,
            "devices": devices,
            "total_versions": game.versions.count(),
        },
    )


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
@require_POST
def game_fetch_cover(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not settings.STEAMGRIDDB_API_KEY:
        messages.warning(
            request,
            "Configure STEAMGRIDDB_API_KEY no ambiente para baixar capas automaticamente.",
        )
        return redirect("saves:game_detail", game_id=game.pk)

    ok = fetch_cover_for_game(game, force=True)
    if ok:
        messages.success(request, f"Capa atualizada para {game.name}.")
    else:
        messages.warning(
            request, f"Nenhuma capa encontrada no SteamGridDB para {game.name}."
        )
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_GET
def version_download(request, version_id: int):
    version = get_object_or_404(
        SaveVersion.objects.select_related("game"), pk=version_id
    )
    file_path = resolve_download_path(version)
    if not file_path:
        raise Http404("Arquivo desta versão não está mais disponível para download.")

    original_name = Path(version.canonical_target_path).name
    stem = Path(original_name).stem
    suffix = Path(original_name).suffix
    download_name = f"{stem}_{version.short_hash}{suffix}"

    return FileResponse(
        file_path.open("rb"),
        as_attachment=True,
        filename=download_name,
        content_type="application/octet-stream",
    )


@login_required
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
        messages.success(
            request,
            f"Versão {version.short_hash} restaurada para {version.canonical_target_path}. "
            "As versões anteriores continuam preservadas no histórico.",
        )
        if version.canonical_target_path.startswith("retroarch/"):
            messages.warning(
                request,
                "Atenção (RetroArch Cloud Sync): o RetroArch decide o que baixar pelo arquivo "
                "manifest.server. Se o aparelho não puxar a versão restaurada automaticamente, "
                "baixe este arquivo pelo painel, copie-o na pasta de saves do aparelho e sincronize a partir dele.",
            )
    except Exception as exc:
        messages.error(request, f"Não foi possível restaurar a versão: {exc}")

    return redirect("saves:game_detail", game_id=version.game_id)


@login_required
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


@login_required
@require_GET
def conflict_detail(request, conflict_id: int):
    conflict = get_object_or_404(
        Conflict.objects.select_related("game", "chosen"), pk=conflict_id
    )
    candidates = conflict.versions.select_related("device").order_by(
        "-modified_at", "-detected_at"
    )
    return render(
        request,
        "saves/conflict_detail.html",
        {
            "conflict": conflict,
            "candidates": candidates,
        },
    )


@login_required
@require_POST
def conflict_resolve(request, conflict_id: int):
    conflict = get_object_or_404(
        Conflict.objects.select_related("game"), pk=conflict_id
    )
    chosen_id = request.POST.get("chosen_version_id")
    action = request.POST.get("action", "mark")
    note = request.POST.get("note", "").strip()[:300]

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
            messages.error(request, f"Erro ao copiar versão escolhida: {exc}")
            return redirect("saves:conflict_detail", conflict_id=conflict.pk)

    conflict.chosen = chosen
    conflict.resolved_at = timezone.now()
    conflict.resolution_note = note
    conflict.save(update_fields=["chosen", "resolved_at", "resolution_note"])

    if action == "restore":
        # Re-scan registers the restored active file after conflict is marked resolved
        scan_saves()

    if action == "restore":
        messages.success(
            request,
            f"Conflito resolvido: versão {chosen.short_hash} aplicada ao caminho ativo "
            "e todas as outras versões foram mantidas no histórico.",
        )
        if chosen.canonical_target_path.startswith("retroarch/"):
            messages.warning(
                request,
                "Atenção (RetroArch Cloud Sync): o RetroArch decide o que baixar pelo manifest.server. "
                "Se os aparelhos não baixarem esta versão automaticamente, baixe o arquivo escolhido, "
                "aplique-o no aparelho principal e remova a cópia divergente dos outros antes do próximo sync.",
            )
    else:
        messages.success(
            request,
            f"Conflito marcado como resolvido com a versão {chosen.short_hash}. "
            "Lembre-se de mover o save local divergente no outro aparelho antes do próximo sync.",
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
            "conflict_window": settings.CONFLICT_WINDOW_MINUTES,
        },
    )


@login_required
@require_GET
def connect_hub(request):
    presets = build_webdav_presets(request_host=request.get_host())
    default_origin = presets[0]["url"]
    webdav_user = settings.WEBDAV_USER or DEFAULT_WEBDAV_USER
    folder_status = get_provider_folder_status()
    missing_folders = [
        name for name, info in folder_status.items() if not info["exists"]
    ]

    context = {
        "presets": presets,
        "default_origin": default_origin,
        "webdav_user": webdav_user,
        "password_placeholder": PASSWORD_PLACEHOLDER,
        "has_webdav_pass": bool(settings.WEBDAV_PASS),
        "default_emulator": DEFAULT_EMULATOR_FOLDER,
        "folder_status": folder_status,
        "folder_status_list": list(folder_status.values()),
        "missing_folders": missing_folders,
        "saves_root": str(settings.SAVES_ROOT),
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
            "switch_sync_json": render_switch_sync_json(),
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
    }
    return render(request, "saves/connect.html", context)


@login_required
@require_POST
def connect_reveal_password(request):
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
    "jksv": ("webdav.json", "application/json; charset=utf-8"),
    "jksv-pc-rclone": ("jksv-pc-rclone.sh", "text/x-shellscript; charset=utf-8"),
    "switch-sync-config": ("switch-sync.json", "application/json; charset=utf-8"),
    "switch-sync-service": ("switch-sync.service", "text/plain; charset=utf-8"),
    "switch-sync-timer": ("switch-sync.timer", "text/plain; charset=utf-8"),
    "switch-sync-install": ("install-switch-sync-timer.sh", "text/x-shellscript; charset=utf-8"),
    "retroarch": ("retroarch.cfg.snippet", "text/plain; charset=utf-8"),
    "ludusavi-rclone": ("ludusavi-rclone.sh", "text/x-shellscript; charset=utf-8"),
    "ludusavi-service": ("ludusavi-sync.service", "text/plain; charset=utf-8"),
    "ludusavi-timer": ("ludusavi-sync.timer", "text/plain; charset=utf-8"),
    "ludusavi-install": ("install-ludusavi-timer.sh", "text/x-shellscript; charset=utf-8"),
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
        elif artifact == "standalone-rclone":
            content = render_standalone_rclone_cmd(origin, username, password, emulator)
        else:
            raise Http404("Arquivo de configuração não suportado.")

    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
