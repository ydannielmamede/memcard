from __future__ import annotations

import fcntl
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from saves.models import (
    Conflict,
    Device,
    Game,
    GameAlias,
    SaveVersion,
    ScanRun,
    TrackedFile,
)
from saves.services.archive import SnapshotChangedError, compute_sha256, store_snapshot
from saves.services.integrity import check_save_file_integrity
from saves.services.parser import (
    LUDUSAVI_HIDDEN_DIRS,
    ParsedSavePath,
    get_custom_ignore_patterns,
    is_ignored_file,
    make_canonical_key,
    parse_save_path,
    use_cached_ignore_patterns,
)
from saves.services.redaction import redact_sensitive_text
from saves.services.runtime_settings import get_setting
from saves.services.serials import (
    extract_switch_title_id_from_zip,
    resolve_serial_title,
)
from saves.services.webdav_audit import load_webdav_device_hints

logger = logging.getLogger(__name__)

NON_CONFLICT_EXTENSIONS: set[str] = {
    ".rtc",
}
MTIME_REGRESSION_TOLERANCE = timedelta(seconds=1)


class ScanAlreadyRunningError(RuntimeError):
    """Levantada quando já existe outra varredura segurando o lock."""


def _get_lock_path() -> Path:
    lock_path = Path(settings.SCAN_LOCK_FILE)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    return lock_path


@contextmanager
def acquire_scan_lock(*, blocking: bool = False):
    """Adquire lock exclusivo cross-processo/container (fcntl.flock) em SCAN_LOCK_FILE."""
    lock_path = _get_lock_path()
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        try:
            fcntl.flock(fd, flags)
        except BlockingIOError as exc:
            raise ScanAlreadyRunningError(
                "Já existe uma varredura em andamento."
            ) from exc
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass
        yield lock_path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def is_scan_locked() -> bool:
    """Retorna True se outro processo/thread estiver segurando o lock de varredura."""
    try:
        with acquire_scan_lock(blocking=False):
            return False
    except ScanAlreadyRunningError:
        return True


def _get_or_create_device(device_hint: str) -> Device | None:
    if not device_hint:
        return None
    device, _ = Device.objects.get_or_create(name=device_hint)
    return device


def _get_or_create_game(
    parsed: ParsedSavePath,
    *,
    switch_title_id: str | None = None,
) -> Game:
    # 0. Para jogos de Switch (JKSV), casa primeiro pelo Title ID extraído do `.nx_save_meta.bin`
    # mesmo que o usuário/JKSV tenha renomeado a pasta do jogo!
    tid_key = make_canonical_key(switch_title_id) if switch_title_id else ""
    if tid_key:
        tid_alias = (
            GameAlias.objects.select_related("game")
            .filter(canonical_key=tid_key, platform=parsed.platform)
            .first()
        )
        if tid_alias:
            # Garante que o novo nome da pasta também fique registrado como alias
            if parsed.canonical_key != tid_alias.game.canonical_key:
                GameAlias.objects.get_or_create(
                    canonical_key=parsed.canonical_key,
                    platform=parsed.platform,
                    defaults={"game": tid_alias.game},
                )
            return tid_alias.game

    # 1. Respeita aliases criados ao renomear ou mesclar jogos no painel
    alias = (
        GameAlias.objects.select_related("game")
        .filter(canonical_key=parsed.canonical_key, platform=parsed.platform)
        .first()
    )
    if alias:
        if tid_key:
            GameAlias.objects.get_or_create(
                canonical_key=tid_key,
                platform=parsed.platform,
                defaults={"game": alias.game},
            )
        return alias.game

    # 2. Se o caminho não trouxe o core (ex: state solto na raiz), tenta reaproveitar
    # um jogo/alias já indexado com a mesma canonical_key e plataforma específica.
    if parsed.platform == "RetroArch":
        alias_any = (
            GameAlias.objects.select_related("game")
            .filter(canonical_key=parsed.canonical_key)
            .exclude(platform="RetroArch")
            .first()
        )
        if alias_any:
            return alias_any.game
        existing = (
            Game.objects.filter(canonical_key=parsed.canonical_key)
            .exclude(platform="RetroArch")
            .first()
        )
        if existing:
            return existing

    game, created = Game.objects.get_or_create(
        canonical_key=parsed.canonical_key,
        platform=parsed.platform,
        defaults={
            "name": parsed.game_name,
            "core": parsed.core,
        },
    )
    if not created and not game.core and parsed.core:
        game.core = parsed.core
        game.save(update_fields=["core", "updated_at"])
    if tid_key:
        GameAlias.objects.get_or_create(
            canonical_key=tid_key,
            platform=parsed.platform,
            defaults={"game": game},
        )
    return game


def rename_game(
    game: Game,
    new_name: str,
    *,
    reset_cover_check: bool = True,
) -> Game:
    """Renomeia um jogo preservando o canonical_key antigo em GameAlias."""
    cleaned = new_name.strip()
    if not cleaned:
        raise ValueError("O nome do jogo não pode ficar vazio.")

    new_key = make_canonical_key(cleaned)
    with transaction.atomic():
        old_key = game.canonical_key
        if old_key != new_key:
            GameAlias.objects.update_or_create(
                canonical_key=old_key,
                platform=game.platform,
                defaults={"game": game},
            )
            # Só troca canonical_key se não colidir com outro jogo da mesma plataforma
            collision = (
                Game.objects.filter(canonical_key=new_key, platform=game.platform)
                .exclude(pk=game.pk)
                .exists()
            )
            if not collision:
                game.canonical_key = new_key

        game.name = cleaned
        update_fields = ["name", "canonical_key", "updated_at"]
        if reset_cover_check and not game.cover:
            game.cover_checked_at = None
            update_fields.append("cover_checked_at")
        game.save(update_fields=update_fields)
    return game


def merge_games(source: Game, target: Game) -> dict[str, int]:
    """Mescla `source` dentro de `target`, preservando versões, conflitos e aliases."""
    if source.pk == target.pk:
        raise ValueError("Selecione um jogo diferente para mesclar.")

    with transaction.atomic():
        versions_moved = source.versions.update(game=target)
        conflicts_moved = source.conflicts.update(game=target)
        aliases_moved = source.aliases.update(game=target)

        GameAlias.objects.update_or_create(
            canonical_key=source.canonical_key,
            platform=source.platform,
            defaults={"game": target},
        )

        if not target.cover and source.cover:
            target.cover = source.cover
            target.cover_source_id = source.cover_source_id
            target.cover_checked_at = source.cover_checked_at
            target.save(
                update_fields=[
                    "cover",
                    "cover_source_id",
                    "cover_checked_at",
                    "updated_at",
                ]
            )
        if not target.core and source.core:
            target.core = source.core
            target.save(update_fields=["core", "updated_at"])

        source.delete()

    return {
        "versions_moved": versions_moved,
        "conflicts_moved": conflicts_moved,
        "aliases_moved": aliases_moved,
    }


def cleanup_ignored_records(
    *, patterns: list[str] | tuple[str, ...] | None = None
) -> dict[str, int]:
    """Remove do banco versões, conflitos, rastreados e jogos órfãos que agora são ignorados."""
    ignore_patterns = (
        list(patterns) if patterns is not None else get_custom_ignore_patterns()
    )
    affected_game_ids: set[int] = set()
    conflicts_deleted = 0
    versions_deleted = 0
    tracked_deleted = 0
    games_deleted = 0

    with transaction.atomic():
        conflict_ids: list[int] = []
        for conflict in Conflict.objects.all().only("id", "game_id", "relative_path"):
            if is_ignored_file(conflict.relative_path, extra_patterns=ignore_patterns):
                conflict_ids.append(conflict.id)
                affected_game_ids.add(conflict.game_id)
        if conflict_ids:
            conflicts_deleted, _ = Conflict.objects.filter(id__in=conflict_ids).delete()

        ignored_version_games: dict[int, int] = {}
        for version in SaveVersion.objects.all().only(
            "id", "game_id", "relative_path", "origin_path"
        ):
            if is_ignored_file(version.relative_path, extra_patterns=ignore_patterns) or (
                version.origin_path
                and is_ignored_file(version.origin_path, extra_patterns=ignore_patterns)
            ):
                ignored_version_games[version.id] = version.game_id

        protected_version_ids = set(
            Conflict.objects.exclude(id__in=conflict_ids)
            .filter(versions__id__in=ignored_version_games)
            .values_list("versions__id", flat=True)
        )
        version_ids = [
            version_id
            for version_id in ignored_version_games
            if version_id not in protected_version_ids
        ]
        if version_ids:
            affected_game_ids.update(
                ignored_version_games[version_id] for version_id in version_ids
            )
            versions_deleted, _ = SaveVersion.objects.filter(id__in=version_ids).delete()

        tracked_ids = [
            tf.id
            for tf in TrackedFile.objects.all().only("id", "relative_path")
            if is_ignored_file(tf.relative_path, extra_patterns=ignore_patterns)
        ]
        if tracked_ids:
            tracked_deleted, _ = TrackedFile.objects.filter(id__in=tracked_ids).delete()

        for game_id in affected_game_ids:
            if (
                not SaveVersion.objects.filter(game_id=game_id).exists()
                and not Conflict.objects.filter(game_id=game_id).exists()
            ):
                deleted, _ = Game.objects.filter(id=game_id).delete()
                if deleted:
                    games_deleted += 1

    return {
        "conflicts_deleted": conflicts_deleted,
        "versions_deleted": versions_deleted,
        "tracked_deleted": tracked_deleted,
        "games_deleted": games_deleted,
    }


def reprocess_serial_games() -> dict[str, int]:
    """Renomeia ou mescla jogos existentes cujo nome contém um serial conhecido (PS2/PS1/PSP/Switch)."""
    renamed = 0
    merged = 0
    for game in list(Game.objects.all().order_by("id")):
        if not Game.objects.filter(pk=game.pk).exists():
            continue
        _, title = resolve_serial_title(game.name)
        if not title or title == game.name:
            continue
        target_key = make_canonical_key(title)
        existing = (
            Game.objects.filter(canonical_key=target_key, platform=game.platform)
            .exclude(pk=game.pk)
            .first()
        )
        if existing:
            merge_games(game, existing)
            merged += 1
        else:
            rename_game(game, title)
            renamed += 1
    return {"renamed": renamed, "merged": merged}


def _is_conflict_eligible(parsed: ParsedSavePath) -> bool:
    """Política por tipo de arquivo (Fase 8f):
    - Save states, JKSV, PC (Ludusavi) e arquivos auxiliares (.rtc) ficam fora dos alertas.
    - Saves de bateria, memory cards e standalone entram nos alertas.
    """
    if parsed.is_state_like:
        return False
    if parsed.kind in {
        SaveVersion.Kind.STATE,
        SaveVersion.Kind.JKSV,
        SaveVersion.Kind.PC,
    }:
        return False
    target_path = parsed.origin_path or parsed.relative_path
    if PurePosixPath(target_path).suffix.lower() in NON_CONFLICT_EXTENSIONS:
        return False
    return True


def _open_or_update_conflict(
    *,
    game: Game,
    target_path: str,
    reason: str,
    candidate_versions: list[SaveVersion],
) -> tuple[Conflict, bool]:
    existing = Conflict.objects.filter(
        relative_path=target_path, resolved_at__isnull=True
    ).first()
    if existing:
        existing.versions.add(*candidate_versions)
        return existing, False

    conflict = Conflict.objects.create(
        game=game,
        relative_path=target_path,
        reason=reason,
    )
    conflict.versions.add(*candidate_versions)
    return conflict, True


def _detect_conflicts_for_version(
    version: SaveVersion, parsed: ParsedSavePath
) -> int:
    if not _is_conflict_eligible(parsed):
        return 0

    window = timedelta(minutes=int(get_setting("CONFLICT_WINDOW_MINUTES", 30)))
    opened = 0

    # Caso 1: Arquivo de conflito de sincronização (.sync-conflict-...)
    if parsed.is_sync_conflict and version.origin_path:
        active = (
            SaveVersion.objects.filter(
                relative_path=version.origin_path, is_deleted_copy=False
            )
            .order_by("-detected_at", "-id")
            .first()
        )
        if active and active.sha256 != version.sha256:
            _, created = _open_or_update_conflict(
                game=version.game,
                target_path=version.origin_path,
                reason=Conflict.Reason.SYNC_CONFLICT,
                candidate_versions=[active, version],
            )
            if created:
                opened += 1
        return opened

    # Caso 2: Cópia preservada em deleted/
    if parsed.is_deleted_copy and version.origin_path:
        active = (
            SaveVersion.objects.filter(
                relative_path=version.origin_path, is_deleted_copy=False
            )
            .order_by("-detected_at", "-id")
            .first()
        )
        if active and active.sha256 != version.sha256:
            mod_gap = abs(active.modified_at - version.modified_at)
            det_gap = abs(active.detected_at - version.detected_at)
            if mod_gap <= window or det_gap <= window:
                _, created = _open_or_update_conflict(
                    game=version.game,
                    target_path=version.origin_path,
                    reason=Conflict.Reason.DELETED_COPY,
                    candidate_versions=[active, version],
                )
                if created:
                    opened += 1
        return opened

    # Caso 3: Save ativo sobrescrito por versão divergente suspeita
    # - Sobrescrita por arquivo com mtime mais antigo que a versão ativa anterior
    # - Ou dois dispositivos distintos conhecidos enviando hashes diferentes dentro da janela
    # Syncs normais em sequência no mesmo aparelho (ou WebDAV sem device) não abrem conflito.
    previous_active = (
        SaveVersion.objects.filter(
            relative_path=version.relative_path,
            is_deleted_copy=False,
        )
        .exclude(pk=version.pk)
        .order_by("-detected_at", "-id")
        .first()
    )
    if previous_active and previous_active.sha256 != version.sha256:
        if previous_active.modified_at - version.modified_at > MTIME_REGRESSION_TOLERANCE:
            _, created = _open_or_update_conflict(
                game=version.game,
                target_path=version.relative_path,
                reason=Conflict.Reason.OLDER_OVERWRITE,
                candidate_versions=[previous_active, version],
            )
            if created:
                opened += 1
        elif (
            version.device_id is not None
            and previous_active.device_id is not None
            and version.device_id != previous_active.device_id
            and abs(version.modified_at - previous_active.modified_at) <= window
        ):
            _, created = _open_or_update_conflict(
                game=version.game,
                target_path=version.relative_path,
                reason=Conflict.Reason.TWO_HASHES,
                candidate_versions=[previous_active, version],
            )
            if created:
                opened += 1

    # Caso 4: Já existia um .sync-conflict- ou deleted/ ainda não resolvido esperando o arquivo ativo chegar
    pending_copies = (
        SaveVersion.objects.filter(
            origin_path=version.relative_path,
            is_deleted_copy=True,
        )
        .exclude(sha256=version.sha256)
        .exclude(conflicts__resolved_at__isnull=False)
        .order_by("-modified_at")[:5]
    )
    for copy_ver in pending_copies:
        is_sync = ".sync-conflict-" in copy_ver.relative_path.lower()
        mod_gap = abs(version.modified_at - copy_ver.modified_at)
        det_gap = abs(version.detected_at - copy_ver.detected_at)
        if is_sync or mod_gap <= window or det_gap <= window:
            reason = (
                Conflict.Reason.SYNC_CONFLICT
                if is_sync
                else Conflict.Reason.DELETED_COPY
            )
            _, created = _open_or_update_conflict(
                game=version.game,
                target_path=version.relative_path,
                reason=reason,
                candidate_versions=[version, copy_ver],
            )
            if created:
                opened += 1

    return opened


def publish_uploaded_save(
    game: Game, target_rel: str, data: bytes, *, base_sha256: str | None = None,
) -> tuple[str, bool]:
    """Serialize the comparison, replacement and indexing for cooperating HTTP writers."""
    from .archive import UploadBaseChanged, write_uploaded_bytes

    with acquire_scan_lock(blocking=True):
        try:
            path, digest, replay = write_uploaded_bytes(game, target_rel, data, base_sha256=base_sha256)
        except SnapshotChangedError as exc:
            raise UploadBaseChanged(None) from exc
        rel = path.relative_to(Path(settings.SAVES_ROOT).resolve()).as_posix()
        if not replay or not TrackedFile.objects.filter(
            relative_path=rel, last_sha256=digest, missing=False,
        ).exists():
            _scan_saves_locked()
        if base_sha256 is not None:
            active = compute_sha256(path) if path.is_file() else None
            if active != digest:
                raise UploadBaseChanged(active)
            if not TrackedFile.objects.filter(relative_path=rel, last_sha256=digest, missing=False).exists():
                raise OSError("Não foi possível confirmar a revisão no índice.")
        return digest, replay


def scan_saves(
    root: Path | None = None,
    *,
    full: bool = False,
    wait_for_lock: bool = False,
    skip_if_locked: bool = False,
) -> ScanRun | None:
    """Varre SAVES_ROOT, calcula SHA-256 apenas de arquivos novos/alterados e detecta conflitos.

    Usa lock exclusivo cross-processo (fcntl.flock) para impedir execuções paralelas
    entre o container memcard-scanner e os workers do memcard-panel.
    """
    try:
        with acquire_scan_lock(blocking=wait_for_lock):
            return _scan_saves_locked(root=root, full=full)
    except ScanAlreadyRunningError:
        if skip_if_locked:
            logger.info("Varredura ignorada: já existe outra execução em andamento.")
            return None
        raise


def _ingest_switch_sync_conflicts(saves_root: Path) -> int:
    """Lê divergências publicadas pelo agente em `/jksv/.memcard-conflicts/*.json` e abre Conflicts no painel."""
    import json

    conflicts_dir = saves_root / "jksv" / ".memcard-conflicts"
    if not conflicts_dir.is_dir():
        return 0

    opened = 0
    for entry in sorted(conflicts_dir.glob("*.json")):
        if entry.name.endswith(".resolved.json"):
            continue
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue

        jksv_folder = str(data.get("jksv_folder") or "").strip().strip("/")
        remote_zip = str(data.get("remote_zip") or "").strip()
        pc_conflict_zip = str(data.get("pc_conflict_zip") or "").strip()
        hostname = str(data.get("hostname") or data.get("device_id") or "PC").strip()
        if not jksv_folder:
            continue

        target_rel = f"jksv/{jksv_folder}/{remote_zip}" if remote_zip else f"jksv/{jksv_folder}"
        remote_ver = (
            SaveVersion.objects.filter(relative_path=target_rel)
            .order_by("-modified_at", "-id")
            .first()
        )
        if remote_ver is None:
            remote_ver = (
                SaveVersion.objects.filter(
                    relative_path__startswith=f"jksv/{jksv_folder}/",
                    kind=SaveVersion.Kind.JKSV,
                )
                .order_by("-modified_at", "-id")
                .first()
            )
        if remote_ver is None:
            continue

        candidates: list[SaveVersion] = [remote_ver]
        if pc_conflict_zip:
            pc_path = conflicts_dir / Path(pc_conflict_zip).name
            if pc_path.is_file():
                pc_sha = compute_sha256(pc_path)
                pc_rel = f"jksv/.memcard-conflicts/{pc_path.name}"
                pc_ver = (
                    SaveVersion.objects.filter(relative_path=pc_rel, sha256=pc_sha)
                    .order_by("-id")
                    .first()
                )
                if pc_ver is None:
                    stat = pc_path.stat()
                    pc_ver = SaveVersion.objects.create(
                        game=remote_ver.game,
                        device=_get_or_create_device(hostname),
                        relative_path=pc_rel,
                        origin_path=target_rel,
                        sha256=pc_sha,
                        size=stat.st_size,
                        modified_at=datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc),
                        kind=SaveVersion.Kind.PC,
                        is_deleted_copy=True,
                        archived_path=store_snapshot(pc_path, pc_sha),
                    )
                candidates.append(pc_ver)

        if len(candidates) >= 1:
            _, created = _open_or_update_conflict(
                game=remote_ver.game,
                target_path=target_rel,
                reason=Conflict.Reason.SWITCH_CONFLICT,
                candidate_versions=candidates,
            )
            if created:
                opened += 1
    return opened


def _ingest_pc_sync_conflicts(saves_root: Path) -> int:
    """Lê divergências publicadas pelo memcard-pc-sync em `/pc/.memcard-conflicts/*.json` e abre Conflicts."""
    import json

    conflicts_dir = saves_root / "pc" / ".memcard-conflicts"
    if not conflicts_dir.is_dir():
        return 0

    opened = 0
    for entry in sorted(conflicts_dir.glob("*.json")):
        if entry.name.endswith(".resolved.json"):
            continue
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        if not str(data.get("remote_hash") or "").strip():
            continue

        pc_folder = str(data.get("pc_folder") or data.get("game") or "").strip().strip("/")
        pc_conflict_zip = str(data.get("pc_conflict_zip") or "").strip()
        hostname = str(data.get("hostname") or data.get("device_id") or "PC").strip()
        if not pc_folder:
            continue

        target_rel = f"pc/{pc_folder}"
        resolved_path = conflicts_dir / f"{entry.stem}.resolved.json"
        if resolved_path.is_file():
            try:
                resolution = json.loads(resolved_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                resolution = None
            if isinstance(resolution, dict):
                chosen_side = str(resolution.get("chosen_side") or "").strip().lower()
                resolved_at_raw = str(resolution.get("resolved_at") or "").strip()
                if chosen_side in {"remote", "local"} and resolved_at_raw:
                    try:
                        resolved_at = datetime.fromisoformat(
                            resolved_at_raw.replace("Z", "+00:00")
                        )
                        if resolved_at.tzinfo is None:
                            resolved_at = resolved_at.replace(tzinfo=dt_timezone.utc)
                    except ValueError:
                        resolved_at = None

                    conflict = Conflict.objects.filter(
                        relative_path=target_rel,
                        resolved_at__isnull=True,
                    ).first()
                    if conflict is not None:
                        if chosen_side == "local" and pc_conflict_zip:
                            chosen_version = conflict.versions.filter(
                                relative_path=(
                                    f"pc/.memcard-conflicts/{Path(pc_conflict_zip).name}"
                                )
                            ).order_by("-id").first()
                        else:
                            chosen_version = conflict.versions.filter(
                                is_deleted_copy=False
                            ).order_by("-modified_at", "-id").first()
                        if chosen_version is not None and resolved_at is not None:
                            conflict.chosen = chosen_version
                            conflict.resolved_at = resolved_at
                            conflict.resolution_note = (
                                "Resolução automática: save local e remoto convergiram."
                                if resolution.get("resolution_reason") == "converged"
                                else "Resolução aplicada pela diretiva do agente MemCard."
                            )
                            conflict.save(
                                update_fields=[
                                    "chosen",
                                    "resolved_at",
                                    "resolution_note",
                                ]
                            )
                    continue

        remote_ver = (
            SaveVersion.objects.filter(
                relative_path__istartswith=f"pc/{pc_folder}/",
                kind=SaveVersion.Kind.PC,
            )
            .order_by("-modified_at", "-id")
            .first()
        )
        if remote_ver is None:
            continue

        candidates: list[SaveVersion] = [remote_ver]
        if pc_conflict_zip:
            pc_path = conflicts_dir / Path(pc_conflict_zip).name
            if pc_path.is_file():
                pc_sha = compute_sha256(pc_path)
                pc_rel = f"pc/.memcard-conflicts/{pc_path.name}"
                pc_ver = (
                    SaveVersion.objects.filter(relative_path=pc_rel, sha256=pc_sha)
                    .order_by("-id")
                    .first()
                )
                if pc_ver is None:
                    stat = pc_path.stat()
                    pc_ver = SaveVersion.objects.create(
                        game=remote_ver.game,
                        device=_get_or_create_device(hostname),
                        relative_path=pc_rel,
                        origin_path=target_rel,
                        sha256=pc_sha,
                        size=stat.st_size,
                        modified_at=datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc),
                        kind=SaveVersion.Kind.PC,
                        is_deleted_copy=True,
                        archived_path=store_snapshot(pc_path, pc_sha),
                    )
                candidates.append(pc_ver)

        existing = Conflict.objects.filter(
            relative_path=target_rel,
            resolved_at__isnull=True,
        ).first()
        if existing and existing.versions.filter(
            is_deleted_copy=False
        ).exists() and existing.versions.filter(
            relative_path__startswith="pc/.memcard-conflicts/"
        ).exists():
            continue

        if candidates:
            _, created = _open_or_update_conflict(
                game=remote_ver.game,
                target_path=target_rel,
                reason=Conflict.Reason.PC_CONFLICT,
                candidate_versions=candidates,
            )
            if created:
                opened += 1
    return opened


def _scan_saves_locked(
    *,
    root: Path | None = None,
    full: bool = False,
) -> ScanRun:
    scan_started = time.monotonic()
    saves_root = (root or Path(settings.SAVES_ROOT)).resolve()
    now = timezone.now()
    # Como temos o lock exclusivo, qualquer ScanRun preso em RUNNING foi interrompido antes
    ScanRun.objects.filter(status=ScanRun.Status.RUNNING).update(
        status=ScanRun.Status.ERROR,
        error_message="Varredura interrompida antes de finalizar.",
        finished_at=now,
    )
    run = ScanRun.objects.create(status=ScanRun.Status.RUNNING)

    if not saves_root.exists():
        run.status = ScanRun.Status.ERROR
        run.error_message = f"Diretório de saves não encontrado: {saves_root}"
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "error_message", "finished_at"])
        return run

    extra_ignore_patterns = get_custom_ignore_patterns()
    webdav_device_hints = load_webdav_device_hints()
    seen_paths: set[str] = set()
    files_seen = 0
    files_hashed = 0
    files_skipped = 0
    files_ignored = 0
    bytes_processed = 0
    new_versions = 0
    conflicts_opened = 0

    def _archive_state_screenshot(state_path: Path, is_state_like: bool) -> str:
        if not is_state_like:
            return ""
        sidecar = Path(f"{state_path}.png")
        try:
            if not sidecar.is_file() or sidecar.stat().st_size == 0:
                return ""
            png_sha = compute_sha256(sidecar)
            return store_snapshot(sidecar, png_sha)
        except OSError:
            return ""

    try:
        tracked_map: dict[str, TrackedFile] = {
            tf.relative_path: tf for tf in TrackedFile.objects.all()
        }

        with use_cached_ignore_patterns(extra_ignore_patterns):
            for dirpath, dirnames, filenames in os.walk(saves_root):
                # Ignora pastas ocultas (.git, .stfolder, etc.)
                relative_dir = Path(dirpath).relative_to(saves_root).parts
                inside_pc_game = (
                    len(relative_dir) >= 2
                    and relative_dir[0].lower() == "pc"
                    and not relative_dir[1].startswith(".")
                )
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if not d.startswith(".")
                    or (inside_pc_game and d.lower() in LUDUSAVI_HIDDEN_DIRS)
                )
                for fname in sorted(filenames):
                    full_path = Path(dirpath) / fname
                    if full_path.is_symlink():
                        try:
                            resolved = full_path.resolve(strict=True)
                            resolved.relative_to(saves_root)
                        except (OSError, ValueError):
                            continue

                    rel_posix = full_path.relative_to(saves_root).as_posix()
                    parsed = parse_save_path(rel_posix)
                    if parsed is None:
                        files_ignored += 1
                        continue

                    try:
                        stat = full_path.stat()
                    except OSError:
                        continue

                    if stat.st_size == 0:
                        continue

                    files_seen += 1
                    seen_paths.add(rel_posix)

                    tracked = tracked_map.get(rel_posix)
                    if (
                        not full
                        and tracked is not None
                        and not tracked.missing
                        and tracked.size == stat.st_size
                        and tracked.mtime_ns == stat.st_mtime_ns
                    ):
                        files_skipped += 1
                        continue

                    try:
                        sha256 = compute_sha256(full_path)
                    except OSError:
                        continue
                    files_hashed += 1
                    bytes_processed += stat.st_size
                    modified_at = datetime.fromtimestamp(
                        stat.st_mtime, tz=dt_timezone.utc
                    )

                    # Archive before advancing the incremental index. If another writer
                    # won the race, leave the old index intact for the next pass.
                    try:
                        archived_rel = store_snapshot(full_path, sha256)
                        after = full_path.stat()
                    except (SnapshotChangedError, FileNotFoundError):
                        files_skipped += 1
                        continue
                    if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != (
                        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns
                    ):
                        files_skipped += 1
                        continue

                    with transaction.atomic():
                        if tracked is None:
                            tracked = TrackedFile.objects.create(
                                relative_path=rel_posix,
                                size=stat.st_size,
                                mtime_ns=stat.st_mtime_ns,
                                last_sha256=sha256,
                                missing=False,
                            )
                            tracked_map[rel_posix] = tracked
                        else:
                            tracked.size = stat.st_size
                            tracked.mtime_ns = stat.st_mtime_ns
                            tracked.last_sha256 = sha256
                            tracked.missing = False
                            tracked.save(
                                update_fields=[
                                    "size",
                                    "mtime_ns",
                                    "last_sha256",
                                    "missing",
                                    "last_seen_at",
                                ]
                            )

                        latest = (
                            SaveVersion.objects.filter(relative_path=rel_posix)
                            .order_by("-detected_at", "-id")
                            .first()
                        )

                        # Só cria nova versão se o hash for inédito em relação à última versão desse caminho
                        if latest is not None and latest.sha256 == sha256:
                            changed_fields: list[str] = []
                            if not latest.archived_path:
                                latest.archived_path = archived_rel
                                changed_fields.append("archived_path")
                            if parsed.is_state_like and not latest.screenshot_path:
                                shot_rel = _archive_state_screenshot(
                                    full_path, parsed.is_state_like
                                )
                                if shot_rel:
                                    latest.screenshot_path = shot_rel
                                    changed_fields.append("screenshot_path")
                            if changed_fields:
                                latest.save(update_fields=changed_fields)
                            continue

                        screenshot_rel = _archive_state_screenshot(
                            full_path, parsed.is_state_like
                        )
                        switch_tid = (
                            extract_switch_title_id_from_zip(full_path)
                            if parsed.kind == SaveVersion.Kind.JKSV
                            and full_path.suffix.lower() == ".zip"
                            else None
                        )
                        game = _get_or_create_game(parsed, switch_title_id=switch_tid)
                        device_hint = parsed.device_hint or webdav_device_hints.get(
                            rel_posix, ""
                        )
                        device = _get_or_create_device(device_hint)
                        integrity = check_save_file_integrity(
                            full_path,
                            previous_size=latest.size if latest is not None else None,
                        )

                        version = SaveVersion.objects.create(
                            game=game,
                            device=device,
                            relative_path=rel_posix,
                            origin_path=parsed.origin_path,
                            sha256=sha256,
                            size=stat.st_size,
                            modified_at=modified_at,
                            kind=parsed.kind,
                            is_deleted_copy=parsed.is_deleted_copy,
                            archived_path=archived_rel,
                            screenshot_path=screenshot_rel,
                            integrity_status=integrity.status,
                            integrity_detail=integrity.detail[:300],
                        )
                        new_versions += 1
                        conflicts_opened += _detect_conflicts_for_version(
                            version, parsed
                        )

        # Integra conflitos reportados pelo switch-pc-sync (/jksv/.memcard-conflicts/*.json)
        # e pelo memcard-pc-sync (/pc/.memcard-conflicts/*.json)
        conflicts_opened += _ingest_switch_sync_conflicts(saves_root)
        conflicts_opened += _ingest_pc_sync_conflicts(saves_root)

        cleanup_summary = cleanup_ignored_records(
            patterns=extra_ignore_patterns
        )
        if any(cleanup_summary.values()):
            logger.info(
                "Registros ignorados removidos após a varredura: %s",
                cleanup_summary,
            )

        # Marca arquivos que sumiram do disco (mantendo todo o histórico de SaveVersion)
        missing_paths = [
            rel
            for rel, tf in tracked_map.items()
            if rel not in seen_paths and not tf.missing
        ]
        if missing_paths:
            TrackedFile.objects.filter(relative_path__in=missing_paths).update(
                missing=True
            )

        run.status = ScanRun.Status.OK
    except Exception as exc:
        safe_error = redact_sensitive_text(exc)
        logger.error(
            "Save scan failed.",
            extra={
                "event": "scan.failed",
                "scan_run_id": run.pk,
                "status": ScanRun.Status.ERROR,
            },
        )
        run.status = ScanRun.Status.ERROR
        run.error_message = safe_error
    finally:
        run.files_seen = files_seen
        run.files_hashed = files_hashed
        run.files_skipped = files_skipped
        run.files_ignored = files_ignored
        run.bytes_processed = bytes_processed
        run.new_versions = new_versions
        run.conflicts_opened = conflicts_opened
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "files_seen",
                "files_hashed",
                "files_skipped",
                "files_ignored",
                "bytes_processed",
                "new_versions",
                "conflicts_opened",
                "error_message",
                "finished_at",
            ]
        )
        logger.log(
            logging.INFO if run.status == ScanRun.Status.OK else logging.WARNING,
            "Save scan finished.",
            extra={
                "event": "scan.finished",
                "scan_run_id": run.pk,
                "status": run.status,
                "duration_seconds": round(time.monotonic() - scan_started, 3),
                "files_seen": files_seen,
                "files_hashed": files_hashed,
                "files_skipped": files_skipped,
                "files_ignored": files_ignored,
                "bytes_processed": bytes_processed,
                "new_versions": new_versions,
                "conflicts_opened": conflicts_opened,
            },
        )

    from saves.services.storage import invalidate_storage_summary_cache

    invalidate_storage_summary_cache()
    return run
