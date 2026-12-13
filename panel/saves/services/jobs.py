from __future__ import annotations

import logging
import threading

from django.db import connections

from saves.models import Game
from saves.services.covers import fetch_cover_for_game, fetch_missing_covers
from saves.services.notifications import check_stale_sync_alert, notify_open_conflicts
from saves.services.retention import prune_old_versions
from saves.services.runtime_settings import get_setting
from saves.services.scanner import is_scan_locked, scan_saves

logger = logging.getLogger(__name__)

_STATE_GUARD = threading.Lock()
_SCAN_STARTING = False
_INFLIGHT_COVER_GAMES: set[int] = set()


def _run_scan_job(
    *,
    full: bool,
    notify: bool,
    prune: bool,
    fetch_covers: bool,
    check_alerts: bool,
) -> None:
    global _SCAN_STARTING
    try:
        connections.close_all()
        with _STATE_GUARD:
            _SCAN_STARTING = False
        run = scan_saves(full=full, skip_if_locked=True)
        if run is None:
            return
        if fetch_covers:
            fetch_missing_covers()
        if prune:
            prune_old_versions(gc_orphans=True)
        if notify:
            notify_open_conflicts()
        if check_alerts:
            check_stale_sync_alert()
    except Exception:
        logger.exception("Erro na execução assíncrona de scan_saves")
    finally:
        with _STATE_GUARD:
            _SCAN_STARTING = False
        connections.close_all()


def is_scan_active() -> bool:
    """Retorna True se há uma varredura iniciando ou segurando o lock cross-processo."""
    with _STATE_GUARD:
        if _SCAN_STARTING:
            return True
    return is_scan_locked()


def enqueue_scan(
    *,
    full: bool = False,
    notify: bool = False,
    prune: bool = False,
    fetch_covers: bool = False,
    check_alerts: bool = False,
    async_mode: bool | None = None,
) -> tuple[bool, str]:
    """Dispara `scan_saves` em segundo plano (ou síncrono se `async_mode=False`).

    Retorna `(started, message)`.
    """
    global _SCAN_STARTING
    use_async = (
        bool(get_setting("SCAN_ASYNC_ENABLED", True))
        if async_mode is None
        else async_mode
    )

    if not use_async:
        run = scan_saves(full=full, skip_if_locked=True)
        if run is None:
            return False, "Já existe uma varredura em andamento."
        if fetch_covers:
            fetch_missing_covers()
        if prune:
            prune_old_versions(gc_orphans=True)
        if notify:
            notify_open_conflicts()
        if check_alerts:
            check_stale_sync_alert()
        if run.status == run.Status.OK:
            return (
                True,
                f"Varredura concluída: {run.files_seen} arquivos vistos, "
                f"{run.new_versions} nova(s) versão(ões), "
                f"{run.conflicts_opened} novo(s) conflito(s).",
            )
        return False, f"Erro na varredura: {run.error_message}"

    with _STATE_GUARD:
        if _SCAN_STARTING or is_scan_locked():
            return False, "Já existe uma varredura em andamento."
        _SCAN_STARTING = True

    thread = threading.Thread(
        target=_run_scan_job,
        kwargs={
            "full": full,
            "notify": notify,
            "prune": prune,
            "fetch_covers": fetch_covers,
            "check_alerts": check_alerts,
        },
        name="memcard-scan-job",
        daemon=True,
    )
    thread.start()
    kind_label = "completa (--full)" if full else "incremental"
    return (
        True,
        f"Varredura {kind_label} iniciada em segundo plano. Acompanhe o resultado em Varreduras.",
    )


def _run_cover_job(game_id: int, *, force: bool) -> None:
    try:
        connections.close_all()
        game = Game.objects.filter(pk=game_id).first()
        if game is not None:
            fetch_cover_for_game(game, force=force)
    except Exception:
        logger.exception("Erro na busca assíncrona de capa para jogo #%s", game_id)
    finally:
        with _STATE_GUARD:
            _INFLIGHT_COVER_GAMES.discard(game_id)
        connections.close_all()


def enqueue_cover_fetch(
    game_id: int,
    *,
    force: bool = True,
    async_mode: bool | None = None,
) -> tuple[bool, str]:
    """Dispara a busca de capa no SteamGridDB em segundo plano (sem travar o worker HTTP)."""
    use_async = (
        bool(get_setting("SCAN_ASYNC_ENABLED", True))
        if async_mode is None
        else async_mode
    )

    if not use_async:
        game = Game.objects.filter(pk=game_id).first()
        if game is None:
            return False, "Jogo não encontrado."
        ok = fetch_cover_for_game(game, force=force)
        if ok:
            return True, f"Capa atualizada para {game.name}."
        return False, f"Nenhuma capa encontrada no SteamGridDB para {game.name}."

    with _STATE_GUARD:
        if game_id in _INFLIGHT_COVER_GAMES:
            return False, "Já existe uma busca de capa em andamento para este jogo."
        _INFLIGHT_COVER_GAMES.add(game_id)

    thread = threading.Thread(
        target=_run_cover_job,
        args=(game_id,),
        kwargs={"force": force},
        name=f"memcard-cover-{game_id}",
        daemon=True,
    )
    thread.start()
    return (
        True,
        "Busca de capa iniciada em segundo plano. Recarregue a página em alguns segundos.",
    )
