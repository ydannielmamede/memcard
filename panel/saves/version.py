"""Versão canônica do Painel Web MemCard e metadados de cache PWA."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

DEFAULT_PANEL_VERSION = "2.7.0"
DEFAULT_GITHUB_REPO = "dannielmamede/memcard"


def _detect_git_sha() -> str:
    env_sha = (os.environ.get("MEMCARD_GIT_SHA") or "").strip()
    if env_sha:
        return env_sha[:12]
    try:
        repo_root = Path(__file__).resolve().parents[2]
        out = subprocess.run(
            ["git", "rev-parse", "--short=8", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
            timeout=2,
        ).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return "local"


PANEL_VERSION: str = (os.environ.get("MEMCARD_PANEL_VERSION") or DEFAULT_PANEL_VERSION).strip() or DEFAULT_PANEL_VERSION
PANEL_GIT_SHA: str = _detect_git_sha()
PANEL_GITHUB_REPO: str = (os.environ.get("MEMCARD_GITHUB_REPO") or DEFAULT_GITHUB_REPO).strip() or DEFAULT_GITHUB_REPO
PWA_CACHE_NAME: str = f"memcard-pwa-{PANEL_VERSION}-{PANEL_GIT_SHA[:8]}"


def get_version_info() -> dict[str, str]:
    return {
        "panel_version": PANEL_VERSION,
        "panel_git_sha": PANEL_GIT_SHA,
        "github_repo": PANEL_GITHUB_REPO,
        "pwa_cache_name": PWA_CACHE_NAME,
    }
