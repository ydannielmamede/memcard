from __future__ import annotations

import logging
from pathlib import Path
import time
from urllib.parse import quote, urlparse

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
import requests

from saves.models import Game
from saves.services.parser import search_query_name

logger = logging.getLogger(__name__)

SGDB_API_BASE = "https://www.steamgriddb.com/api/v2"
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _sgdb_get_json(
    url: str, *, headers: dict[str, str], params: dict[str, str] | None = None
) -> dict | None:
    """Faz GET na API do SteamGridDB com retry curto para rate-limit/resposta vazia."""
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            status = getattr(resp, "status_code", 200)
            if status in {429, 502, 503, 504}:
                time.sleep(1.0 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except ValueError:
            # Corpo vazio / HTML de rate-limit momentâneo
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            return None
        except Exception as exc:
            logger.warning("Erro HTTP SteamGridDB (%s): %s", url, exc)
            return None
    return None


def fetch_cover_for_game(game: Game, *, force: bool = False) -> bool:
    """Busca e salva localmente a capa de um jogo na API do SteamGridDB (Fase 8d)."""
    api_key = settings.STEAMGRIDDB_API_KEY
    if not api_key:
        return False
    if game.cover and not force:
        return False

    headers = {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "MemCard/1.0",
        "Accept": "application/json",
    }
    query = search_query_name(game.name)
    search_url = f"{SGDB_API_BASE}/search/autocomplete/{quote(query, safe='')}"

    payload = _sgdb_get_json(search_url, headers=headers)
    if payload is None:
        # Erro transitório: não marca cover_checked_at para tentar novamente depois
        return False

    results = payload.get("data") or []
    if not results:
        game.cover_checked_at = timezone.now()
        game.save(update_fields=["cover_checked_at"])
        return False

    sgdb_game_id = results[0]["id"]
    grids_url = f"{SGDB_API_BASE}/grids/game/{sgdb_game_id}"
    params = {"dimensions": "600x900,342x482,660x930", "types": "static"}

    grid_payload = _sgdb_get_json(grids_url, headers=headers, params=params)
    if grid_payload is None:
        return False
    grids = grid_payload.get("data") or []
    if not grids:
        grid_payload = _sgdb_get_json(grids_url, headers=headers)
        if grid_payload is None:
            return False
        grids = grid_payload.get("data") or []

    if not grids:
        game.cover_checked_at = timezone.now()
        game.save(update_fields=["cover_checked_at"])
        return False

    image_url = grids[0].get("url") or grids[0].get("thumb")
    if not image_url:
        game.cover_checked_at = timezone.now()
        game.save(update_fields=["cover_checked_at"])
        return False

    try:
        img_resp = requests.get(
            image_url, headers={"User-Agent": "MemCard/1.0"}, timeout=20
        )
        img_resp.raise_for_status()
    except Exception as exc:
        logger.warning("Falha ao baixar imagem %s: %s", image_url, exc)
        return False

    ext = Path(urlparse(image_url).path).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        ext = ".png"

    filename = f"{game.canonical_key}-{game.pk}{ext}"
    game.cover_source_id = str(sgdb_game_id)
    game.cover_checked_at = timezone.now()
    game.cover.save(filename, ContentFile(img_resp.content), save=False)
    game.save(
        update_fields=["cover", "cover_source_id", "cover_checked_at", "updated_at"]
    )
    return True


def fetch_missing_covers(*, force: bool = False, limit: int = 25) -> tuple[int, int]:
    """Busca capas para jogos sem capa salva. Retorna (baixadas, verificadas)."""
    if not settings.STEAMGRIDDB_API_KEY:
        return (0, 0)

    qs = Game.objects.all().order_by("name")
    if not force:
        qs = qs.filter(cover="", cover_checked_at__isnull=True)
    else:
        qs = qs.filter(cover="")
    if limit > 0:
        qs = qs[:limit]

    downloaded = 0
    checked = 0
    for game in qs:
        checked += 1
        if fetch_cover_for_game(game, force=force):
            downloaded += 1
        time.sleep(0.35)
    return downloaded, checked
