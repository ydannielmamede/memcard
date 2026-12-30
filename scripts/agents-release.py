#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP_RESOURCES = ROOT / "desktop/src-tauri/resources"
AGENTS = (
    (
        "switch",
        ROOT / "panel/saves/client_scripts/switch_pc_sync.py",
        ROOT / "scripts/switch-pc-sync.py",
        DESKTOP_RESOURCES / "switch-pc-sync.py",
        r"^AGENT_VERSION\s*=\s*[\"']([^\"']+)",
    ),
    (
        "pc",
        ROOT / "panel/saves/client_scripts/pc_save_sync.py",
        ROOT / "scripts/pc-save-sync.py",
        DESKTOP_RESOURCES / "pc-save-sync.py",
        r"^AGENT_VERSION\s*=\s*[\"']([^\"']+)",
    ),
)


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return "unknown"


def agent_metadata(name: str, source: Path, link: Path, version_pattern: str) -> dict:
    raw = source.read_bytes()
    text = raw.decode("utf-8")
    match = re.search(version_pattern, text, re.M)
    version = match.group(1) if match else "0.0.0"
    return {
        "name": name,
        "source": str(source.relative_to(ROOT)),
        "artifact": str(link.relative_to(ROOT)),
        "version": version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size": len(raw),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida e gera o manifesto de release dos agentes MemCard.")
    parser.add_argument("--check", action="store_true", help="Falha se fontes, artefatos raiz ou recursos desktop divergirem.")
    args = parser.parse_args()

    manifest = {
        "schema": 1,
        "commit": git_commit(),
        "agents": [],
    }
    failed = False
    for name, source, link, desktop_copy, pattern in AGENTS:
        if not source.is_file():
            print(f"Erro: fonte ausente: {source}", file=sys.stderr)
            failed = True
            continue
        if link.is_symlink():
            try:
                link.resolve().relative_to(ROOT)
            except ValueError:
                print(f"Erro: symlink externo inválido: {link}", file=sys.stderr)
                failed = True
        elif link.is_file():
            if args.check:
                print(f"Erro: artefato deve ser symlink da fonte única: {link}", file=sys.stderr)
                failed = True
        elif args.check:
            print(f"Erro: artefato ausente: {link}", file=sys.stderr)
            failed = True

        if link.exists() and source.read_bytes() != link.read_bytes():
            print(f"Erro: paridade divergente: {source} != {link}", file=sys.stderr)
            failed = True

        if args.check:
            if not desktop_copy.is_file():
                print(f"Erro: recurso desktop ausente: {desktop_copy}", file=sys.stderr)
                failed = True
            elif source.read_bytes() != desktop_copy.read_bytes():
                print(f"Erro: paridade desktop divergente: {source} != {desktop_copy}", file=sys.stderr)
                failed = True
        else:
            desktop_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, desktop_copy)

        manifest["agents"].append(agent_metadata(name, source, link, pattern))

    manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    manifest_path = ROOT / "panel/saves/client_scripts/agent_manifest.json"
    desktop_manifest_path = DESKTOP_RESOURCES / "agent-manifest.json"
    if args.check:
        for path in (manifest_path, desktop_manifest_path):
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"Erro ao ler manifesto {path}: {exc}", file=sys.stderr)
                failed = True
                continue
            # The source commit may precede the packaging commit.
            if (not isinstance(saved, dict) or saved.get("schema") != manifest["schema"]
                    or saved.get("agents") != manifest["agents"]):
                print(f"Erro: manifesto não corresponde aos agentes atuais: {path}", file=sys.stderr)
                failed = True
    else:
        manifest_path.write_text(manifest_text, encoding="utf-8")
        desktop_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        desktop_manifest_path.write_text(manifest_text, encoding="utf-8")
    if failed:
        return 1
    print(f"Manifesto de agentes sincronizado em {manifest_path.relative_to(ROOT)} e {desktop_manifest_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
