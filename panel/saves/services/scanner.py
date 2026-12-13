from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone as dt_timezone
import fcntl
import logging
import os
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from saves.models import Conflict, Device, Game, SaveVersion, ScanRun, TrackedFile
from saves.services.archive import compute_sha256, store_snapshot
from saves.services.parser import ParsedSavePath, parse_save_path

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


def _get_or_create_game(parsed: ParsedSavePath) -> Game:
    # Se o caminho não trouxe o core (ex: state solto na raiz), tenta reaproveitar
    # um jogo já indexado com a mesma canonical_key e plataforma específica.
    if parsed.platform == "RetroArch":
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
    return game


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

    window = timedelta(minutes=settings.CONFLICT_WINDOW_MINUTES)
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


def _scan_saves_locked(
    *,
    root: Path | None = None,
    full: bool = False,
) -> ScanRun:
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

    tracked_map: dict[str, TrackedFile] = {
        tf.relative_path: tf for tf in TrackedFile.objects.all()
    }
    seen_paths: set[str] = set()
    files_seen = 0
    files_skipped = 0
    new_versions = 0
    conflicts_opened = 0

    try:
        for dirpath, dirnames, filenames in os.walk(saves_root):
            # Ignora pastas ocultas (.git, .stfolder, etc.)
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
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

                sha256 = compute_sha256(full_path)
                modified_at = datetime.fromtimestamp(
                    stat.st_mtime, tz=dt_timezone.utc
                )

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
                        if not latest.archived_path:
                            latest.archived_path = store_snapshot(full_path, sha256)
                            latest.save(update_fields=["archived_path"])
                        continue

                    archived_rel = store_snapshot(full_path, sha256)
                    game = _get_or_create_game(parsed)
                    device = _get_or_create_device(parsed.device_hint)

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
                    )
                    new_versions += 1
                    conflicts_opened += _detect_conflicts_for_version(version, parsed)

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
        logger.exception("Erro ao varrer saves em %s", saves_root)
        run.status = ScanRun.Status.ERROR
        run.error_message = str(exc)
    finally:
        run.files_seen = files_seen
        run.files_skipped = files_skipped
        run.new_versions = new_versions
        run.conflicts_opened = conflicts_opened
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "files_seen",
                "files_skipped",
                "new_versions",
                "conflicts_opened",
                "error_message",
                "finished_at",
            ]
        )

    return run
