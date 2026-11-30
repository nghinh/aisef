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
| `run3_stopped/` | `RELEASES`, RULE-2 order (`EXECUTION-ORDER-RULE2.json`) | 1,834 s | stopped by the monitor at 8/92: the host was loaded by other work (load up to 41, test files 2-8x slower) and the monitor's per-file estimate mixed PASS and FAIL rows. Nothing was written to the record. |
| `releases.*` | `RELEASES`, RULE-2 order, quiet host | 3,892 s | 85 KILLED / 7 SURVIVED; 74 KILLED -> KILLED, 11 SURVIVED -> KILLED (all by `tests/v2/test_pe8_cr8_compat.py`), 7 SURVIVED -> SURVIVED, 0 KILLED -> SURVIVED; T0 PASS on all 7 kill files |

The `_watch` entry: `measured_on` `df4fde2c`, `dirty` false, 6 kill files, supersedes entry 173. The `RELEASES` entry:
`measured_on` `8f2fa820`, `dirty` false, 7 kill files, `execution_order` stamped with the table committed at that
commit; its 7 survivors are the 7 rows of release 2.2.0 that only `load_for_release` reads (no production caller),
exactly the set the null-controlled diagnostic predicted.

Worker-time accounting (seconds): mutant diagnostics 1,394.7 (including review re-runs); run 1 1,652; `_watch`
2,958; run 3 1,834; `RELEASES` 3,892 — 11,730.7 s = 3.26 worker-hours. The monitor's conservative figure adds
1,071.4 s for every other host process whose command line matched `mutation.py --run-affected` (agents' searches; no
clone's record was written, so they were not runners): 12,802 s = 3.56 worker-hours. Cap: 4.5. The two stopped runs
cost 3,486 s; neither wrote anything.
