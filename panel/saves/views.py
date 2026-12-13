from __future__ import annotations

import hmac
import json
import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import (
    Conflict,
    Device,
    Game,
    IgnoreRule,
    SaveVersion,
    ScanRun,
    TitleSerial,
)
from .services.archive import (
    resolve_download_path,
    resolve_state_screenshot_path,
    restore_version_to_active,
)
from .services.covers import (
    apply_cover_from_url,
    apply_uploaded_cover,
    search_cover_candidates,
)
from .services.jobs import enqueue_cover_fetch, enqueue_scan, is_scan_active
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
from .services.scanner import (
    cleanup_ignored_records,
    merge_games,
    rename_game,
    reprocess_serial_games,
    scan_saves,
)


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
    sync_requested = request.POST.get("sync") == "1"
    started, detail = enqueue_scan(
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
                "new_versions": last_scan.new_versions,
                "conflicts_opened": last_scan.conflicts_opened,
                "started_at": last_scan.started_at.isoformat(),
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
    expected = settings.SCAN_WEBHOOK_TOKEN
    if not expected:
        return JsonResponse(
            {
                "status": "disabled",
                "detail": "Webhook desativado: defina SCAN_WEBHOOK_TOKEN no .env.",
            },
            status=503,
        )

    provided = _extract_bearer_token(request)
    if not provided or not hmac.compare_digest(provided, expected):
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

    started, detail = enqueue_scan(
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

    versions_qs = game.versions.select_related("device").order_by(
        "-modified_at", "-detected_at"
    )
    if kind_filter:
        versions_qs = versions_qs.filter(kind=kind_filter)

    versions = list(versions_qs)
    for ver in versions:
        ver.has_screenshot = resolve_state_screenshot_path(ver) is not None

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

    return render(
        request,
        "saves/game_detail.html",
        {
            "game": game,
            "versions": versions,
            "kind_filter": kind_filter,
            "kind_counts": kind_counts,
            "kind_choices": SaveVersion.Kind.choices,
            "open_conflicts": open_conflicts,
            "devices": devices,
            "total_versions": game.versions.count(),
            "aliases": game.aliases.all(),
            "merge_candidates": same_platform_games + other_platform_games,
        },
    )


@login_required
@require_POST
def game_rename(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    new_name = request.POST.get("name", "").strip()
    try:
        rename_game(game, new_name)
        messages.success(
            request,
            f"Jogo renomeado para '{game.name}'. O nome antigo foi salvo como alias para futuras varreduras.",
        )
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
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
        messages.success(
            request,
            f"'{source_name}' foi mesclado em '{target.name}' "
            f"({result['versions_moved']} versão(ões) e {result['conflicts_moved']} conflito(s) movidos).",
        )
        return redirect("saves:game_detail", game_id=target.pk)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("saves:game_detail", game_id=source.pk)


@login_required
@require_GET
def game_cover_search(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not settings.STEAMGRIDDB_API_KEY:
        return JsonResponse(
            {
                "error": "Configure STEAMGRIDDB_API_KEY no ambiente para buscar capas.",
                "candidates": [],
            },
            status=400,
        )
    query = request.GET.get("q", "").strip() or game.name
    candidates = search_cover_candidates(query, platform=game.platform)
    return JsonResponse({"query": query, "candidates": candidates})


@login_required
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
        messages.error(request, str(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_POST
def game_cover_upload(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    uploaded = request.FILES.get("cover")
    try:
        apply_uploaded_cover(game, uploaded)
        messages.success(request, f"Capa personalizada enviada para {game.name}.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("saves:game_detail", game_id=game.pk)


@login_required
@require_GET
def version_screenshot(request, version_id: int):
    version = get_object_or_404(SaveVersion, pk=version_id)
    shot_path = resolve_state_screenshot_path(version)
    if not shot_path:
        raise Http404("Miniatura de save state não encontrada.")
    response = FileResponse(
        shot_path.open("rb"),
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
@require_POST
def game_fetch_cover(request, game_id: int):
    game = get_object_or_404(Game, pk=game_id)
    if not settings.STEAMGRIDDB_API_KEY:
        messages.warning(
            request,
            "Configure STEAMGRIDDB_API_KEY no ambiente para baixar capas automaticamente.",
        )
        return redirect("saves:game_detail", game_id=game.pk)

    started, detail = enqueue_cover_fetch(game.pk, force=True)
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
    candidates = list(
        conflict.versions.select_related("device").order_by(
            "-modified_at", "-detected_at"
        )
    )
    for ver in candidates:
        ver.has_screenshot = resolve_state_screenshot_path(ver) is not None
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
            "scan_is_running": is_scan_active(),
            "has_webhook_token": bool(settings.SCAN_WEBHOOK_TOKEN),
            "ignore_rules": IgnoreRule.objects.all(),
            "env_ignore_patterns": settings.EXTRA_IGNORED_PATTERNS,
            "title_serials": TitleSerial.objects.all(),
        },
    )


@login_required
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
@require_POST
def ignore_rule_toggle(request, rule_id: int):
    rule = get_object_or_404(IgnoreRule, pk=rule_id)
    rule.enabled = not rule.enabled
    rule.save(update_fields=["enabled"])
    state = "ativada" if rule.enabled else "desativada"
    messages.success(request, f"Regra '{rule.pattern}' {state}.")
    return redirect("saves:scan_history")


@login_required
@require_POST
def ignore_rule_delete(request, rule_id: int):
    rule = get_object_or_404(IgnoreRule, pk=rule_id)
    pat = rule.pattern
    rule.delete()
    messages.success(request, f"Regra '{pat}' removida.")
    return redirect("saves:scan_history")


@login_required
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
@require_POST
def title_serial_delete(request, serial_id: int):
    obj = get_object_or_404(TitleSerial, pk=serial_id)
    code = obj.serial
    obj.delete()
    messages.success(request, f"Mapeamento do serial '{code}' removido.")
    return redirect("saves:scan_history")


@login_required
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
