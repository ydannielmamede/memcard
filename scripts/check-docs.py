#!/usr/bin/env python3
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_SUFFIXES = {".md"}
REQUIRED = (
    ROOT / "docs/operations.md",
    ROOT / "docs/security.md",
    ROOT / "docs/backup-recovery.md",
    ROOT / "docs/clients.md",
    ROOT / "docs/troubleshooting.md",
    ROOT / "docs/development.md",
    ROOT / "docs/governance.md",
    ROOT / "CHANGELOG.md",
)


def is_external(link: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*:", link, re.I)) or link.startswith("//")


def project_guides():
    # Generated dependencies contain their own relative links and release notes.
    excluded = {".git", ".venv", "node_modules", "target", ".gradle", "dist", "build", "plan"}
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in excluded)
        for name in sorted(files):
            if Path(name).suffix in MARKDOWN_SUFFIXES:
                yield Path(root, name)


def main() -> int:
    failed = False
    for path in REQUIRED:
        if not path.is_file():
            print(f"missing required documentation: {path.relative_to(ROOT)}")
            failed = True

    env_keys = set()
    env_path = ROOT / ".env.example"
    if env_path.is_file():
        env_keys = {
            line.split("=", 1)[0].strip()
            for line in env_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#") and "=" in line
        }

    for md in project_guides():
        text = md.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r"(?<!!)\[[^\]]*\]\(([^)]+)\)", text):
            target = match.group(1).strip().split("#", 1)[0]
            if not target or is_external(target):
                continue
            resolved = (md.parent / target).resolve()
            try:
                resolved.relative_to(ROOT)
            except ValueError:
                print(f"{md.relative_to(ROOT)}: link outside repository: {target}")
                failed = True
                continue
            if not resolved.exists():
                print(f"{md.relative_to(ROOT)}: broken internal link: {target}")
                failed = True

        for match in re.finditer(r"\b[A-Z][A-Z0-9_]{2,}\b", text):
            name = match.group(0)
            if name in env_keys:
                continue
            if name.startswith("HTTP") or name in {"OK", "POST", "GET", "JSON", "SHA", "SQL", "TLS", "ZIP"}:
                continue

    print("Documentation internal-link and required-guide validation passed." if not failed else "Documentation validation failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
