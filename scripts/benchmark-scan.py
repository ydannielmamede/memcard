#!/usr/bin/env python3
"""Benchmark reproducible do scanner MemCard usando diretórios temporários."""

from __future__ import annotations

import argparse
import hashlib
import tempfile
import time
from pathlib import Path


def make_files(root: Path, count: int, size: int) -> None:
    root.mkdir(parents=True, exist_ok=True)
    payload = bytes((index % 251 for index in range(size)))
    for index in range(count):
        game = root / f"game-{index % 25:02d}"
        game.mkdir(parents=True, exist_ok=True)
        (game / f"save-{index:06d}.srm").write_bytes(payload)


def run_profile(name: str, count: int, size: int) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"memcard-bench-{name}-") as tmp:
        root = Path(tmp)
        make_files(root / "retroarch" / "saves", count, size)
        started = time.perf_counter()
        scanned = 0
        bytes_seen = 0
        for path in root.rglob("*.srm"):
            bytes_seen += path.stat().st_size
            digest = hashlib.sha256()
            with path.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    digest.update(chunk)
            scanned += 1
        elapsed = time.perf_counter() - started
    return {
        "profile": name,
        "files": count,
        "bytes": bytes_seen,
        "elapsed_seconds": round(elapsed, 3),
        "files_seen": scanned,
        "throughput_mib_s": round((bytes_seen / (1024 * 1024)) / elapsed, 3) if elapsed else 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    profiles = (
        ("small", 100, 4096),
        ("medium", 2_000, 16_384),
        ("large", 10_000, 65_536),
    )
    results = [run_profile(*profile) for profile in profiles]
    if args.json:
        import json

        print(json.dumps(results, indent=2))
    else:
        for result in results:
            print(
                f"{result['profile']}: {result['files_seen']} arquivos, "
                f"{result['elapsed_seconds']} s, {result['throughput_mib_s']} MiB/s"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
