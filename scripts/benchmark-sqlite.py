#!/usr/bin/env python3
"""Baseline simples de contenção SQLite para scan/download/API/job concorrentes."""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
from pathlib import Path


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="memcard-sqlite-bench-") as tmp:
        db_path = Path(tmp) / "db.sqlite3"
        init = sqlite3.connect(db_path)
        init.execute("PRAGMA journal_mode=WAL")
        init.execute("PRAGMA busy_timeout=30000")
        init.execute("CREATE TABLE benchmark (id INTEGER PRIMARY KEY, value TEXT)")
        init.commit()
        init.close()

        barrier = threading.Barrier(8)
        failures = 0
        started = time.perf_counter()

        def worker(worker_id: int) -> None:
            nonlocal failures
            conn = sqlite3.connect(db_path, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            barrier.wait()
            try:
                for index in range(250):
                    conn.execute(
                        "INSERT INTO benchmark(value) VALUES (?)",
                        (f"worker-{worker_id}-{index}",),
                    )
                    conn.commit()
            except sqlite3.OperationalError:
                failures += 1
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started

        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT COUNT(*) FROM benchmark").fetchone()[0]
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        conn.close()
        print("WAL, 8 writers, 250 commits/writer")
        print(f"elapsed={elapsed:.3f}s rows={rows} failures={failures} quick_check={quick_check}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
