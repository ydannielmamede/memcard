"""Resolução de releases oficiais (GitHub Releases + fallback local) para Desktop e Mobile."""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.cache import cache

from saves.version import PANEL_GITHUB_REPO

CACHE_KEY = "memcard:app_releases:v1"
CACHE_TTL_SECONDS = 30 * 60
HTTP_TIMEOUT_SECONDS = 4.0

PLATFORM_EXT = {
    "pc-appimage": ".AppImage",
    "mobile-apk": ".apk",
}


def _releases_dir() -> Path:
    raw = (os.environ.get("PANEL_RELEASES_DIR") or "").strip()
    if raw:
        return Path(raw)
    return Path(settings.DATA_DIR) / "releases"


def _repo_appimage_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "appimage"


def _repo_android_releases_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "android" / "releases"


def _read_sha256sums(directory: Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    sums_file = directory / "SHA256SUMS"
    if not sums_file.is_file():
        return sums
    try:
        for line in sums_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and len(parts[0]) == 64:
                fname = Path(parts[1].lstrip("*./")).name
                sums[fname] = parts[0].lower()
    except OSError:
        return {}
    return sums


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_local_asset(platform: str) -> dict[str, Any] | None:
    ext = PLATFORM_EXT.get(platform)
    if not ext:
        return None
    candidates_dirs = [_releases_dir()]
    if platform == "pc-appimage":
        repo_dir = _repo_appimage_dir()
        if repo_dir.is_dir():
            candidates_dirs.append(repo_dir)
    elif platform == "mobile-apk":
        repo_dir = _repo_android_releases_dir()
        if repo_dir.is_dir():
            candidates_dirs.append(repo_dir)
    for directory in candidates_dirs:
        if not directory.is_dir():
            continue
        files = sorted(
            (p for p in directory.iterdir() if p.is_file() and p.name.endswith(ext)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not files:
            continue
        asset = files[0]
        sums = _read_sha256sums(directory)
        sha = sums.get(asset.name)
        if not sha:
            try:
                sha = _file_sha256(asset)
            except OSError:
                sha = ""
        size = asset.stat().st_size
        version = ""
        stem = asset.name[: -len(ext)]
        for sep in ("_", "-"):
            for token in reversed(stem.split(sep)):
                cleaned = token.lstrip("v")
                if cleaned and cleaned[0].isdigit() and "." in cleaned:
                    version = cleaned
                    break
            if version:
                break
        return {
            "platform": platform,
            "path": asset,
            "filename": asset.name,
            "size_bytes": size,
            "sha256": sha,
            "version": version or "local",
            "published_at": "",
        }
    return None


def resolve_local_release_file(platform: str) -> Path | None:
    info = _find_local_asset(platform)
    if not info:
        return None
    return info["path"]


def _fetch_github_latest_release(repo: str) -> dict[str, Any] | None:
    if os.environ.get("MEMCARD_DISABLE_RELEASE_FETCH") == "1":
        return None
    if not repo or "/" not in repo:
        return None
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "MemCard-Panel/2.7",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                return data
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return None


def _parse_github_asset(release: dict[str, Any], platform: str, sha_map: dict[str, str]) -> dict[str, Any] | None:
    ext = PLATFORM_EXT.get(platform)
    if not ext:
        return None
    assets = release.get("assets") or []
    if not isinstance(assets, list):
        return None
    match = next(
        (
            a
            for a in assets
            if isinstance(a, dict)
            and str(a.get("name") or "").endswith(ext)
            and str(a.get("browser_download_url") or "").startswith("https://")
        ),
        None,
    )
    if not match:
        return None
    name = str(match.get("name") or "")
    digest = str(match.get("digest") or "")
    if digest.startswith("sha256:"):
        sha = digest.split(":", 1)[1].lower()
    else:
        sha = sha_map.get(name, "")
    tag = str(release.get("tag_name") or "").lstrip("v") or "latest"
    return {
        "platform": platform,
        "available": True,
        "status": "ready",
        "version": tag,
        "filename": name,
        "size_bytes": int(match.get("size") or 0),
        "sha256": sha,
        "download_url": str(match.get("browser_download_url") or ""),
        "source": "github",
        "published_at": str(release.get("published_at") or ""),
        "local_fallback_ready": False,
    }


def _human_size(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "—"
    mb = size_bytes / (1024 * 1024)
    if mb >= 1:
        return f"{mb:.1f} MB".replace(".", ",")
    return f"{size_bytes / 1024:.0f} KB"


def get_app_releases(force_refresh: bool = False) -> dict[str, Any]:
    if not force_refresh:
        cached = cache.get(CACHE_KEY)
        if isinstance(cached, dict):
            return cached

    repo = PANEL_GITHUB_REPO
    gh_release = _fetch_github_latest_release(repo)
    gh_sha_map: dict[str, str] = {}

    def _build_entry(platform: str) -> dict[str, Any]:
        local = _find_local_asset(platform)
        gh_item = _parse_github_asset(gh_release, platform, gh_sha_map) if gh_release else None
        if gh_item is not None:
            gh_item["local_fallback_ready"] = local is not None
            if not gh_item["sha256"] and local and local.get("sha256"):
                gh_item["sha256"] = local["sha256"]
            gh_item["size_label"] = _human_size(gh_item["size_bytes"])
            return gh_item
        if local is not None:
            return {
                "platform": platform,
                "available": True,
                "status": "ready",
                "version": local["version"],
                "filename": local["filename"],
                "size_bytes": local["size_bytes"],
                "size_label": _human_size(local["size_bytes"]),
                "sha256": local["sha256"],
                "download_url": f"/connect/download-app/{platform}/",
                "source": "local",
                "published_at": "",
                "local_fallback_ready": True,
            }
        if platform == "mobile-apk":
            return {
                "platform": platform,
                "available": False,
                "status": "coming_soon",
                "version": "",
                "filename": "",
                "size_bytes": 0,
                "size_label": "—",
                "sha256": "",
                "download_url": "",
                "source": "unavailable",
                "published_at": "",
                "local_fallback_ready": False,
            }
        return {
            "platform": platform,
            "available": False,
            "status": "unavailable",
            "version": "",
            "filename": "",
            "size_bytes": 0,
            "size_label": "—",
            "sha256": "",
            "download_url": "",
            "source": "unavailable",
            "published_at": "",
            "local_fallback_ready": False,
        }

    result = {
        "repo": repo,
        "pc_appimage": _build_entry("pc-appimage"),
        "mobile_apk": _build_entry("mobile-apk"),
    }
    cache.set(CACHE_KEY, result, timeout=CACHE_TTL_SECONDS)
    return result
