# F5 registry batch 2 — re-measurement evidence (owner ruling 2026-11-30, workstream B)

Registry commit `df4fde2c` (one `V23_KILL_APPEND` line for `aisef2/probe/process_effect.py::_watch`; behavioural
`::RELEASES` assertions in `tests/v2/test_pe8_cr8_compat.py`). Cap: 4.5 aggregate worker-hours, diagnostics included.
Every run is the engine's own `mutation.py --run-affected` in a clean clone of `integ/pe8-batch1` at the registry
commit (`remeasure2.sh`, guarded PATH without `opencode`), watched by `budget_monitor2.py` (30 s samples from launch;
stops the runner before the cap). `<SCRATCH>` stands for the local scratch directory.

| Run | Targets | Wall | Outcome |
|---|---|---|---|
| `run1_stopped/` | `_watch` + `RELEASES`, declared order | 1,652 s | stopped by the monitor at 3/148 mutants: classification ran ~2x slower on a loaded host and the projection reached the cap. Nothing was written to the record. |
| `watch.*` | `_watch` alone, declared order | 2,958 s | 56/56 KILLED; 7 SURVIVED -> KILLED, all by `tests/v2/test_pe8_deadline_integrity_kills.py`; T0 PASS on all 6 kill files |

The `_watch` entry: `measured_on` `df4fde2c`, `dirty` false, 6 kill files, supersedes entry 173.

Worker-time accounting (seconds): mutant diagnostics before any run 1,057.2; run 1 1,652; `_watch` run 2,958.
The monitor's conservative total, 6,438.2, also counts every other host process whose command line matched
`mutation.py --run-affected` (up to 5 at once, intermittently, 20:16-20:35); no clone's record was written by
any of them, so they were not runners, but the cap is enforced on the conservative figure.
