from __future__ import annotations

import hmac
import io
import json
import mimetypes
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import ApiToken, AuditEvent, Conflict, Device, Game, SaveVersion
from .services.archive import (
    cleanup_sync_conflict_files,
    delete_game_saves_everywhere,
    delete_save_version_everywhere,
    read_version_bytes,
    restore_pre_restore_snapshot,
    restore_version_to_active_safe,
    UploadBaseChanged,
)
from .services.audit import (
    authenticate_api_token_any,
    is_api_token_revoked,
    is_user_readonly,
    record_audit,
)
from .services.covers import fetch_banner_for_game, fetch_cover_for_game
from .services.htpasswd import delete_htpasswd_user
from .services.integrity import check_save_bytes_integrity
from .services.providers import (
    DEFAULT_WEBDAV_USER,
    build_webdav_presets,
    publish_pc_conflict_resolution,
    publish_switch_conflict_resolution,
    resolve_game_jksv_folder,
)
from .services.redaction import redact_sensitive_text
from .services.retention import gc_orphan_snapshots, prune_old_versions
from .services.runtime_settings import get_setting, save_runtime_settings
from .services.scanner import publish_uploaded_save, scan_saves

READ_SCOPES: tuple[str, ...] = ("readonly", "scan", "agent", "write", "admin")
WRITE_SCOPES: tuple[str, ...] = ("write", "admin")
ADMIN_SCOPES: tuple[str, ...] = ("admin",)
MAX_UPLOAD_BYTES = 64 * 1024 * 1024

SHARED_SETTING_KEYS: dict[str, str] = {
    "retention_policy": "RETENTION_POLICY",
    "retention_keep_saves": "RETENTION_KEEP_SAVES",
    "retention_keep_states": "RETENTION_KEEP_STATES",
    "retention_keep_other": "RETENTION_KEEP_OTHER",
    "retention_gfs_daily_days": "RETENTION_GFS_DAILY_DAYS",
    "retention_gfs_weekly_weeks": "RETENTION_GFS_WEEKLY_WEEKS",
    "conflict_window_minutes": "CONFLICT_WINDOW_MINUTES",
}


def _no_store(resp):
    resp["Cache-Control"] = "no-store"
    return resp


def _json_error(error: str, detail: str, status: int, **extra: Any) -> JsonResponse:
    payload: dict[str, Any] = {"ok": False, "error": error, "detail": detail}
    payload.update(extra)
    return _no_store(JsonResponse(payload, status=status))


def _extract_header_token(request, *, allow_query: bool = False) -> str:
    auth = request.META.get("HTTP_AUTHORIZATION", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    header_tok = request.META.get("HTTP_X_MEMCARD_TOKEN", "").strip()
    if header_tok:
        return header_tok
    if allow_query:
        return request.GET.get("token", "").strip()
    return ""


def _parse_json_body(request) -> dict[str, Any] | None:
    raw = request.body or b""
    if not raw.strip():
        return {}
    if len(raw) > 256 * 1024:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _authorize_v1(
    request,
    required_scopes: tuple[str, ...],
    *,
    allow_query_token: bool = False,
    require_write: bool = False,
    require_admin: bool = False,
) -> tuple[dict[str, Any] | None, JsonResponse | None]:
    raw_token = _extract_header_token(request, allow_query=allow_query_token)
    if raw_token:
        token_obj, allowed = authenticate_api_token_any(raw_token, required_scopes)
        if token_obj is not None:
            if not allowed:
                return None, _json_error(
                    "insufficient_scope",
                    f"Este token não possui escopo suficiente ({', '.join(required_scopes)}).",
                    403,
                    required_scopes=list(required_scopes),
                )
            scopes = token_obj.scope_list
            role = "admin" if "admin" in scopes else ("write" if "write" in scopes else "readonly")
            return {
                "auth_type": "token",
                "user_name": token_obj.name,
                "user_role": role,
                "scopes": scopes,
                "token_prefix": token_obj.prefix,
                "token_obj": token_obj,
            }, None

        # Compatibilidade com token legado apenas para leitura
        if not require_write and not require_admin:
            legacy = str(get_setting("SCAN_WEBHOOK_TOKEN", "") or "")
            if legacy and hmac.compare_digest(raw_token, legacy):
                return {
                    "auth_type": "legacy_token",
                    "user_name": "Token legado",
                    "user_role": "readonly",
                    "scopes": ["scan", "readonly"],
                    "token_prefix": "",
                    "token_obj": None,
                }, None
        if is_api_token_revoked(raw_token):
            return None, _json_error(
                "token_revoked",
                "Este dispositivo foi revogado no painel.",
                401,
            )
        return None, _json_error(
            "unauthorized",
            "Token inválido, expirado ou revogado.",
            401,
        )

    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        from saves.middleware import is_session_totp_satisfied

        if not is_session_totp_satisfied(request):
            return None, _json_error(
                "totp_required",
                "Verificação de dois fatores (2FA) pendente nesta sessão.",
                401,
            )
        if require_write or require_admin:
            # Garante proteção CSRF em POST autenticado por cookie de sessão
            csrf_failure = CsrfViewMiddleware(lambda _req: None).process_view(
                request, None, (), {}
            )
            if csrf_failure is not None:
                return None, _json_error(
                    "csrf_failed",
                    "Verificação CSRF falhou para sessão autenticada por cookie.",
                    403,
                )
            if is_user_readonly(user):
                return None, _json_error(
                    "insufficient_scope",
                    "Seu usuário é somente leitura e não pode executar esta ação.",
                    403,
                    required_scopes=list(required_scopes),
                )
        is_ro = is_user_readonly(user)
        role = "readonly" if is_ro else "admin"
        scopes = ["readonly"] if is_ro else list(ApiToken.VALID_SCOPES)
        return {
            "auth_type": "session",
            "user_name": user.get_username(),
            "user_role": role,
            "scopes": scopes,
            "token_prefix": "",
            "token_obj": None,
        }, None

    return None, _json_error(
        "unauthorized",
        "Autenticação necessária (sessão ou Authorization: Bearer <ApiToken>).",
        401,
    )


def _version_to_dict(v: SaveVersion) -> dict[str, Any]:
    return {
        "id": v.pk,
        "filename": v.filename,
        "relative_path": v.relative_path,
        "sha256": v.sha256,
        "size": v.size,
        "device": v.device.name if v.device else None,
        "kind": v.kind,
        "is_deleted_copy": v.is_deleted_copy,
        "pinned": v.pinned,
        "note": v.note,
        "integrity_status": v.integrity_status,
        "integrity_detail": v.integrity_detail,
        "modified_at": v.modified_at.isoformat() if v.modified_at else None,
        "detected_at": v.detected_at.isoformat() if v.detected_at else None,
    }


def _read_shared_settings_payload() -> dict[str, Any]:
    return {
        "retention_policy": str(get_setting("RETENTION_POLICY", "gfs") or "gfs"),
        "retention_keep_saves": int(get_setting("RETENTION_KEEP_SAVES", 10) or 10),
        "retention_keep_states": int(get_setting("RETENTION_KEEP_STATES", 5) or 5),
        "retention_keep_other": int(get_setting("RETENTION_KEEP_OTHER", 5) or 5),
        "retention_gfs_daily_days": int(get_setting("RETENTION_GFS_DAILY_DAYS", 7) or 7),
        "retention_gfs_weekly_weeks": int(get_setting("RETENTION_GFS_WEEKLY_WEEKS", 4) or 4),
        "conflict_window_minutes": int(get_setting("CONFLICT_WINDOW_MINUTES", 30) or 30),
        "allow_restore": bool(settings.ALLOW_RESTORE),
    }


@require_GET
def api_v1_me(request):
    ctx, err = _authorize_v1(request, READ_SCOPES)
    if err is not None:
        return err
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "api": "memcard-v1",
                "auth_type": ctx["auth_type"],
                "user_name": ctx["user_name"],
                "user_role": ctx["user_role"],
                "scopes": ctx["scopes"],
                "allow_restore": bool(settings.ALLOW_RESTORE),
                "token_prefix": ctx["token_prefix"],
            }
        )
    )


def _extract_version_profile(version: SaveVersion) -> str:
    rel = (version.origin_path or version.relative_path or "").replace("\\", "/")
    parts = [p for p in rel.split("/") if p]
    if len(parts) >= 4 and parts[0].lower() == "jksv":
        return parts[2]
    stem = Path(rel).stem
    for sep in (" - ", "__"):
        if sep in stem:
            tokens = [t.strip() for t in stem.split(sep) if t.strip()]
            if len(tokens) >= 2 and tokens[0].lower() in {"pc", "android", "switch"}:
                return tokens[1][:64]
    return ""


@require_GET
def api_v1_conflict_detail(request, conflict_id: int):
    _ctx, err = _authorize_v1(request, READ_SCOPES)
    if err is not None:
        return err
    conflict = get_object_or_404(
        Conflict.objects.select_related("game", "chosen"), pk=conflict_id
    )
    candidates = []
    for v in conflict.versions.select_related("device").order_by("-modified_at", "-id"):
        item = _version_to_dict(v)
        item["profile"] = _extract_version_profile(v)
        candidates.append(item)
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "conflict": {
                    "id": conflict.pk,
                    "game_id": conflict.game_id,
                    "game_name": conflict.game.name,
                    "platform": conflict.game.platform,
                    "relative_path": conflict.relative_path,
                    "reason": conflict.reason,
                    "reason_label": conflict.get_reason_display(),
                    "is_open": conflict.is_open,
                    "detected_at": conflict.detected_at.isoformat(),
                    "resolved_at": conflict.resolved_at.isoformat() if conflict.resolved_at else None,
                    "chosen_version_id": conflict.chosen_id,
                    "resolution_note": conflict.resolution_note,
                    "resolution_reason": conflict.resolution_reason,
                },
                "allow_restore": bool(settings.ALLOW_RESTORE),
                "convergence_status": conflict.convergence_status,
                "can_undo": bool(conflict.pre_restore_snapshot),
                "converged_at": conflict.converged_at.isoformat() if conflict.converged_at else None,
                "game_conflict_policy": conflict.game.conflict_policy,
                "candidates": candidates,
            }
        )
    )


@require_GET
def api_v1_version_download(request, version_id: int):
    _ctx, err = _authorize_v1(request, READ_SCOPES)
    if err is not None:
        return err
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    raw_bytes = read_version_bytes(version)
    if raw_bytes is None:
        raise Http404("Arquivo desta versão não está mais disponível para download.")
    original_name = Path(version.canonical_target_path).name
    stem = Path(original_name).stem
    suffix = Path(original_name).suffix
    download_name = f"{stem}_{version.short_hash}{suffix}"
    resp = FileResponse(
        io.BytesIO(raw_bytes),
        as_attachment=True,
        filename=download_name,
        content_type="application/octet-stream",
    )
    resp["X-MemCard-SHA256"] = version.sha256
    return _no_store(resp)


@csrf_exempt
@require_POST
def api_v1_game_favorite(request, game_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    game = get_object_or_404(Game, pk=game_id)
    if "is_favorite" in body and body["is_favorite"] is not None:
        game.is_favorite = _parse_bool(body["is_favorite"], default=game.is_favorite)
    else:
        game.is_favorite = not game.is_favorite
    game.save(update_fields=["is_favorite", "updated_at"])
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target=f"game:{game.pk}",
        detail=f"{ctx['user_name']} alterou favorito de '{game.name}' para {game.is_favorite}",
    )
    return _no_store(
        JsonResponse({"ok": True, "game_id": game.pk, "is_favorite": game.is_favorite})
    )


@csrf_exempt
@require_POST
def api_v1_game_retention(request, game_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    game = get_object_or_404(Game, pk=game_id)
    raw_val = body.get("retention_keep_override")
    if raw_val is None or raw_val == "":
        game.retention_keep_override = None
    else:
        try:
            parsed = int(raw_val)
        except (TypeError, ValueError):
            return _json_error(
                "validation_error",
                "Informe um inteiro entre 1 e 500 ou null para o padrão global.",
                400,
            )
        if parsed < 1 or parsed > 500:
            return _json_error(
                "validation_error",
                "A retenção por jogo deve ficar entre 1 e 500 versões.",
                400,
            )
        game.retention_keep_override = parsed
    game.save(update_fields=["retention_keep_override", "updated_at"])
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target=f"game:{game.pk}",
        detail=f"{ctx['user_name']} definiu retenção de '{game.name}' para {game.retention_keep_override}",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "game_id": game.pk,
                "retention_keep_override": game.retention_keep_override,
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_game_upload_save(request, game_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    if not settings.ALLOW_RESTORE:
        return _json_error(
            "restore_disabled",
            "Upload direto de save está desativado no servidor (ALLOW_RESTORE=False).",
            403,
        )
    game = get_object_or_404(Game, pk=game_id)
    target_rel = request.POST.get("target_path", "").strip()
    uploaded = request.FILES.get("save_file")
    force_corrupt = _parse_bool(request.POST.get("force_corrupt"), default=False)
    if uploaded is None:
        return _json_error("validation_error", "Envie o arquivo no campo 'save_file'.", 400)
    if getattr(uploaded, "size", 0) > MAX_UPLOAD_BYTES:
        return _json_error("validation_error", "O arquivo excede o limite de 64 MB.", 400)

    raw_preview = uploaded.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_preview) > MAX_UPLOAD_BYTES:
        return _json_error("validation_error", "O arquivo excede o limite de 64 MB.", 400)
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
        return _json_error(
            "corrupt_save",
            f"Upload bloqueado pelo Save Sanity Check: {sanity.detail}",
            422,
            integrity_status=sanity.status,
            integrity_detail=sanity.detail,
        )

    try:
        digest, replay = publish_uploaded_save(
            game, target_rel, raw_preview, base_sha256=request.POST.get("base_sha256"),
        )
        from .services.storage import invalidate_storage_summary_cache

        invalidate_storage_summary_cache()
    except UploadBaseChanged as exc:
        return _json_error("base_changed", str(exc), 409, current_sha256=exc.current_sha256)
    except PermissionError as exc:
        return _json_error("restore_disabled", redact_sensitive_text(exc), 403)
    except ValueError as exc:
        return _json_error("validation_error", redact_sensitive_text(exc), 400)
    except Exception as exc:
        return _json_error(
            "upload_failed",
            f"Erro ao gravar save enviado: {redact_sensitive_text(exc)}",
            500,
        )

    record_audit(
        request,
        AuditEvent.Action.SAVE_UPLOAD,
        target=target_rel,
        detail=f"API v1 ({ctx['user_name']}) · Jogo: {game.name}",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "game_id": game.pk,
                "sha256": digest,
                "already_current": replay,
                "target_path": target_rel.lstrip("/"),
                "integrity_status": sanity.status,
                "integrity_detail": sanity.detail,
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_version_pin(request, version_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    if "pinned" in body and body["pinned"] is not None:
        version.pinned = _parse_bool(body["pinned"], default=version.pinned)
    elif "note" not in body:
        version.pinned = not version.pinned
    if "note" in body:
        version.note = str(body.get("note") or "").strip()[:240]
        if version.note and "pinned" not in body:
            version.pinned = True
    version.save(update_fields=["pinned", "note"])
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target=f"version:{version.pk}",
        detail=f"{ctx['user_name']} atualizou pin={version.pinned} em {version.game.name}",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "version_id": version.pk,
                "pinned": version.pinned,
                "note": version.note,
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_version_restore(request, version_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    confirm_text = str(body.get("confirm_text") or "").strip().upper()
    if confirm_text != "CONFIRMAR":
        return _json_error(
            "confirmation_required",
            "Confirmação explícita necessária: envie confirm_text='CONFIRMAR'.",
            400,
        )
    if not settings.ALLOW_RESTORE:
        return _json_error(
            "restore_disabled",
            "Restauração direta está desativada no servidor (ALLOW_RESTORE=False).",
            403,
        )
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    try:
        restored_abs, _backup_rel = restore_version_to_active_safe(version)
        try:
            restored_rel = restored_abs.relative_to(Path(settings.SAVES_ROOT)).as_posix()
        except ValueError:
            restored_rel = version.canonical_target_path
        scan_saves(wait_for_lock=True)
    except PermissionError as exc:
        return _json_error("restore_disabled", redact_sensitive_text(exc), 403)
    except FileNotFoundError as exc:
        return _json_error("not_found", redact_sensitive_text(exc), 404)
    except Exception as exc:
        return _json_error(
            "restore_failed",
            f"Não foi possível restaurar a versão: {redact_sensitive_text(exc)}",
            500,
        )
    record_audit(
        request,
        AuditEvent.Action.SAVE_RESTORE,
        target=restored_rel,
        detail=f"API v1 ({ctx['user_name']}) · Jogo: {version.game.name} · versão {version.short_hash}",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "version_id": version.pk,
                "game_id": version.game_id,
                "restored_path": restored_rel,
                "short_hash": version.short_hash,
            }
        )
    )


def _publish_conflict_directive(request, conflict: Conflict, chosen: SaveVersion) -> bool:
    presets = build_webdav_presets(request_host=request.get_host())
    origin = presets[0]["url"] if presets else None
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
        return bool(published)
    if conflict.reason == Conflict.Reason.PC_CONFLICT or conflict.relative_path.startswith("pc/"):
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
        published, _method = publish_pc_conflict_resolution(
            game_slug=game_slug,
            pc_folder=pc_folder,
            chosen_side=chosen_side,
            conflict_id=conflict.pk,
            origin=origin,
            username=settings.WEBDAV_USER or DEFAULT_WEBDAV_USER,
            password=settings.WEBDAV_PASS or None,
        )
        return bool(published)
    return False


@csrf_exempt
@require_POST
def api_v1_conflict_resolve(request, conflict_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    conflict = get_object_or_404(Conflict.objects.select_related("game"), pk=conflict_id)
    chosen_id_raw = body.get("chosen_version_id")
    try:
        chosen_id = int(chosen_id_raw)
    except (TypeError, ValueError):
        return _json_error(
            "validation_error",
            "Informe um identificador numérico válido em 'chosen_version_id'.",
            400,
        )
    action = str(body.get("action") or "mark").strip().lower()
    if action not in {"mark", "restore"}:
        return _json_error("validation_error", "Ação inválida (use 'mark' ou 'restore').", 400)
    note = str(body.get("note") or "").strip()[:300]
    reason = str(body.get("resolution_reason") or "manual").strip()[:40]
    cleanup_sync = _parse_bool(body.get("cleanup_sync_conflicts"), default=False)
    confirm_text = str(body.get("confirm_text") or "").strip().upper()
    confirmed = confirm_text == "CONFIRMAR"

    if (action == "restore" or cleanup_sync) and not confirmed:
        return _json_error(
            "confirmation_required",
            "Confirmação explícita necessária: envie confirm_text='CONFIRMAR'.",
            400,
        )

    chosen = get_object_or_404(conflict.versions, pk=chosen_id)
    backup_rel = ""
    if action == "restore":
        if not settings.ALLOW_RESTORE:
            return _json_error(
                "restore_disabled",
                "Restauração direta está desativada no servidor (ALLOW_RESTORE=False).",
                403,
            )
        try:
            _restored, backup_rel = restore_version_to_active_safe(chosen)
        except Exception as exc:
            return _json_error(
                "restore_failed",
                f"Erro ao restaurar versão escolhida: {redact_sensitive_text(exc)}",
                500,
            )

    conflict.chosen = chosen
    conflict.resolved_at = timezone.now()
    conflict.resolution_note = note
    conflict.resolution_reason = reason
    conflict.convergence_status = "pending"
    if backup_rel:
        conflict.pre_restore_snapshot = backup_rel
    conflict.save(
        update_fields=[
            "chosen",
            "resolved_at",
            "resolution_note",
            "resolution_reason",
            "convergence_status",
            "pre_restore_snapshot",
        ]
    )
    record_audit(
        request,
        AuditEvent.Action.CONFLICT_RESOLVE,
        target=conflict.relative_path,
        detail=(
            f"API v1 ({ctx['user_name']}) · Conflito #{conflict.pk} ({conflict.game.name}) · "
            f"versão {chosen.short_hash} · ação={action} · motivo={reason or 'manual'}"
        ),
    )

    directive_published = _publish_conflict_directive(request, conflict, chosen)
    cleaned_count = 0
    if cleanup_sync and settings.ALLOW_RESTORE:
        cleaned_count = cleanup_sync_conflict_files(conflict)
    scan_warning = ""
    if action == "restore":
        try:
            scan_saves(wait_for_lock=True)
        except Exception as exc:
            scan_warning = f"Restauração aplicada, mas a reindexação imediata falhou: {redact_sensitive_text(exc)}"

    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "conflict_id": conflict.pk,
                "chosen_version_id": chosen.pk,
                "action": action,
                "resolved_at": conflict.resolved_at.isoformat(),
                "cleaned_count": cleaned_count,
                "directive_published": directive_published,
                "convergence_status": conflict.convergence_status,
                "can_undo": bool(conflict.pre_restore_snapshot),
                **({"scan_warning": scan_warning} if scan_warning else {}),
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_conflict_confirm_convergence(request, conflict_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    conflict = get_object_or_404(Conflict, pk=conflict_id)
    now = timezone.now()
    conflict.convergence_status = "converged"
    conflict.converged_at = now
    conflict.save(update_fields=["convergence_status", "converged_at"])
    record_audit(
        request,
        AuditEvent.Action.CONFLICT_RESOLVE,
        target=conflict.relative_path,
        detail=f"API v1 ({ctx['user_name']}) confirmou convergência do conflito #{conflict.pk}",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "conflict_id": conflict.pk,
                "convergence_status": conflict.convergence_status,
                "converged_at": now.isoformat(),
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_conflict_undo(request, conflict_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    if str(body.get("confirm_text") or "").strip().upper() != "CONFIRMAR":
        return _json_error(
            "confirmation_required",
            "Confirmação explícita necessária: envie confirm_text='CONFIRMAR'.",
            400,
        )
    conflict = get_object_or_404(Conflict.objects.select_related("chosen"), pk=conflict_id)
    if not conflict.pre_restore_snapshot:
        return _json_error(
            "not_found",
            "Não há cópia pré-restauração disponível para desfazer este conflito.",
            404,
        )
    target_rel = (
        conflict.chosen.canonical_target_path
        if conflict.chosen is not None
        else conflict.relative_path
    )
    try:
        restore_pre_restore_snapshot(conflict.pre_restore_snapshot, target_rel)
    except PermissionError as exc:
        return _json_error("restore_disabled", redact_sensitive_text(exc), 403)
    except FileNotFoundError as exc:
        return _json_error("not_found", redact_sensitive_text(exc), 404)
    except Exception as exc:
        return _json_error("undo_failed", redact_sensitive_text(exc), 500)

    conflict.resolved_at = None
    conflict.convergence_status = "reverted"
    conflict.converged_at = None
    conflict.pre_restore_snapshot = ""
    conflict.save(
        update_fields=[
            "resolved_at",
            "convergence_status",
            "converged_at",
            "pre_restore_snapshot",
        ]
    )
    record_audit(
        request,
        AuditEvent.Action.CONFLICT_RESOLVE,
        target=conflict.relative_path,
        detail=f"API v1 ({ctx['user_name']}) desfez restauração do conflito #{conflict.pk}",
    )
    scan_warning = ""
    try:
        scan_saves(wait_for_lock=True)
    except Exception as exc:
        scan_warning = f"Reversão aplicada, mas a reindexação imediata falhou: {redact_sensitive_text(exc)}"
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "conflict_id": conflict.pk,
                "convergence_status": conflict.convergence_status,
                "is_open": conflict.is_open,
                **({"scan_warning": scan_warning} if scan_warning else {}),
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_game_conflict_policy(request, game_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    policy = str(body.get("conflict_policy") or "").strip().lower()
    if policy not in {"ask", "prefer_pc", "prefer_switch", "prefer_android", "prefer_newest"}:
        return _json_error(
            "validation_error",
            "Política inválida (use ask, prefer_pc, prefer_switch, prefer_android ou prefer_newest).",
            400,
        )
    game = get_object_or_404(Game, pk=game_id)
    game.conflict_policy = policy
    game.save(update_fields=["conflict_policy"])
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target=f"game:{game.pk}",
        detail=f"API v1 ({ctx['user_name']}) definiu conflict_policy={policy} para {game.name}",
    )
    return _no_store(
        JsonResponse({"ok": True, "game_id": game.pk, "conflict_policy": game.conflict_policy})
    )


@csrf_exempt
@require_POST
def api_v1_storage_prune(request):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    dry_run = _parse_bool(body.get("dry_run"), default=True)
    if not dry_run:
        confirm_text = str(body.get("confirm_text") or "").strip().upper()
        if confirm_text != "CONFIRMAR":
            return _json_error(
                "confirmation_required",
                "Aplicar retenção requer confirm_text='CONFIRMAR'.",
                400,
            )

    prune_report = prune_old_versions(dry_run=dry_run)
    gc_report = gc_orphan_snapshots(dry_run=dry_run)
    versions_pruned = getattr(prune_report, "versions_pruned", 0)
    snapshots_removed = getattr(prune_report, "blobs_deleted", 0) + getattr(
        gc_report, "blobs_deleted", 0
    )
    bytes_reclaimed = getattr(prune_report, "bytes_freed", 0) + getattr(
        gc_report, "bytes_freed", 0
    )
    if not dry_run:
        record_audit(
            request,
            AuditEvent.Action.STORAGE_MAINTENANCE,
            target="retention-prune",
            detail=(
                f"API v1 ({ctx['user_name']}) · versões={versions_pruned} · "
                f"snapshots={snapshots_removed} · bytes={bytes_reclaimed}"
            ),
        )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "dry_run": dry_run,
                "versions_pruned": versions_pruned,
                "snapshots_removed": snapshots_removed,
                "bytes_reclaimed": bytes_reclaimed,
            }
        )
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_v1_devices(request):
    if request.method == "GET":
        _ctx, err = _authorize_v1(request, READ_SCOPES)
        if err is not None:
            return err
        items = []
        for d in Device.objects.prefetch_related("api_tokens"):
            active_tokens = [t for t in d.api_tokens.all() if t.revoked_at is None]
            last_used = max(
                (t.last_used_at for t in active_tokens if t.last_used_at is not None),
                default=None,
            )
            items.append(
                {
                    "id": d.pk,
                    "name": d.name,
                    "slug": d.slug,
                    "notes": d.notes,
                    "webdav_username": d.webdav_username,
                    "active_tokens_count": len(active_tokens),
                    "last_token_used_at": last_used.isoformat() if last_used else None,
                    "created_at": d.created_at.isoformat(),
                }
            )
        return _no_store(JsonResponse({"ok": True, "devices": items}))

    ctx, err = _authorize_v1(request, ADMIN_SCOPES, require_admin=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    name = str(body.get("name") or "").strip()[:50]
    notes = str(body.get("notes") or "").strip()[:200]
    if not name:
        return _json_error("validation_error", "Informe o nome do dispositivo.", 400)
    if Device.objects.filter(name__iexact=name).exists():
        return _json_error("conflict", "Já existe um dispositivo com esse nome.", 409)
    device = Device.objects.create(name=name, notes=notes)
    record_audit(
        request,
        AuditEvent.Action.SETTINGS_CHANGE,
        target=f"device:{device.pk}",
        detail=f"API v1 ({ctx['user_name']}) criou dispositivo '{device.name}'",
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "device": {
                    "id": device.pk,
                    "name": device.name,
                    "slug": device.slug,
                    "notes": device.notes,
                    "webdav_username": device.webdav_username,
                    "created_at": device.created_at.isoformat(),
                },
            },
            status=201,
        )
    )


@csrf_exempt
@require_POST
def api_v1_device_revoke(request, device_id: int):
    ctx, err = _authorize_v1(request, ADMIN_SCOPES, require_admin=True)
    if err is not None:
        return err
    device = get_object_or_404(Device, pk=device_id)
    now = timezone.now()
    tokens_revoked = ApiToken.objects.filter(
        device=device, revoked_at__isnull=True
    ).update(revoked_at=now)
    webdav_username = (device.webdav_username or "").strip()
    webdav_removed = False
    if webdav_username:
        webdav_removed = bool(delete_htpasswd_user(webdav_username))
        device.webdav_username = ""
        device.save(update_fields=["webdav_username"])
    record_audit(
        request,
        AuditEvent.Action.DEVICE_PAIRING,
        target=f"device:{device.pk}",
        detail=(
            f"API v1 ({ctx['user_name']}) revogou dispositivo '{device.name}' "
            f"(tokens={tokens_revoked}, webdav_removed={webdav_removed})"
        ),
    )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "device_id": device.pk,
                "tokens_revoked": tokens_revoked,
                "webdav_removed": webdav_removed,
            }
        )
    )


@require_GET
def api_v1_tokens(request):
    _ctx, err = _authorize_v1(request, ADMIN_SCOPES, require_admin=True)
    if err is not None:
        return err
    items = [
        {
            "id": t.pk,
            "name": t.name,
            "prefix": t.prefix,
            "scopes": t.scope_list,
            "is_active": t.is_active,
            "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
            "revoked_at": t.revoked_at.isoformat() if t.revoked_at else None,
            "created_at": t.created_at.isoformat(),
        }
        for t in ApiToken.objects.all()
    ]
    return _no_store(JsonResponse({"ok": True, "tokens": items}))


@csrf_exempt
@require_POST
def api_v1_token_revoke(request, token_id: int):
    ctx, err = _authorize_v1(request, ADMIN_SCOPES, require_admin=True)
    if err is not None:
        return err
    token = get_object_or_404(ApiToken, pk=token_id)
    if token.revoked_at is None:
        token.revoked_at = timezone.now()
        token.save(update_fields=["revoked_at"])
        record_audit(
            request,
            AuditEvent.Action.API_TOKEN,
            target=f"token:{token.pk}",
            detail=f"API v1 ({ctx['user_name']}) revogou token '{token.name}' ({token.prefix}…)",
        )
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "token_id": token.pk,
                "is_active": token.is_active,
                "revoked_at": token.revoked_at.isoformat() if token.revoked_at else None,
            }
        )
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_v1_shared_settings(request):
    if request.method == "GET":
        _ctx, err = _authorize_v1(request, READ_SCOPES)
        if err is not None:
            return err
        return _no_store(JsonResponse({"ok": True, **_read_shared_settings_payload()}))

    ctx, err = _authorize_v1(request, ADMIN_SCOPES, require_admin=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    post_data: dict[str, str] = {}
    only_keys: set[str] = set()
    for field, setting_key in SHARED_SETTING_KEYS.items():
        if field in body and body[field] is not None:
            post_data[f"setting_{setting_key}"] = str(body[field])
            only_keys.add(setting_key)
    if not only_keys:
        return _json_error(
            "validation_error",
            "Nenhuma configuração compartilhada válida informada.",
            400,
        )
    changed, errors = save_runtime_settings(post_data, only_keys=only_keys)
    if errors:
        return _json_error("validation_error", "; ".join(errors), 400)
    if changed:
        record_audit(
            request,
            AuditEvent.Action.SETTINGS_CHANGE,
            target="shared-settings",
            detail=f"API v1 ({ctx['user_name']}) alterou {sorted(only_keys)}",
        )
    return _no_store(
        JsonResponse({"ok": True, "changed": changed, **_read_shared_settings_payload()})
    )


@require_GET
def api_v1_audit(request):
    _ctx, err = _authorize_v1(request, READ_SCOPES)
    if err is not None:
        return err
    events = [
        {
            "id": e.pk,
            "actor": e.actor_username or "sistema",
            "action": e.action,
            "action_label": e.get_action_display(),
            "target": e.target,
            "detail": e.detail,
            "created_at": e.created_at.isoformat(),
        }
        for e in AuditEvent.objects.all()[:50]
    ]
    return _no_store(JsonResponse({"ok": True, "events": events}))


def _serve_game_media(request, game_id: int, field_name: str):
    _ctx, err = _authorize_v1(request, READ_SCOPES)
    if err is not None:
        return err
    game = get_object_or_404(Game, pk=game_id)
    media_field = getattr(game, field_name, None)
    if not media_field:
        return _json_error("not_found", f"Mídia ({field_name}) não disponível para este jogo.", 404)
    try:
        media_path = Path(media_field.path)
    except ValueError:
        return _json_error("not_found", f"Mídia ({field_name}) não disponível para este jogo.", 404)
    if not media_path.is_file():
        return _json_error("not_found", f"Arquivo de {field_name} ausente no servidor.", 404)
    content_type, _ = mimetypes.guess_type(str(media_path))
    resp = FileResponse(
        media_path.open("rb"),
        content_type=content_type or "image/png",
    )
    resp["Cache-Control"] = "private, max-age=86400"
    return resp


@require_GET
def api_v1_game_cover(request, game_id: int):
    return _serve_game_media(request, game_id, "cover")


@require_GET
def api_v1_game_banner(request, game_id: int):
    return _serve_game_media(request, game_id, "banner")


def _fetch_game_media_sgdb(request, game_id: int, kind: str):
    _ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    data = _parse_json_body(request)
    if data is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    force = _parse_bool(data.get("force"), default=False)
    if not get_setting("STEAMGRIDDB_API_KEY", ""):
        return _json_error(
            "steamgriddb_not_configured",
            "Configure STEAMGRIDDB_API_KEY no servidor para buscar capas e banners.",
            400,
        )
    game = get_object_or_404(Game, pk=game_id)
    if kind == "cover":
        updated = fetch_cover_for_game(game, force=force)
    else:
        updated = fetch_banner_for_game(game, force=force)
    game.refresh_from_db()
    has_media = bool(getattr(game, kind, None))
    return _no_store(
        JsonResponse(
            {
                "ok": True,
                "game_id": game.pk,
                "kind": kind,
                "updated": bool(updated),
                "has_media": has_media,
            }
        )
    )


@csrf_exempt
@require_POST
def api_v1_game_fetch_cover(request, game_id: int):
    return _fetch_game_media_sgdb(request, game_id, "cover")


@csrf_exempt
@require_POST
def api_v1_game_fetch_banner(request, game_id: int):
    return _fetch_game_media_sgdb(request, game_id, "banner")


@csrf_exempt
@require_POST
def api_v1_version_delete(request, version_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    confirm_text = str(body.get("confirm_text") or "").strip().upper()
    if confirm_text != "CONFIRMAR":
        return _json_error(
            "confirmation_required",
            "Confirmação explícita necessária: envie confirm_text='CONFIRMAR'.",
            400,
        )
    if not settings.ALLOW_RESTORE:
        return _json_error(
            "restore_disabled",
            "Exclusão de saves está desativada no servidor (ALLOW_RESTORE=False).",
            403,
        )
    version = get_object_or_404(SaveVersion.objects.select_related("game"), pk=version_id)
    try:
        summary = delete_save_version_everywhere(version)
    except PermissionError as exc:
        return _json_error("restore_disabled", redact_sensitive_text(exc), 403)
    except ValueError as exc:
        return _json_error("validation_error", redact_sensitive_text(exc), 400)
    except Exception as exc:
        return _json_error(
            "delete_failed",
            f"Não foi possível apagar a versão: {redact_sensitive_text(exc)}",
            500,
        )
    record_audit(
        request,
        AuditEvent.Action.SAVE_DELETE,
        target=summary["deleted_relative_paths"][0] if summary["deleted_relative_paths"] else f"version:{version_id}",
        detail=(
            f"API v1 ({ctx['user_name']}) · Jogo: {summary['game_name']} · "
            f"versão #{version_id} · game_deleted={summary['game_deleted']} · "
            f"snapshots={summary['deleted_snapshots']}"
        ),
    )
    return _no_store(JsonResponse({"ok": True, **summary}))


@csrf_exempt
@require_POST
def api_v1_game_delete(request, game_id: int):
    ctx, err = _authorize_v1(request, WRITE_SCOPES, require_write=True)
    if err is not None:
        return err
    body = _parse_json_body(request)
    if body is None:
        return _json_error("invalid_json", "Corpo JSON inválido.", 400)
    confirm_text = str(body.get("confirm_text") or "").strip().upper()
    if confirm_text != "CONFIRMAR":
        return _json_error(
            "confirmation_required",
            "Confirmação explícita necessária: envie confirm_text='CONFIRMAR'.",
            400,
        )
    if not settings.ALLOW_RESTORE:
        return _json_error(
            "restore_disabled",
            "Exclusão de saves está desativada no servidor (ALLOW_RESTORE=False).",
            403,
        )
    game = get_object_or_404(Game, pk=game_id)
    try:
        summary = delete_game_saves_everywhere(game)
    except PermissionError as exc:
        return _json_error("restore_disabled", redact_sensitive_text(exc), 403)
    except ValueError as exc:
        return _json_error("validation_error", redact_sensitive_text(exc), 400)
    except Exception as exc:
        return _json_error(
            "delete_failed",
            f"Não foi possível apagar os saves do jogo: {redact_sensitive_text(exc)}",
            500,
        )
    record_audit(
        request,
        AuditEvent.Action.SAVE_DELETE,
        target=f"game:{summary['game_id']}",
        detail=(
            f"API v1 ({ctx['user_name']}) · Jogo removido: {summary['game_name']} · "
            f"versões={len(summary['deleted_version_ids'])} · "
            f"ativos={len(summary['deleted_active_files'])} · "
            f"snapshots={summary['deleted_snapshots']}"
        ),
    )
    return _no_store(JsonResponse({"ok": True, **summary}))
