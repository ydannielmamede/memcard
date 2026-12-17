#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "panel"
MINIMUMS = {
    "saves/services/scanner.py": 78,
    "saves/services/archive.py": 69,
    "saves/services/crypto.py": 85,
    "saves/services/jobs.py": 55,
    "saves/client_scripts/switch_pc_sync.py": 55,
    "saves/client_scripts/pc_save_sync.py": 55,
}


def main() -> int:
    try:
        subprocess.run(
            ["uv", "run", "--locked", "coverage", "json", "-o", "coverage.json"],
            cwd=PANEL,
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        print(f"Coverage JSON não pôde ser gerado: {exc}", file=sys.stderr)
        return 1

    report_path = PANEL / "coverage.json"
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Coverage JSON inválido: {exc}", file=sys.stderr)
        return 1

    files = report.get("files", {})
    failed = False
    print("Cobertura mínima por módulo crítico:")
    for relative, minimum in MINIMUMS.items():
        matches = [value for name, value in files.items() if name.endswith(relative)]
        if not matches:
            print(f"- {relative}: AUSENTE (mínimo {minimum}%)")
            failed = True
            continue
        percent = float(matches[0]["summary"]["percent_covered"])
        state = "OK" if percent >= minimum else "ABAIXO"
        print(f"- {relative}: {percent:.1f}% (mínimo {minimum}%) — {state}")
        if percent < minimum:
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
