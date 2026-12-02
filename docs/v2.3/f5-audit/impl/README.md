# F5 registry batch — implementation and RELEASES re-measurement evidence

Owner authorization "F5 REGISTRY BATCH IMPLEMENTATION" (2026-11-30) and the follow-up directive
"CONTINUE GO, WITH IMMEDIATE RESOURCE-BUDGET VERIFICATION" (2026-11-30). Frozen BASE `2682d1ba`.
Registry commit `3d5f380e`. Everything here is local; nothing was pushed.

## What changed

One line in `validation/v2/mutation.py` (`V23_KILL_APPEND`), exact diff in `applied.diff`:

    "aisef2/app/bundle_cli.py::RELEASES": ["tests/v2/test_pe8_cr8_compat.py"],

plus the closure-control test `tests/v2/test_v23_releases_closure_control.py`.
`control_RED.txt` is that test before the line (1 failure, naming `test_pe8_cr8_compat.py`);
`control_GREEN.txt` is it after (6/6).

## Cheap gates (before any mutation compute)

| Gate | Result | File |
|---|---|---|
| Registry sweep, 996 targets | 1 kill set changed (`::RELEASES`, 6 → 7 files, none removed) | `gate_compare_wt.json` |
| 180 committed round entries | admissibility and `target_problems` unchanged for all 180 | `gate_compare_wt.json` |
| 11 regression modules | 212 tests, all OK | `reg_*.txt`, `regress.launch` |
| Mutant identity | 92 mutants at `3d5f380e` = BASE regeneration = campaign entry, same order | `mutant_digests.json` |

## Re-measurement of `aisef2/app/bundle_cli.py::RELEASES`

Engine runner (`mutation.py --run-affected`, `remeasure_releases.sh`), one serial runner, guarded PATH
(no `opencode`). T0 runs on the null render; every KILLED carries the bracket
null PASS, null PASS, mutant FAIL (same failure) — a rewrite-sensitive failure cannot be counted.

| | Campaign entry (`d638ed00…`) | This entry (`023478bc…`) |
|---|---|---|
| Kill files | 6 | 7 |
| KILLED | 66 | 74 |
| SURVIVED | 26 | 18 |
| TIMEOUT | 0 | 0 |
| INVALID (INFRA / NOT_RUN / error) | 0 | 0 |

Transitions: 66 KILLED → KILLED (all 66 by the same file as before), 8 SURVIVED → KILLED,
18 SURVIVED → SURVIVED, 0 KILLED → SURVIVED. `measured_on` = `3d5f380e`, `identity.dirty` = false,
`runner_sha256` = `9c17bc12…`. All 18 gates of `verify_entry.py` pass (`verify_report.json`).

The 8 new kills are all by `tests/v2/test_pe8_cr8_compat.py`, each 6 legacy files PASS first:

| Mutant | First failure |
|---|---|
| `L132 string '2.2.0' emptied` (confirmed in the pilot) | `KeyError` in `test_historical_v22_bundle_is_refused_…` |
| `L132 string 'f31a4602…' emptied` (confirmed in the pilot) | `MigrationError` in `test_load_for_release_verifies_the_historical_v22_bundle_for_identity` |
| `L133 dict entry 3 dropped` | `ContractError` in `test_historical_v22_bundle_is_refused_…` |
| `L136 SubjectKind.PROCESS_EFFECT->` `PYTHON_CALLABLE`, `CLI_INVOCATION`, `HTTP_ROUTE`, `FILE_ARTIFACT` (4) | `ContractError`, same test |
| `L136 string 'probe.process_effect' emptied` | `AssertionError` in `test_the_bump_moved_the_capability_identity` |

The 18 that still survive are all in the `2.2.0` release's three other probe rows
(`file_artifact` L133, `python_callable_v2` L134, `cli_invocation` L135): 3 `dict entry dropped`,
12 `SubjectKind` swaps, 3 probe-id strings emptied. They remain unaudited survivors; no disposition
is proposed or promoted here.

## Compute actually used (ceiling: 4 aggregate worker-hours)

| Item | Seconds | Worker-hours |
|---|---|---|
| Runner, start 07:11:51 → end 10:35:04 (+07), classification and T0 included | 12,193 | 3.387 |
| Waiver diagnostic (below) | 85 | 0.024 |
| **Charged to the ceiling** | **12,278** | **3.411** |

Concurrency was 1 runner for the whole run (388 samples at 30 s, `budget_samples.jsonl`); wall time
equals worker time. `budget_monitor.py` integrated worker-seconds and would have stopped the runner
on a projection above 14,220 s. The projection peaked at 14,209 s at 07:42:09 (15 mutants done,
noisy early ratios) — 11 s under that threshold — then settled near 12,400 s. The first ten minutes
of the run (07:11–07:21) predate the monitor; the wrapper's own start/end stamps cover them.
`partial_manifest.json` is the resumable manifest the monitor kept (final state: 92 done, 0 pending).

Not charged to the ceiling: the cheap gates above (minutes), `verify_entry.py`, the snapshots.

## The two closure-control waivers (A03, T03b)

`tests/v2/test_v21_kills3_A03.py` and `tests/v2/test_v21_kills3_T03b.py` read `bundle_cli.RELEASES`
but are not in the `::RELEASES` kill set. The control test waives them explicitly and the waiver
holds only while the registry declares each of them for `aisef2/app/bundle_cli.py::migrate`
(`test_a_waiver_holds_only_while_the_registry_backs_it`).

- Why `::migrate` is the right home: both pin `migrate`'s refusal (A03 pins `migrate [74]`). They
  read the table only for its release names, to assert the refusal text names every release tried;
  T03b also patches a second entry in to exercise `migrate`'s release loop. The table is their
  input, `migrate` is their subject.
- Why no further `::RELEASES` registration: measured, not assumed. `waiver_diag.py` ran both files
  against all 26 campaign survivors with null-render controls (`waiver_diag_report.json`).
  A03 kills 0 of 26. T03b kills 1 of 26 — `L132 string '2.2.0' emptied`, which
  `test_pe8_cr8_compat.py` already kills. Neither kills any of the 18 remaining survivors.
  Registering them would add about 2.6 s per mutant and no kill.

This diagnostic is not record evidence: it wrote nothing to `MUTATION.json` and changed no registry.

## Two different currencies — do not conflate

| Layer | What the one-line edit did | Evidence |
|---|---|---|
| Round-v2.3 entries (`v23_admissible`) | Nothing to the other 180 entries. The `::RELEASES` entry is superseded by the new one. | `gate_compare_measure.json` |
| Legacy reuse (`impact.classify`, calibration basis) | Rule R6: any module-level edit of `mutation.py` invalidates all 496 `VERIFIED_REUSE` targets (12,083 mutants). | `../batch/calib_C0.txt`, `../batch/calib_C3.txt` (same `mutation.py` bytes, `9c17bc12…`) |
| Legacy reuse, release basis (v2.2.0) | No change: 0 `VERIFIED_REUSE` before and after (671 INVALIDATED, 324 UNRESOLVED). | `../batch/calib_REL.txt` |

The R6 invalidation is a property of the legacy-reuse layer. It does not make any round-v2.3
observation stale and it was not treated as a reason to re-measure anything else.

## Reproduce

    validation/v2/mutation.py --run-affected "aisef2/app/bundle_cli.py::RELEASES"   # at 3d5f380e, clean tree
    docs/v2.3/f5-audit/impl/verify_entry.py                                          # gates on the entry
    docs/v2.3/f5-audit/impl/gates.py snapshot OUT.json ; gates.py compare A B        # registry + record parity

The scripts carry the scratch paths they ran with; adjust `SC`/`IW` to re-run elsewhere.
`snap_before.json` was taken at `c0d69d4c`, `snap_after_measure.json` at `3d5f380e` with the new
entry still uncommitted (hence its one `I7 … uncommitted` line, which the evidence commit resolves).

## Errata and final verification (appended 2026-11-30; nothing above is rewritten)

Corrections to the text above. No measured value changes.

1. **Budget projection.** The true maximum was 14,295 s at 07:35:38 (1 mutant done), above the 14,220 s stop
   threshold; three samples exceeded it while the stop rule was not yet armed (it arms at 3 mutants done).
   14,209 s at 07:42:09 is the peak among armed samples only. The projection did not "settle near 12,400 s": it is
   a sawtooth (the in-progress mutant's elapsed time is scaled by the mutants remaining), 12,347–14,209 s after 15
   done, median 12,621 s. The cause is that formula, not "noisy early ratios". The monitor's first sample is
   07:21:04; one runner for 07:11:51–07:21:04 rests on the wrapper launching exactly one, not on samples.
   Compute actually used is unaffected: 12,193 s + 85 s = 3.411 worker-hours.
2. **Runner exit code.** `remeasure.launch` records `rc=1`: the trailing `check()` of `--run-affected`, expected
   while qualification is red. It is not a measurement failure.
3. **T03b waiver rationale.** T03b does more than read release names: it clones `RELEASES["2.0.0"]` into a third
   entry `alias` and asserts the literal key list `["2.0.0", "2.2.0", "alias"]`. The waiver stands on the
   measurement (1 of 26, already killed by `test_pe8_cr8_compat.py`), not on the description given above.
4. **Release basis "before and after".** `../batch/calib_REL.txt` is one classification, at `d17a901f` (before the
   line). The "after" half is inferred from `--affected` listing the same 671 lines before and after
   (`../batch/pref_before.txt`, `../batch/pref_after.txt`); no second classification was run.
5. **How the 8 new kills fail.** 5 as `ContractError` raised inside the test's own fixture (`_bundle`), 1 as
   `KeyError` at the test's own table lookup, 1 as the product's `MigrationError`, 1 as an `AssertionError`. All
   eight carry the null bracket; seven fail by an uncaught exception (six of those raised on the test side),
   one by an assertion.
6. **Guarded PATH.** It has no `opencode`. It does have a `claude` binary; the comment in `runmod.sh` says neither.
7. **`verify_entry.py`.** Its mutant-identity gate compares descriptions. The byte-level proof is the equal
   `identity.generator.mutated_slices_sha` of record entries 64 and 180. Re-run after the evidence commit, 16 of 18
   gates pass; the two that fail compare against HEAD and an uncommitted record, which no longer hold by design.
8. **Commit messages.** `3d5f380e` says "ruff check clean": true for the files it changed, but whole-tree
   `ruff check .` was red on 8 findings from earlier local commits, fixed separately in `a202bdc3`. It also says
   the line is "inert for currency until re-measured": true for the round-v2.3 layer only (rule R6, table above).
   The control test's docstring says the registration "kills two" mutants; the measured number is 8.
9. **Local paths.** Several files in this directory embed the local scratch path. Sanitise before any push.

Final verification at `a202bdc3` (tree `34e395e7`), one run, not repeated:

| Check | Result |
|---|---|
| Full suite, CI parity (`owned_run.py` + `unittest discover -s tests -q`), clean clone | exit 0; ran 8,938; 0 failures, 0 errors; 151 skipped; 1 expected failure; 5,517 s (10:45–12:17 +07) |
| Same suite at BASE `2682d1ba` | exit 0; ran 8,918; 151 skipped; 1 expected failure; 5,357 s |
| Discovery | 8,942 ids against 8,922; the 20 added are `test_pe8_deadline_integrity_kills` (14) and `test_v23_releases_closure_control` (6); none removed |
| Clone after the suite | clean; nothing written under `closure-evidence/` |
| Registry and record parity, `c0d69d4c` → `a202bdc3` | 996 targets swept, 1 kill set changed, 180 earlier entries unchanged (`gate_compare_final.json`; regenerate the snapshot with `gates.py snapshot`) |
| `mutation.py --check` | exit 1, 125 FAIL lines (`final_check.txt`): 121 "target changed" and 4 "no mutation result" |

The 121 are 21 targets whose only problem is unaudited survivors (`bundle_cli.py` 16, `process_effect.py` 3,
`bundle.py` 2), 36 with a stale entry (`run.py` 25, `story_runner.py` 11) and 64 with no round entry
(`old_path_audit.py` 33, `format3.py` 19, `event.py` 9, `terminal_state.py` 2, `story_state.py` 1). The 4 are
`transitions.py::STORY`, `WITHIN`, `RUN`, `symbol_of`.

Diagnostic only, nothing written and nothing registered: `mutation.py t0 "aisef2/probe/process_effect.py::_watch"
--tests tests/v2/test_pe8_deadline_integrity_kills.py` passes T0 on the null render (14 tests).
