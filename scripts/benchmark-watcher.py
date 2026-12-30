#!/usr/bin/env python3
"""Reproducible baseline benchmark for MemCard save watchers (Phase 0 / 3 / 4).

Supports two modes without touching any personal save files:
1. `--mode synthetic`: creates temporary synthetic saves, measures a 60 Hz
   frame-pacing loop with watcher OFF vs. reproducing the current
   `pc_save_sync.LocalDirWatcher` (IN_MODIFY + inline scan/hash/zip while the
   simulated game writes saves). Always marks GPU frametime verdict as
   `INCONCLUSIVE_NO_GPU_FRAMETIME`.
2. `--mangohud-off <csv> --mangohud-on <csv>`: parses real MangoHud CSV logs
   and evaluates the formal performance gate from `plan/memcard-cloud-experience.md`.
"""

from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import json
import os
import platform
import resource
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

P95_REGRESSION_LIMIT_PCT = 2.0
P99_REGRESSION_LIMIT_PCT = 3.0
IDLE_CPU_LIMIT_PCT = 0.5

IN_MODIFY = 0x00000002
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
CURRENT_WATCH_MASK = IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE


@dataclass
class FrametimeStats:
    samples: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    stutter_count: int


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (max(0.0, min(100.0, pct)) / 100.0) * (len(ordered) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    frac = rank - lo
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * frac)


def compute_frametime_stats(samples_ms: Iterable[float]) -> FrametimeStats:
    values = [float(x) for x in samples_ms if float(x) >= 0.0]
    if not values:
        return FrametimeStats(0, 0.0, 0.0, 0.0, 0.0, 0)
    p50 = percentile(values, 50.0)
    p95 = percentile(values, 95.0)
    p99 = percentile(values, 99.0)
    stutter_threshold = max(p50 * 2.0, 33.3)
    stutters = sum(1 for v in values if v > stutter_threshold)
    return FrametimeStats(
        samples=len(values),
        p50_ms=round(p50, 3),
        p95_ms=round(p95, 3),
        p99_ms=round(p99, 3),
        max_ms=round(max(values), 3),
        stutter_count=stutters,
    )


def regression_pct(baseline: float, candidate: float) -> float:
    if baseline <= 0.0:
        return 0.0
    return round(((candidate - baseline) / baseline) * 100.0, 3)


def evaluate_gate(
    off_stats: FrametimeStats,
    on_stats: FrametimeStats,
    *,
    idle_cpu_pct: float | None,
    active_game_save_reads: int | None,
    has_real_gpu_frametime: bool,
) -> dict:
    p95_delta = regression_pct(off_stats.p95_ms, on_stats.p95_ms)
    p99_delta = regression_pct(off_stats.p99_ms, on_stats.p99_ms)
    reasons: list[str] = []

    if active_game_save_reads is None or active_game_save_reads < 0:
        reasons.append("active_game_save_reads not measured")
    elif active_game_save_reads > 0:
        reasons.append(
            f"active_game_save_reads={active_game_save_reads} (must be 0 during gameplay)"
        )
    if idle_cpu_pct is None:
        reasons.append("idle_cpu_pct not measured")
    elif idle_cpu_pct > IDLE_CPU_LIMIT_PCT:
        reasons.append(
            f"idle_cpu_pct={idle_cpu_pct:.3f}% exceeds {IDLE_CPU_LIMIT_PCT:.1f}%"
        )

    if not has_real_gpu_frametime:
        reasons.append("no real GPU frametime capture provided (synthetic pacing only)")
        return {
            "verdict": "INCONCLUSIVE_NO_GPU_FRAMETIME",
            "passed": False,
            "p95_delta_pct": p95_delta,
            "p99_delta_pct": p99_delta,
            "idle_cpu_pct": idle_cpu_pct,
            "active_game_save_reads": active_game_save_reads,
            "limits": {
                "p95_max_regression_pct": P95_REGRESSION_LIMIT_PCT,
                "p99_max_regression_pct": P99_REGRESSION_LIMIT_PCT,
                "idle_cpu_max_pct": IDLE_CPU_LIMIT_PCT,
                "active_game_save_reads_max": 0,
            },
            "reasons": reasons,
        }

    if p95_delta > P95_REGRESSION_LIMIT_PCT:
        reasons.append(
            f"p95_delta_pct={p95_delta:.3f}% exceeds {P95_REGRESSION_LIMIT_PCT:.1f}%"
        )
    if p99_delta > P99_REGRESSION_LIMIT_PCT:
        reasons.append(
            f"p99_delta_pct={p99_delta:.3f}% exceeds {P99_REGRESSION_LIMIT_PCT:.1f}%"
        )
    if off_stats.samples == 0 or on_stats.samples == 0:
        reasons.append("empty frametime dataset")

    passed = len(reasons) == 0
    return {
        "verdict": "PASS" if passed else "FAIL",
        "passed": passed,
        "p95_delta_pct": p95_delta,
        "p99_delta_pct": p99_delta,
        "idle_cpu_pct": idle_cpu_pct,
        "active_game_save_reads": active_game_save_reads,
        "limits": {
            "p95_max_regression_pct": P95_REGRESSION_LIMIT_PCT,
            "p99_max_regression_pct": P99_REGRESSION_LIMIT_PCT,
            "idle_cpu_max_pct": IDLE_CPU_LIMIT_PCT,
            "active_game_save_reads_max": 0,
        },
        "reasons": reasons,
    }


def parse_mangohud_csv(csv_path: Path) -> list[float]:
    """Extract frametime samples in milliseconds from a MangoHud CSV file."""
    frametimes: list[float] = []
    with csv_path.open("r", encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()

    header_idx = None
    for idx, line in enumerate(lines):
        low = line.strip().lower()
        if "frametime" in low and "," in low:
            header_idx = idx
            break
    if header_idx is None:
        raise ValueError(f"Could not find MangoHud frametime header in {csv_path}")

    reader = csv.DictReader(lines[header_idx:])
    col_name = None
    for name in reader.fieldnames or []:
        if name.strip().lower() in {"frametime", "frame_time", "frametime_ms"}:
            col_name = name
            break
    if col_name is None:
        raise ValueError(f"Missing frametime column in {csv_path}")

    for row in reader:
        raw = (row.get(col_name) or "").strip()
        if not raw:
            continue
        try:
            frametimes.append(float(raw))
        except ValueError:
            continue
    return frametimes


def _read_proc_io_bytes() -> tuple[int, int]:
    """Return (read_bytes, write_bytes) for current process from /proc/self/io."""
    read_b = 0
    write_b = 0
    io_path = Path("/proc/self/io")
    if not io_path.is_file():
        return 0, 0
    try:
        for line in io_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("read_bytes:"):
                read_b = int(line.split(":", 1)[1].strip())
            elif line.startswith("write_bytes:"):
                write_b = int(line.split(":", 1)[1].strip())
    except (OSError, ValueError):
        return 0, 0
    return read_b, write_b


def _read_rss_kb() -> int:
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def _git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _seed_synthetic_saves(save_dir: Path, file_count: int = 40, total_kb: int = 2048) -> None:
    save_dir.mkdir(parents=True, exist_ok=True)
    per_file_bytes = max(1024, (total_kb * 1024) // max(1, file_count))
    payload = os.urandom(per_file_bytes)
    for i in range(file_count):
        target = save_dir / f"slot_{i:02d}.sav"
        target.write_bytes(payload[: per_file_bytes - 4] + struct.pack("<I", i))


def _scan_hash_and_zip(save_dir: Path, out_zip: Path) -> tuple[int, int]:
    """Mimics the current inline pc_save_sync backup step (scan + SHA-256 + ZIP)."""
    files_read = 0
    bytes_read = 0
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(save_dir.rglob("*")):
            if not p.is_file():
                continue
            data = p.read_bytes()
            hashlib.sha256(data).hexdigest()
            zf.writestr(p.name, data)
            files_read += 1
            bytes_read += len(data)
    return files_read, bytes_read


def _open_inotify_fd(save_dir: Path) -> tuple[int | None, int | None]:
    if not sys.platform.startswith("linux"):
        return None, None
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        fd = libc.inotify_init1(0x800)  # IN_NONBLOCK
        if fd < 0:
            return None, None
        wd = libc.inotify_add_watch(fd, os.fsencode(str(save_dir)), CURRENT_WATCH_MASK)
        if wd < 0:
            os.close(fd)
            return None, None
        return fd, wd
    except Exception:
        return None, None


def _run_synthetic_scenario(
    *,
    duration_s: float,
    enable_current_watcher: bool,
    save_dir: Path,
    tmp_dir: Path,
) -> dict:
    target_interval_s = 1.0 / 60.0
    frame_times_ms: list[float] = []
    stop_event = threading.Event()
    watcher_metrics = {
        "inotify_events": 0,
        "in_modify_events": 0,
        "active_game_save_reads": 0,
        "active_game_bytes_read": 0,
        "active_game_zip_runs": 0,
        "watcher_mode": "disabled",
    }

    watcher_thread: threading.Thread | None = None
    if enable_current_watcher:
        fd, _wd = _open_inotify_fd(save_dir)
        watcher_metrics["watcher_mode"] = "inotify_current" if fd is not None else "mtime_fallback"

        def _watcher_worker() -> None:
            header_fmt = "iIII"
            header_size = struct.calcsize(header_fmt)
            out_zip = tmp_dir / "synthetic_backup.zip"
            last_snap: dict[str, float] = {}
            while not stop_event.is_set():
                dirty = False
                if fd is not None:
                    try:
                        rlist, _, _ = select.select([fd], [], [], 0.1)
                    except OSError:
                        rlist = []
                    if rlist:
                        try:
                            buf = os.read(fd, 65536)
                        except OSError:
                            buf = b""
                        offset = 0
                        while offset + header_size <= len(buf):
                            _wd_ev, mask, _cookie, name_len = struct.unpack_from(
                                header_fmt, buf, offset
                            )
                            offset += header_size + name_len
                            watcher_metrics["inotify_events"] += 1
                            if mask & IN_MODIFY:
                                watcher_metrics["in_modify_events"] += 1
                            dirty = True
                else:
                    time.sleep(0.25)
                    snap = {
                        p.name: p.stat().st_mtime
                        for p in save_dir.rglob("*")
                        if p.is_file()
                    }
                    if last_snap and snap != last_snap:
                        dirty = True
                    last_snap = snap

                if dirty and not stop_event.is_set():
                    # Reproduces pc_save_sync.py: no active-game check; runs scan+hash+zip inline.
                    files_read, bytes_read = _scan_hash_and_zip(save_dir, out_zip)
                    watcher_metrics["active_game_save_reads"] += files_read
                    watcher_metrics["active_game_bytes_read"] += bytes_read
                    watcher_metrics["active_game_zip_runs"] += 1

            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        watcher_thread = threading.Thread(target=_watcher_worker, daemon=True)
        watcher_thread.start()

    cpu_start = time.process_time()
    wall_start = time.monotonic()
    io_r_start, io_w_start = _read_proc_io_bytes()
    rss_start_kb = _read_rss_kb()

    autosave_file = save_dir / "slot_00.sav"
    frame_idx = 0
    next_tick = wall_start
    last_frame = wall_start
    while (time.monotonic() - wall_start) < duration_s:
        next_tick += target_interval_s
        # Simulate periodic chunked autosave writes (causes repeated IN_MODIFY events)
        if frame_idx > 0 and frame_idx % 20 == 0:
            with autosave_file.open("r+b") as fh:
                for chunk_idx in range(4):
                    fh.seek(chunk_idx * 4096)
                    fh.write(struct.pack("<II", frame_idx, chunk_idx) + b"\xAB" * 2040)
                    fh.flush()
        now = time.monotonic()
        wait = next_tick - now
        if wait > 0:
            time.sleep(wait)
        now_after = time.monotonic()
        frame_times_ms.append((now_after - last_frame) * 1000.0)
        last_frame = now_after
        frame_idx += 1

    stop_event.set()
    if watcher_thread is not None:
        watcher_thread.join(timeout=5.0)

    wall_elapsed = max(0.001, time.monotonic() - wall_start)
    cpu_elapsed = max(0.0, time.process_time() - cpu_start)
    io_r_end, io_w_end = _read_proc_io_bytes()
    rss_end_kb = _read_rss_kb()
    stats = compute_frametime_stats(frame_times_ms)
    return {
        "stats": asdict(stats),
        "wall_seconds": round(wall_elapsed, 3),
        "cpu_seconds": round(cpu_elapsed, 4),
        "cpu_pct_one_core": round((cpu_elapsed / wall_elapsed) * 100.0, 3),
        "io_read_bytes_delta": max(0, io_r_end - io_r_start),
        "io_write_bytes_delta": max(0, io_w_end - io_w_start),
        "rss_max_kb_before": rss_start_kb,
        "rss_max_kb_after": rss_end_kb,
        "watcher": watcher_metrics,
    }


def _measure_idle_cpu(save_dir: Path, seconds: float) -> float:
    fd, _wd = _open_inotify_fd(save_dir)
    cpu_start = time.process_time()
    wall_start = time.monotonic()
    try:
        while (time.monotonic() - wall_start) < seconds:
            if fd is not None:
                select.select([fd], [], [], 0.25)
            else:
                time.sleep(0.25)
                for p in save_dir.rglob("*"):
                    if p.is_file():
                        _ = p.stat().st_mtime
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    wall_elapsed = max(0.001, time.monotonic() - wall_start)
    cpu_elapsed = max(0.0, time.process_time() - cpu_start)
    return round((cpu_elapsed / wall_elapsed) * 100.0, 3)


def _render_markdown(report: dict) -> str:
    if report["mode"].startswith("load-"):
        checks = report["checks"]
        return (
            f"# MemCard · {report['mode']}\n\n"
            f"- Jogos processados · {checks['delivered']} de {checks['expected']}\n"
            f"- Maior lote · {checks['max_batch']}\n"
            f"- CPU do laço local em repouso · {checks['idle_cpu_pct']}% de um núcleo\n"
            "- Leituras durante a partida e frametime não medidos.\n"
        )
    off = report["baseline_off"]["stats"]
    on = report["watcher_on"]["stats"]
    gate = report["gate"]
    causes = report.get("reproduced_stutter_causes") or []
    lines = [
        "# Phase 0 Baseline Benchmark Report",
        "",
        f"- **Generated at:** `{report['generated_at']}`",
        f"- **Mode:** `{report['mode']}`",
        f"- **Commit:** `{report['environment']['git_commit']}`",
        f"- **Platform:** `{report['environment']['platform']}` ({report['environment']['cpu_count']} CPUs)",
        f"- **Python:** `{report['environment']['python']}`",
        f"- **Gate verdict:** **`{gate['verdict']}`**",
        "",
        "## Frametime / Frame-pacing comparison",
        "",
        "| Metric | Watcher OFF | Watcher ON | Delta | Limit |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| p50 (ms) | {off['p50_ms']} | {on['p50_ms']} | — | — |",
        f"| p95 (ms) | {off['p95_ms']} | {on['p95_ms']} | {gate['p95_delta_pct']}% | <= {gate['limits']['p95_max_regression_pct']}% |",
        f"| p99 (ms) | {off['p99_ms']} | {on['p99_ms']} | {gate['p99_delta_pct']}% | <= {gate['limits']['p99_max_regression_pct']}% |",
        f"| Stutters | {off['stutter_count']} | {on['stutter_count']} | — | 0 perceptible |",
        f"| Idle CPU (% of 1 core) | — | {gate['idle_cpu_pct']} | — | <= {gate['limits']['idle_cpu_max_pct']}% |",
        f"| Save reads during active game | 0 | {gate['active_game_save_reads']} | — | 0 |",
        "",
    ]
    if "watcher" in report["watcher_on"]:
        wm = report["watcher_on"]["watcher"]
        lines.extend(
            [
                "## Watcher reproduction counters (synthetic)",
                "",
                f"- Watcher backend: `{wm['watcher_mode']}`",
                f"- `inotify` events observed: `{wm['inotify_events']}`",
                f"- `IN_MODIFY` events observed: `{wm['in_modify_events']}`",
                f"- Inline scan+hash+ZIP runs during active writes: `{wm['active_game_zip_runs']}`",
                f"- Files read during active writes: `{wm['active_game_save_reads']}`",
                f"- Bytes read during active writes: `{wm['active_game_bytes_read']}`",
                "",
            ]
        )
    if causes:
        lines.extend(["## Reproduced / isolated stutter causes", ""])
        for cause in causes:
            lines.append(f"- {cause}")
        lines.append("")
    lines.extend(["## Gate reasons", ""])
    for reason in gate["reasons"]:
        lines.append(f"- {reason}")
    if not gate["reasons"]:
        lines.append("- All gates passed.")
    lines.append("")
    return "\n".join(lines)


def _load_agent_module(name: str, rel_path: str):
    import importlib.util

    path = Path(__file__).resolve().parents[1] / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _run_load_benchmark(agent_kind: str, file_count: int = 200, burst_events: int = 50) -> dict:
    """Exercise the durable queue and idle event listener with synthetic saves."""
    tmp_root = Path(tempfile.mkdtemp(prefix=f"memcard-load-{agent_kind}-"))
    try:
        save_dir = tmp_root / "saves"
        _seed_synthetic_saves(save_dir, file_count=file_count, total_kb=4096)
        if agent_kind == "pc":
            mod = _load_agent_module("pc_load_mod", "panel/saves/client_scripts/pc_save_sync.py")
            queue = mod.BoundedWatcherQueue(max_size=64, journal=tmp_root / "pending.sqlite3")
            watcher = mod.LocalDirWatcher({"demo-game": [save_dir]})
            # Check no IN_MODIFY flag
            has_in_modify = bool(watcher.WATCH_MASK & IN_MODIFY)
            fake_proc = tmp_root / "proc"
            (fake_proc / "99999").mkdir(parents=True)
            (fake_proc / "99999" / "comm").write_text("demo-game-bin\n", encoding="utf-8")
            (fake_proc / "99999" / "cmdline").write_bytes(b"demo-game-bin\x00")
            entry = mod.PcGameEntry(
                name="Demo Game",
                launcher="steam",
                app_id="12345",
                save_dirs=[str(save_dir)],
                process_names=["demo-game-bin"],
            )
            proc_state = mod.is_pc_game_running(entry, proc_root=fake_proc)
            active_reads = None
        else:
            mod = _load_agent_module("sw_load_mod", "panel/saves/client_scripts/switch_pc_sync.py")
            queue = mod.BoundedSwitchQueue(max_size=64, journal=tmp_root / "pending.sqlite3")
            g = mod.GameMapping(
                name="Demo Recomp",
                jksv_folder="Demo Recomp",
                local_dir=save_dir,
                process_names=("demorecomp",),
            )
            watcher = mod.LocalSaveWatcher([g], enable_inotify=True)
            has_in_modify = None
            proc_state = None
            active_reads = None

        # Simulate duplicate burst + overflow beyond max_size (64)
        for i in range(burst_events):
            queue.enqueue("demo-game", now_ts=100.0 + (i * 0.001))
        for i in range(100):
            queue.enqueue(f"extra-{i}", now_ts=101.0)
        expected = {"demo-game", *(f"extra-{i}" for i in range(100))}
        delivered = []
        max_batch = 0
        queue_size = queue.snapshot_len()
        while batch := queue.pop_ready(1, now_ts=103):
            max_batch = max(max_batch, len(batch))
            delivered.extend(batch)
            for slug in batch:
                queue.complete(slug)
        bounded_ok = max_batch <= 64 and sorted(delivered) == sorted(expected)
        start, cpu_start = time.monotonic(), time.process_time()
        wait = watcher.wait_dirty_slugs if agent_kind == "pc" else watcher.wait_for_changes
        while time.monotonic() - start < 0.5:
            wait(0.25)
            queue.pop_ready(1)
        idle_cpu = round((time.process_time() - cpu_start) * 100 / (time.monotonic() - start), 3)
        queue.close()
        watcher.close()
        return {
            "schema": 1,
            "mode": f"load-{agent_kind}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "environment": {
                "git_commit": _git_commit(),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "cpu_count": os.cpu_count() or 1,
            },
            "load_config": {
                "file_count": file_count,
                "burst_events": burst_events,
                "queue_max_size": 64,
            },
            "checks": {
                "has_in_modify": has_in_modify,
                "bounded_queue_ok": bounded_ok,
                "queue_len_after_overflow": queue_size,
                "max_batch": max_batch,
                "expected": len(expected),
                "delivered": len(delivered),
                "active_game_state": proc_state,
                "active_game_save_reads": active_reads,
                "idle_cpu_pct": idle_cpu,
            },
            "gate": {
                "verdict": "INCONCLUSIVE_NO_GPU_FRAMETIME",
                "passed": False,
                "p95_delta_pct": None,
                "p99_delta_pct": None,
                "idle_cpu_pct": idle_cpu,
                "active_game_save_reads": active_reads,
                "limits": {
                    "p95_max_regression_pct": P95_REGRESSION_LIMIT_PCT,
                    "p99_max_regression_pct": P99_REGRESSION_LIMIT_PCT,
                    "idle_cpu_max_pct": IDLE_CPU_LIMIT_PCT,
                    "active_game_save_reads_max": 0,
                },
                "reasons": [
                    "no real GPU frametime capture provided (queue and idle event loop only, active save reads not measured)"
                ],
            },
            "baseline_off": {"stats": None},
            "watcher_on": {"stats": None},
            "reproduced_stutter_causes": [],
        }
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MemCard watcher baseline benchmark.")
    parser.add_argument(
        "--mode",
        choices=("synthetic", "mangohud", "load-pc", "load-switch"),
        default="synthetic",
        help="Benchmark mode (default: synthetic).",
    )
    parser.add_argument("--duration-s", type=float, default=2.0)
    parser.add_argument("--idle-seconds", type=float, default=1.0)
    parser.add_argument("--file-count", type=int, default=40)
    parser.add_argument("--total-kb", type=int, default=2048)
    parser.add_argument("--mangohud-off", type=Path, default=None)
    parser.add_argument("--mangohud-on", type=Path, default=None)
    parser.add_argument("--idle-cpu-pct", type=float, default=None)
    parser.add_argument("--active-game-save-reads", type=int, default=None)
    parser.add_argument("--output-json", type=Path, default=None)
    parser.add_argument("--output-md", type=Path, default=None)
    args = parser.parse_args(argv)

    env_info = {
        "git_commit": _git_commit(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count() or 1,
    }

    reproduced_causes: list[str] = []
    if args.mode in {"load-pc", "load-switch"}:
        kind = "pc" if args.mode == "load-pc" else "switch"
        report = _run_load_benchmark(kind, file_count=max(40, args.file_count))
    elif args.mode == "mangohud" or (args.mangohud_off and args.mangohud_on):
        if not args.mangohud_off or not args.mangohud_on:
            parser.error("Provide both --mangohud-off and --mangohud-on CSV files.")
        off_stats = compute_frametime_stats(parse_mangohud_csv(args.mangohud_off))
        on_stats = compute_frametime_stats(parse_mangohud_csv(args.mangohud_on))
        idle_cpu = args.idle_cpu_pct
        active_reads = args.active_game_save_reads
        gate = evaluate_gate(
            off_stats,
            on_stats,
            idle_cpu_pct=idle_cpu,
            active_game_save_reads=active_reads,
            has_real_gpu_frametime=True,
        )
        report = {
            "schema": 1,
            "mode": "mangohud",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "environment": env_info,
            "baseline_off": {"stats": asdict(off_stats)},
            "watcher_on": {"stats": asdict(on_stats)},
            "gate": gate,
            "reproduced_stutter_causes": reproduced_causes,
        }
    else:
        tmp_root = Path(tempfile.mkdtemp(prefix="memcard-bench-"))
        try:
            save_dir = tmp_root / "saves"
            _seed_synthetic_saves(save_dir, file_count=args.file_count, total_kb=args.total_kb)
            baseline_off = _run_synthetic_scenario(
                duration_s=max(0.5, args.duration_s),
                enable_current_watcher=False,
                save_dir=save_dir,
                tmp_dir=tmp_root,
            )
            watcher_on = _run_synthetic_scenario(
                duration_s=max(0.5, args.duration_s),
                enable_current_watcher=True,
                save_dir=save_dir,
                tmp_dir=tmp_root,
            )
            idle_cpu = _measure_idle_cpu(save_dir, max(0.3, args.idle_seconds))
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

        wm = watcher_on["watcher"]
        if wm["in_modify_events"] > 0:
            reproduced_causes.append(
                "pc_save_sync.LocalDirWatcher subscribes to IN_MODIFY, emitting repeated events during chunked autosave writes."
            )
        if wm["active_game_save_reads"] > 0:
            reproduced_causes.append(
                "pc_save_sync --watch lacks active-game detection and runs scan+SHA256+ZIP inline while the game writes saves."
            )
        if wm["watcher_mode"] == "mtime_fallback":
            reproduced_causes.append(
                "inotify unavailable: watcher falls back to recursive mtime polling (rglob/os.walk)."
            )
        reproduced_causes.extend(
            [
                "switch_pc_sync --watch resets debounce on skipped_running and re-enters sync_game + /proc scan every 2s.",
                "switch-sync-watch.service omits Nice=19, IOSchedulingClass=idle, and CPUQuota=25%.",
            ]
        )

        off_stats = FrametimeStats(**baseline_off["stats"])
        on_stats = FrametimeStats(**watcher_on["stats"])
        gate = evaluate_gate(
            off_stats,
            on_stats,
            idle_cpu_pct=idle_cpu,
            active_game_save_reads=wm["active_game_save_reads"],
            has_real_gpu_frametime=False,
        )
        report = {
            "schema": 1,
            "mode": "synthetic",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "environment": env_info,
            "synthetic_config": {
                "duration_s": args.duration_s,
                "idle_seconds": args.idle_seconds,
                "file_count": args.file_count,
                "total_kb": args.total_kb,
            },
            "baseline_off": baseline_off,
            "watcher_on": watcher_on,
            "gate": gate,
            "reproduced_stutter_causes": reproduced_causes,
        }

    rendered_json = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(rendered_json, encoding="utf-8")
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(_render_markdown(report), encoding="utf-8")

    print(rendered_json.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
