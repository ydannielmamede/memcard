#!/usr/bin/env python3
"""Measure the real Linux --watch processes against temporary local rclone roots."""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1] / "panel/saves/client_scripts"


def desktop_sample(pid):
    """Read only resource counters. Do not collect file names, arguments or window titles."""
    root = Path("/proc") / str(pid)
    if (root / "comm").read_text().strip() != "memcard-desktop" or root.stat().st_uid != os.getuid():
        raise RuntimeError("Use o PID do MemCard Desktop desta sessão.")
    pending = [root]
    seen = set()
    total = cpu = parent = 0
    while pending:
        proc = pending.pop()
        if proc in seen:
            continue
        seen.add(proc)
        try:
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        cpu += sum(map(int, fields[11:15]))
        resident = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
        total += resident
        if proc == root:
            parent = resident
        for task in (proc / "task").glob("*/children"):
            try:
                pending.extend(Path("/proc") / child for child in task.read_text().split())
            except (FileNotFoundError, ProcessLookupError):
                continue
    return cpu / os.sysconf("SC_CLK_TCK"), parent, total


def measure_desktop(pid, seconds):
    start = time.monotonic()
    initial, parent, total = desktop_sample(pid)
    children = total - parent
    while time.monotonic() - start < seconds:
        time.sleep(0.25)
        cpu, rss, combined = desktop_sample(pid)
        parent = max(parent, rss)
        total = max(total, combined)
        children = max(children, combined - rss)
    elapsed = time.monotonic() - start
    return {
        "agent": "desktop", "seconds": round(elapsed, 3),
        "parent_peak_sampled_rss_MB": round(parent / 1e6, 2),
        "children_peak_sampled_rss_MB": round(children / 1e6, 2),
        "total_peak_sampled_rss_MB": round(total / 1e6, 2),
        "cpu_pct_one_core": round(100 * (cpu - initial) / elapsed, 3) if cpu >= initial else None,
    }


def sample(process, status=None):
    if process.poll() is not None:
        raise RuntimeError(f"Agente encerrou com código {process.returncode}")
    proc = Path("/proc") / str(process.pid)
    # utime, stime, cutime, cstime include waited children such as rclone.
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    cpu = sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")
    rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    children = 0
    pending = [proc]
    seen = {proc}
    while pending:
        for task in (pending.pop() / "task").glob("*/children"):
            try:
                pids = task.read_text().split()
            except (FileNotFoundError, ProcessLookupError):
                continue
            for pid in pids:
                path = Path("/proc") / pid
                if path in seen:
                    continue
                seen.add(path)
                try:
                    pages = (path / "statm").read_text().split()
                    children += int(pages[1]) * os.sysconf("SC_PAGE_SIZE")
                    pending.append(path)
                except (FileNotFoundError, ProcessLookupError):
                    continue
    return cpu, rss, children, status.stat().st_mtime_ns if status else None


@contextmanager
def local_webdav(root, enabled):
    """Serve only this test's synthetic files on an ephemeral loopback port."""
    if not enabled:
        yield None
        return
    log = root / "webdav.log"
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "RCLONE_CONFIG": str(root / "server.conf")}
    with log.open("w") as output:
        server = subprocess.Popen([
            "rclone", "serve", "webdav", str(root / "remote"),
            "--addr", "127.0.0.1:0", "--log-level", "INFO",
        ], stdout=output, stderr=output, env=env)
        try:
            deadline = time.monotonic() + 10
            while server.poll() is None and time.monotonic() < deadline:
                found = re.search(r"http://127\.0\.0\.1:([1-9]\d*)", log.read_text())
                if found:
                    yield found.group()
                    return
                time.sleep(0.1)
            raise RuntimeError(log.read_text()[-500:])
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def measure(agent, root, seconds, games, polling, webdav=False, maintenance=False):
    root.mkdir()
    remote = root / "remote"
    saves = root / "local"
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
    with local_webdav(root, webdav) as url:
        return run_agent(agent, root, seconds, polling, library, url, maintenance)


def run_agent(agent, root, seconds, polling, library, url, maintenance):
    status = root / "state/watcher-status.json"
    if url:
        (root / "rclone.conf").write_text(f"[test]\ntype = webdav\nurl = {url}/\nvendor = other\n")
    config = root / "config.json"
    config.write_text(json.dumps({
        "remote": "test:" if url else str(root / "remote") + "/",
        "state_dir": str(root / "state"), "games": library,
        "auto_update": maintenance, "auto_wrap": False, "auto_wrap_desktop": False,
        "auto_scan_mounted_drives": False, "auto_discover_recomps": False,
    }))
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "RCLONE_CONFIG": str(root / "rclone.conf")}
    cmd = [sys.executable, str(AGENTS / f"{agent}.py"), "--config", str(config), "--watch"]
    if polling:
        cmd.append("--no-inotify")
    if agent != "pc_save_sync" and not maintenance:
        cmd.append("--no-remote-config")
    launch = time.monotonic()
    with (root / "log").open("w") as log:
        process = subprocess.Popen(cmd, env=env, cwd=root, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + max(30, len(library))
            startup_peak = 0
            while not status.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError((root / "log").read_text()[-1000:])
                _, resident, children, _ = sample(process)
                startup_peak = max(startup_peak, resident + children)
                time.sleep(0.025)
            start = time.monotonic()
            initial_cpu, peak, children_peak, stamp = sample(process, status)
            initial_peak = total_peak = peak + children_peak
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
                "agent": agent, "games": len(library), "destination": "webdav" if url else "local",
                "maintenance": maintenance, "polling": polling,
                "startup_cpu_s": round(initial_cpu, 3),
                "startup_total_peak_sampled_rss_MB": round(max(startup_peak, initial_peak) / 1e6, 2),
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
    parser.add_argument("--desktop-pid", type=int, help="Measure just this running MemCard Desktop and its descendants")
    parser.add_argument("--games", type=int, default=1)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--maintenance", action="store_true", help="Enable remote config and agent update checks")
    parser.add_argument("--webdav", action="store_true", help="Run a disposable loopback WebDAV server")
    parser.add_argument("--polling", action="store_true")
    args = parser.parse_args()
    if args.games < 1 or args.runs < 1:
        parser.error("Use pelo menos uma rodada e um jogo.")
    if args.seconds < 1 or not sys.platform.startswith("linux") or not shutil.which("rclone"):
        parser.error("Use Linux com rclone e pelo menos um segundo por agente.")
    if args.desktop_pid is not None:
        for run in range(1, args.runs + 1):
            print(json.dumps(dict(measure_desktop(args.desktop_pid, args.seconds), run=run)), flush=True)
        return
    with tempfile.TemporaryDirectory(prefix="memcard-idle-") as tmp:
        for run in range(1, args.runs + 1):
            for agent in ("pc_save_sync", "switch_pc_sync"):
                root = Path(tmp) / f"{agent}-{run}"
                result = measure(agent, root, args.seconds, args.games, args.polling, args.webdav, args.maintenance)
                print(json.dumps(dict(result, run=run)), flush=True)


if __name__ == "__main__":
    main()
