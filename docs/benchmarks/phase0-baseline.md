# Phase 0 Baseline Benchmark Report

- **Generated at:** `2026-12-25T12:49:48.194854+00:00`
- **Mode:** `synthetic`
- **Commit:** `10e24a0`
- **Platform:** `Linux-7.3.10-arch1-1-x86_64-with-glibc2.44` (12 CPUs)
- **Python:** `3.14.10`
- **Gate verdict:** **`INCONCLUSIVE_NO_GPU_FRAMETIME`**

## Frametime / Frame-pacing comparison

| Metric | Watcher OFF | Watcher ON | Delta | Limit |
| --- | ---: | ---: | ---: | ---: |
| p50 (ms) | 16.666 | 16.667 | — | — |
| p95 (ms) | 16.676 | 16.677 | 0.006% | <= 2.0% |
| p99 (ms) | 16.701 | 16.705 | 0.024% | <= 3.0% |
| Stutters | 0 | 0 | — | 0 perceptible |
| Idle CPU (% of 1 core) | — | 0.019 | — | <= 0.5% |
| Save reads during active game | 0 | 400 | — | 0 |

## Watcher reproduction counters (synthetic)

- Watcher backend: `inotify_current`
- `inotify` events observed: `13`
- `IN_MODIFY` events observed: `8`
- Inline scan+hash+ZIP runs during active writes: `10`
- Files read during active writes: `400`
- Bytes read during active writes: `20971200`

## Reproduced / isolated stutter causes

- pc_save_sync.LocalDirWatcher subscribes to IN_MODIFY, emitting repeated events during chunked autosave writes.
- pc_save_sync --watch lacks active-game detection and runs scan+SHA256+ZIP inline while the game writes saves.
- switch_pc_sync --watch resets debounce on skipped_running and re-enters sync_game + /proc scan every 2s.
- switch-sync-watch.service omits Nice=19, IOSchedulingClass=idle, and CPUQuota=25%.

## Gate reasons

- active_game_save_reads=400 (must be 0 during gameplay)
- no real GPU frametime capture provided (synthetic pacing only)
