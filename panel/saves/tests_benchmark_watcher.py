from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path
from unittest import TestCase

BENCH_PATH = Path(__file__).resolve().parents[2] / "scripts" / "benchmark-watcher.py"


def _load_benchmark_module():
    spec = importlib.util.spec_from_file_location("benchmark_watcher", BENCH_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class BenchmarkWatcherTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = _load_benchmark_module()

    def test_percentiles_and_stats(self):
        samples = [float(i) for i in range(1, 101)]
        stats = self.bench.compute_frametime_stats(samples)
        self.assertEqual(stats.samples, 100)
        self.assertAlmostEqual(stats.p50_ms, 50.5, places=3)
        self.assertAlmostEqual(stats.p95_ms, 95.05, places=2)
        self.assertAlmostEqual(stats.p99_ms, 99.01, places=2)
        self.assertEqual(stats.max_ms, 100.0)

    def test_gate_passes_only_within_all_real_limits(self):
        off = self.bench.FrametimeStats(100, 16.0, 18.0, 20.0, 22.0, 0)
        on_ok = self.bench.FrametimeStats(100, 16.1, 18.3, 20.5, 22.4, 0)
        res = self.bench.evaluate_gate(
            off,
            on_ok,
            idle_cpu_pct=0.2,
            active_game_save_reads=0,
            has_real_gpu_frametime=True,
        )
        self.assertEqual(res["verdict"], "PASS")
        self.assertTrue(res["passed"])

    def test_gate_rejects_p95_p99_idle_cpu_and_active_reads(self):
        off = self.bench.FrametimeStats(100, 16.0, 18.0, 20.0, 22.0, 0)
        on_bad_p95 = self.bench.FrametimeStats(100, 16.0, 18.5, 20.0, 22.0, 0)
        self.assertEqual(
            self.bench.evaluate_gate(
                off,
                on_bad_p95,
                idle_cpu_pct=0.1,
                active_game_save_reads=0,
                has_real_gpu_frametime=True,
            )["verdict"],
            "FAIL",
        )

        on_bad_p99 = self.bench.FrametimeStats(100, 16.0, 18.0, 20.8, 22.0, 0)
        self.assertEqual(
            self.bench.evaluate_gate(
                off,
                on_bad_p99,
                idle_cpu_pct=0.1,
                active_game_save_reads=0,
                has_real_gpu_frametime=True,
            )["verdict"],
            "FAIL",
        )

        self.assertEqual(
            self.bench.evaluate_gate(
                off,
                off,
                idle_cpu_pct=0.6,
                active_game_save_reads=0,
                has_real_gpu_frametime=True,
            )["verdict"],
            "FAIL",
        )

        self.assertEqual(
            self.bench.evaluate_gate(
                off,
                off,
                idle_cpu_pct=0.1,
                active_game_save_reads=1,
                has_real_gpu_frametime=True,
            )["verdict"],
            "FAIL",
        )

    def test_gate_never_passes_without_real_gpu_frametime(self):
        off = self.bench.FrametimeStats(100, 16.0, 18.0, 20.0, 22.0, 0)
        res = self.bench.evaluate_gate(
            off,
            off,
            idle_cpu_pct=0.05,
            active_game_save_reads=0,
            has_real_gpu_frametime=False,
        )
        self.assertEqual(res["verdict"], "INCONCLUSIVE_NO_GPU_FRAMETIME")
        self.assertFalse(res["passed"])

    def test_parse_mangohud_csv(self):
        with tempfile.TemporaryDirectory() as td:
            csv_file = Path(td) / "run.csv"
            csv_file.write_text(
                "os,cpu,gpu\nLinux,CPU,GPU\nfps,frametime,cpu_load\n60,16.6,10\n59,17.2,12\n",
                encoding="utf-8",
            )
            samples = self.bench.parse_mangohud_csv(csv_file)
            self.assertEqual(samples, [16.6, 17.2])

    def test_load_delivers_every_game_without_inventing_gameplay_metrics(self):
        for kind in ("pc", "switch"):
            report = self.bench._run_load_benchmark(kind, file_count=40)
            self.assertTrue(report["checks"]["bounded_queue_ok"])
            self.assertEqual(report["checks"]["delivered"], 101)
            self.assertEqual(report["checks"]["max_batch"], 64)
            self.assertIsNone(report["checks"]["active_game_save_reads"])
            self.assertFalse(report["gate"]["passed"])
            self.assertIn("101 de 101", self.bench._render_markdown(report))

    def test_real_frames_cannot_pass_without_measured_reads(self):
        stats = self.bench.FrametimeStats(100, 16.0, 18.0, 20.0, 22.0, 0)
        gate = self.bench.evaluate_gate(
            stats, stats, idle_cpu_pct=0.01, active_game_save_reads=None, has_real_gpu_frametime=True,
        )
        self.assertFalse(gate["passed"])
