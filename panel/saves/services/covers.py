from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from datetime import timezone as dt_timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image

from saves.models import Game
from saves.services.parser import search_query_name
from saves.services.redaction import redact_sensitive_text
from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

SGDB_API_BASE = "https://www.steamgriddb.com/api/v2"
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_PIL_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
MAX_COVER_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_COVER_HOSTS = ("steamgriddb.com",)

PLATFORM_RELEASE_ERAS: dict[str, tuple[int, int]] = {
    "NES": (1983, 1995),
    "SNES": (1990, 2000),
    "N64": (1996, 2003),
    "GB / GBC": (1989, 2003),
    "GBA": (2001, 2008),
    "NDS": (2004, 2014),
    "3DS": (2011, 2020),
    "GameCube / Wii": (2001, 2014),
    "Wii U": (2012, 2018),
    "Nintendo Switch": (2017, 2028),
    "Recompilados": (2017, 2028),
    "Master System": (1985, 1996),
    "Mega Drive": (1988, 1998),
    "Saturn": (1994, 2000),
    "Dreamcast": (1998, 2003),
    "PS1": (1994, 2005),
    "PS2": (2000, 2013),
    "PS3": (2006, 2017),
    "PSP": (2004, 2015),
    "PS Vita": (2011, 2020),
    "Xbox": (2001, 2008),
    "Xbox 360": (2005, 2016),
    "PC Engine": (1987, 1996),
    "Arcade": (1978, 2010),
    "PICO-8": (2015, 2028),
}

PLATFORM_NAME_HINTS: dict[str, tuple[str, ...]] = {
    "NES": ("nes", "famicom"),
    "SNES": ("snes", "super nintendo", "super famicom"),
    "N64": ("n64", "nintendo 64"),
    "GB / GBC": ("game boy", "gbc", "gb"),
    "GBA": ("gba", "game boy advance", "advance"),
    "NDS": ("nds", "nintendo ds", " ds"),
    "3DS": ("3ds", "nintendo 3ds"),
    "GameCube / Wii": ("gamecube", "wii"),
    "Wii U": ("wii u",),
    "Nintendo Switch": ("switch", "nintendo switch"),
    "Recompilados": ("recomp", "switch", "nintendo switch"),
    "Mega Drive": ("mega drive", "genesis", "sega"),
    "Saturn": ("saturn",),
    "Dreamcast": ("dreamcast",),
    "PS1": ("ps1", "psx", "playstation"),
    "PS2": ("ps2", "playstation 2"),
    "PS3": ("ps3", "playstation 3"),
    "PSP": ("psp", "playstation portable"),
    "PS Vita": ("vita", "ps vita"),
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _norm_tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _extract_release_year(item: dict) -> int | None:
    raw = item.get("release_date")
    if raw is None:
        return None
    try:
        ts = int(raw)
        if ts <= 0:
            return None
        return datetime.fromtimestamp(ts, tz=dt_timezone.utc).year
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def rank_sgdb_results(
    results: list[dict],
    query: str,
    platform: str = "",
) -> list[dict]:
    """Ranqueia candidatos do SteamGridDB priorizando título exato e era/plataforma do jogo."""
    if len(results) <= 1:
        return list(results)

    q_norm = " ".join(_norm_tokens(query))
    q_tokens = set(_norm_tokens(query))
    era = PLATFORM_RELEASE_ERAS.get(platform)
    hints = PLATFORM_NAME_HINTS.get(platform, ())

    scored: list[tuple[float, int, dict]] = []
    for idx, item in enumerate(results):
        cand_name = str(item.get("name") or "")
        c_norm = " ".join(_norm_tokens(cand_name))
        c_tokens = set(_norm_tokens(cand_name))
        score = 0.0

        if q_norm and c_norm == q_norm:
            score += 100.0
        elif q_norm and (c_norm.startswith(q_norm) or q_norm in c_norm):
            score += 45.0

        if q_tokens and c_tokens:
            overlap = len(q_tokens & c_tokens) / max(len(q_tokens), len(c_tokens))
            score += overlap * 50.0

        lower_meta = f"{cand_name} {' '.join(str(t) for t in (item.get('types') or []))}".lower()
        if hints and any(h in lower_meta for h in hints):
            score += 25.0

        year = _extract_release_year(item)
        if era and year is not None:
            min_y, max_y = era
            if min_y <= year <= max_y:
                score += 30.0
            else:
                distance = min(abs(year - min_y), abs(year - max_y))
                if distance >= 12:
                    score -= 18.0
                elif distance >= 5:
                    score -= 8.0

        if item.get("verified"):
            score += 5.0

        # Pequeno desempate pela ordem original retornada pela API
        scored.append((score, -idx, item))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored]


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
            logger.warning(
                "Erro HTTP SteamGridDB (%s): %s",
                redact_sensitive_text(url),
                redact_sensitive_text(exc),
            )
            return None
    return None


def _is_allowed_cover_url(image_url: str) -> bool:
    parsed = urlparse((image_url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(
        host == allowed or host.endswith(f".{allowed}")
        for allowed in ALLOWED_COVER_HOSTS
    )


def search_cover_candidates(
    query: str,
    *,
    platform: str = "",
    limit_games: int = 4,
    limit_grids_per_game: int = 4,
) -> list[dict]:
    """Busca múltiplos candidatos de capa no SteamGridDB para seleção manual no painel."""
    api_key = get_setting("STEAMGRIDDB_API_KEY", "")
    cleaned_query = search_query_name((query or "").strip())
    if not api_key or not cleaned_query:
        return []

    headers = {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "MemCard/1.0",
        "Accept": "application/json",
    }
    search_url = f"{SGDB_API_BASE}/search/autocomplete/{quote(cleaned_query, safe='')}"
    payload = _sgdb_get_json(search_url, headers=headers)
    if not payload:
        return []

    ranked = rank_sgdb_results(payload.get("data") or [], cleaned_query, platform)
    candidates: list[dict] = []
    seen_urls: set[str] = set()

    for item in ranked[:limit_games]:
        sgdb_game_id = item.get("id")
        if not sgdb_game_id:
            continue
        grids_url = f"{SGDB_API_BASE}/grids/game/{sgdb_game_id}"
        grid_payload = _sgdb_get_json(
            grids_url,
            headers=headers,
            params={"dimensions": "600x900,342x482,660x930", "types": "static"},
        )
        grids = (grid_payload or {}).get("data") or []
        if not grids:
            grid_payload = _sgdb_get_json(grids_url, headers=headers)
            grids = (grid_payload or {}).get("data") or []

        release_year = _extract_release_year(item)
        for grid in grids[:limit_grids_per_game]:
            url = grid.get("url") or grid.get("thumb") or ""
            thumb = grid.get("thumb") or url
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            candidates.append(
                {
                    "sgdb_game_id": str(sgdb_game_id),
                    "sgdb_game_name": str(item.get("name") or cleaned_query),
                    "release_year": release_year,
                    "url": url,
                    "thumb": thumb,
                }
            )
    return candidates


def apply_cover_from_url(
    game: Game,
    image_url: str,
    *,
    sgdb_game_id: str = "",
) -> bool:
    """Baixa uma capa escolhida do SteamGridDB (com validação de host e imagem) e salva no jogo."""
    if not _is_allowed_cover_url(image_url):
        raise ValueError("URL de capa inválida: apenas imagens HTTPS do SteamGridDB são permitidas.")

    try:
        img_resp = requests.get(
            image_url, headers={"User-Agent": "MemCard/1.0"}, timeout=20
        )
        img_resp.raise_for_status()
    except Exception as exc:
        logger.warning(
            "Falha ao baixar capa selecionada %s: %s",
            redact_sensitive_text(image_url),
            redact_sensitive_text(exc),
        )
        return False

    content = img_resp.content
    if not content or len(content) > MAX_COVER_UPLOAD_BYTES:
        raise ValueError("Arquivo de imagem vazio ou excede o limite de 8 MB.")

    ext = _detect_valid_image_ext(content, fallback_url=image_url)
    filename = f"{game.canonical_key}-{game.pk}{ext}"
    game.cover_source_id = str(sgdb_game_id or "sgdb-manual")
    game.cover_checked_at = timezone.now()
    game.cover.save(filename, ContentFile(content), save=False)
    game.save(
        update_fields=["cover", "cover_source_id", "cover_checked_at", "updated_at"]
    )
    return True


def _detect_valid_image_ext(content: bytes, *, fallback_url: str = "") -> str:
    try:
        with Image.open(BytesIO(content)) as img:
            fmt = (img.format or "").upper()
            img.verify()
        if fmt in ALLOWED_PIL_FORMATS:
            return ALLOWED_PIL_FORMATS[fmt]
        raise ValueError(f"Formato de imagem não suportado: {fmt or 'desconhecido'}.")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Arquivo enviado não é uma imagem PNG, JPEG ou WEBP válida.") from exc


def apply_uploaded_cover(game: Game, uploaded_file) -> bool:
    """Valida e salva uma capa enviada manualmente pelo usuário."""
    if uploaded_file is None:
        raise ValueError("Selecione um arquivo de imagem.")
    if getattr(uploaded_file, "size", 0) > MAX_COVER_UPLOAD_BYTES:
        raise ValueError("A imagem excede o limite máximo de 8 MB.")

    content = uploaded_file.read(MAX_COVER_UPLOAD_BYTES + 1)
    if not content:
        raise ValueError("Arquivo de imagem vazio.")
    if len(content) > MAX_COVER_UPLOAD_BYTES:
        raise ValueError("A imagem excede o limite máximo de 8 MB.")

    ext = _detect_valid_image_ext(content)
    filename = f"{game.canonical_key}-{game.pk}-custom{ext}"
    game.cover_source_id = "manual-upload"
    game.cover_checked_at = timezone.now()
    game.cover.save(filename, ContentFile(content), save=False)
    game.save(
        update_fields=["cover", "cover_source_id", "cover_checked_at", "updated_at"]
    )
    return True


def fetch_cover_for_game(game: Game, *, force: bool = False) -> bool:
    """Busca e salva localmente a capa de um jogo na API do SteamGridDB (Fase 8d)."""
    api_key = get_setting("STEAMGRIDDB_API_KEY", "")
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

    results = rank_sgdb_results(payload.get("data") or [], query, game.platform)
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
        logger.warning(
            "Falha ao baixar imagem %s: %s",
            redact_sensitive_text(image_url),
            redact_sensitive_text(exc),
        )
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


def fetch_banner_for_game(game: Game, *, force: bool = False) -> bool:
    """Busca e salva localmente o banner de um jogo na API do SteamGridDB."""
    api_key = get_setting("STEAMGRIDDB_API_KEY", "")
    if not api_key or (game.banner and not force):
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
        return False

    results = rank_sgdb_results(payload.get("data") or [], query, game.platform)
    if not results:
        game.banner_checked_at = timezone.now()
        game.save(update_fields=["banner_checked_at"])
        return False

    sgdb_game_id = results[0].get("id")
    if not sgdb_game_id:
        game.banner_checked_at = timezone.now()
        game.save(update_fields=["banner_checked_at"])
        return False

    heroes_url = f"{SGDB_API_BASE}/heroes/game/{sgdb_game_id}"
    hero_payload = _sgdb_get_json(heroes_url, headers=headers)
    if hero_payload is None:
        return False

    heroes = hero_payload.get("data") or []
    image_url = next(
        (hero.get("url") for hero in heroes if hero.get("url")),
        None,
    )
    if not image_url:
        game.banner_checked_at = timezone.now()
        game.save(update_fields=["banner_checked_at"])
        return False
    if not _is_allowed_cover_url(image_url):
        logger.warning("URL de banner inválida retornada pelo SteamGridDB.")
        return False

    try:
        img_resp = requests.get(
            image_url, headers={"User-Agent": "MemCard/1.0"}, timeout=20
        )
        img_resp.raise_for_status()
    except Exception as exc:
        logger.warning(
            "Falha ao baixar banner selecionado %s: %s",
            redact_sensitive_text(image_url),
            redact_sensitive_text(exc),
        )
        return False

    content = img_resp.content
    if not content or len(content) > MAX_COVER_UPLOAD_BYTES:
        logger.warning("Banner SteamGridDB vazio ou excede o limite de 8 MB.")
        return False
    try:
        ext = _detect_valid_image_ext(content, fallback_url=image_url)
    except ValueError as exc:
        logger.warning(
            "Banner SteamGridDB inválido: %s", redact_sensitive_text(exc)
        )
        return False

    filename = f"{game.canonical_key}-{game.pk}-banner{ext}"
    game.banner_source_id = str(sgdb_game_id)
    game.banner_checked_at = timezone.now()
    game.banner.save(filename, ContentFile(content), save=False)
    game.save(
        update_fields=[
            "banner",
            "banner_source_id",
            "banner_checked_at",
            "updated_at",
        ]
    )
    return True


def fetch_missing_covers(*, force: bool = False, limit: int = 25) -> tuple[int, int]:
    """Busca capas para jogos sem capa salva. Retorna (baixadas, verificadas)."""
    if not get_setting("STEAMGRIDDB_API_KEY", ""):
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
