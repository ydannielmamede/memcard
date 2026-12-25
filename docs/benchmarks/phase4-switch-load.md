# Phase 0 Baseline Benchmark Report

- **Generated at:** `2026-12-25T13:13:07.011471+00:00`
- **Mode:** `load-switch`
- **Commit:** `3cf07b9`
- **Platform:** `Linux-7.3.10-arch1-1-x86_64-with-glibc2.44` (12 CPUs)
- **Python:** `3.14.10`
- **Gate verdict:** **`INCONCLUSIVE_NO_GPU_FRAMETIME`**

## Frametime / Frame-pacing comparison

| Metric | Watcher OFF | Watcher ON | Delta | Limit |
| --- | ---: | ---: | ---: | ---: |
| p50 (ms) | 0 | 0 | — | — |
| p95 (ms) | 0 | 0 | 0.0% | <= 2.0% |
| p99 (ms) | 0 | 0 | 0.0% | <= 3.0% |
| Stutters | 0 | 0 | — | 0 perceptible |
| Idle CPU (% of 1 core) | — | 0.021 | — | <= 0.5% |
| Save reads during active game | 0 | 0 | — | 0 |

## Gate reasons

- no real GPU frametime capture provided (load harness validates queue/deferral/idle CPU only)
