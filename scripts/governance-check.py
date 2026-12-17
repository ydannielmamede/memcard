#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def main() -> int:
    checks: list[tuple[str, str]] = []

    manifest = read_json(ROOT / "panel/saves/client_scripts/agent_manifest.json")
    checks.append(("agents_manifest", "ok" if manifest.get("agents") else "missing"))

    data_dir = ROOT / "data/panel"
    backup = read_json(data_dir / "backup-status.json")
    checks.append(("backup_status", backup.get("status", "missing") if backup else "missing"))

    snapshot = read_json(data_dir / "snapshot-verify-status.json")
    checks.append(("snapshot_verification", snapshot.get("status", "missing") if snapshot else "missing"))

    db_path = data_dir / "db.sqlite3"
    checks.append(("sqlite_database", "present" if db_path.is_file() else "missing"))

    required_docs = (
        "docs/governance.md",
        "CHANGELOG.md",
        "docs/operations.md",
        "docs/security.md",
        "docs/backup-recovery.md",
    )
    docs_missing = [path for path in required_docs if not (ROOT / path).is_file()]
    checks.append(("governance_docs", "missing" if docs_missing else "ok"))

    print(json.dumps({"checks": dict(checks)}, indent=2, ensure_ascii=False))

    critical_missing = docs_missing or not manifest.get("agents")
    return 1 if critical_missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
