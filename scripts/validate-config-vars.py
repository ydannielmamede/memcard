#!/usr/bin/env python3
"""Validate that environment variables documented in .env.example exist in the project."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
example = ROOT / ".env.example"

if not example.exists():
    print("Missing .env.example")
    raise SystemExit(1)

documented = {
    match.group(1)
    for line in example.read_text(encoding="utf-8").splitlines()
    if (match := re.match(r"^([A-Z][A-Z0-9_]*)=", line))
}

recognized: set[str] = set()
scan_roots = (
    ROOT / "panel",
    ROOT / "scripts",
)

for root in scan_roots:
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() in {".pyc", ".png", ".jpg", ".jpeg", ".gif"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        recognized.update(re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", text))

compose = ROOT / "docker-compose.yml"
if compose.exists():
    recognized.update(re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", compose.read_text(encoding="utf-8")))

missing = sorted(documented - recognized)
if missing:
    print("Environment variables in .env.example not referenced by project code:")
    for name in missing:
        print(f"  - {name}")
    raise SystemExit(1)

print(f"Validated {len(documented)} variables from .env.example")
