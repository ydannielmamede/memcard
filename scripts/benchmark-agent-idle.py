#!/usr/bin/env python3
"""Measure the real Linux --watch processes against temporary local rclone roots."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

AGENTS = Path(__file__).resolve().parents[1] / "panel/saves/client_scripts"


def sample(process, status):
    if process.poll() is not None:
        raise RuntimeError(f"Agente encerrou com código {process.returncode}")
    proc = Path("/proc") / str(process.pid)
    # utime, stime, cutime, cstime include waited children such as rclone.
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    cpu = sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")
    rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    children = 0
    for task in (proc / "task").glob("*/children"):
        try:
            for pid in task.read_text().split():
                fields = (Path("/proc") / pid / "statm").read_text().split()
                children += int(fields[1]) * os.sysconf("SC_PAGE_SIZE")
        except (FileNotFoundError, ProcessLookupError):
            continue
    return cpu, rss, children, status.stat().st_mtime_ns


def measure(agent, root, seconds, games, polling):
    root.mkdir()
    remote = root / "remote"
    saves = root / "local"
    state = root / "state"
    status = state / "watcher-status.json"
    remote.mkdir()
    saves.mkdir()
    pc = agent == "pc_save_sync"
    library = []
    for index in range(games):
        name = f"Demo{index}"
        (remote / name).mkdir()
        folder = saves / name
        folder.mkdir()
        library.append({"name": name, "save_dirs": [str(folder)]} if pc else {
            "name": name, "local_dir": str(folder), "jksv_folder": name,
        })
    config = root / "config.json"
    config.write_text(json.dumps({
        "remote": str(remote) + "/", "state_dir": str(state), "games": library,
        "auto_update": False, "auto_wrap": False, "auto_wrap_desktop": False,
        "auto_scan_mounted_drives": False, "auto_discover_recomps": False,
    }))
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "RCLONE_CONFIG": str(root / "rclone.conf")}
    cmd = [sys.executable, str(AGENTS / f"{agent}.py"), "--config", str(config), "--watch"]
    if polling:
        cmd.append("--no-inotify")
    if not pc:
        cmd.append("--no-remote-config")
    launch = time.monotonic()
    with (root / "log").open("w") as log:
        process = subprocess.Popen(cmd, env=env, cwd=root, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 30
            while not status.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError((root / "log").read_text()[-1000:])
                time.sleep(0.1)
            start = time.monotonic()
            initial_cpu, peak, children_peak, stamp = sample(process, status)
            total_peak = peak + children_peak
            changes = 0
            while time.monotonic() - start < seconds:
                time.sleep(0.25)
                cpu, rss, children, new_stamp = sample(process, status)
                children_peak = max(children, children_peak)
                total_peak = max(total_peak, rss + children)
                peak = max(peak, rss)
                changes += new_stamp != stamp
                stamp = new_stamp
            elapsed = time.monotonic() - start
            return {
                "agent": agent, "games": games,
                "startup_observed_s": round(start - launch, 3),
                "children_peak_sampled_rss_MB": round(children_peak / 1e6, 2),
                "total_peak_sampled_rss_MB": round(total_peak / 1e6, 2),
                "seconds": round(elapsed, 3),
                "cpu_pct_one_core_including_waited_children": round(100 * (cpu - initial_cpu) / elapsed, 3),
                "agent_peak_sampled_rss_MB": round(peak / 1e6, 2),
                "observed_status_rewrites": changes,
                "backend": json.loads(status.read_text()).get("watcher_backend"),
            }
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60, help="Sample duration per agent")
    parser.add_argument("--games", type=int, default=1)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--polling", action="store_true")
    args = parser.parse_args()
    if args.games < 1 or args.runs < 1:
        parser.error("Use pelo menos uma rodada e um jogo.")
    if args.seconds < 1 or not sys.platform.startswith("linux") or not shutil.which("rclone"):
        parser.error("Use Linux com rclone e pelo menos um segundo por agente.")
    with tempfile.TemporaryDirectory(prefix="memcard-idle-") as tmp:
        for run in range(1, args.runs + 1):
            for agent in ("pc_save_sync", "switch_pc_sync"):
                root = Path(tmp) / f"{agent}-{run}"
                result = measure(agent, root, args.seconds, args.games, args.polling)
                print(json.dumps(dict(result, run=run)), flush=True)


if __name__ == "__main__":
    main()
