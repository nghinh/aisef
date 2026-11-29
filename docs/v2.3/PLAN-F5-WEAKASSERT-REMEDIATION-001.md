# PLAN — test-strengthening for the 60 WEAK_ASSERT survivors (owner ruling 2026-11-29 §5)

Status: **PLAN (no test edited, no registry touched).** BASE `2682d1ba`; the 60 survivors and their
per-mutant rationales are in `docs/v2.3/f5-audit/disposition.json`.

## The cost structure that dictates the strategy (measured, not assumed)

`v23_admissible` pins every measured entry to the **recorded bytes of each kill file**
(`identity.kill_files[rel]` vs the live tree). Editing an existing kill file therefore
immediately invalidates every target that recorded it — measured blast radius on the fresh
129-target evidence:

| kill file (edit candidate) | targets invalidated | mutants to re-measure |
|---|--:|--:|
| `tests/v2/test_v21_identity.py` | **108** | **3,090** |
| `tests/v2/test_v21_continue_integrity.py` | 32 | 1,497 |
| `tests/v2/test_v21_review.py` / `_continue_usage` / `_bundle_tools` | 30 each | 1,447 each |
| `tests/v2/test_v21_migrate_semantics.py` | 21 | 1,062 |
| (editing every file the 60 WA survivors' kill sets cite) | **129** | **3,599** |

Additionally, **any** change to `validation/v2/mutation.py` (the registry) fails every runner-2
kill-file observation's reuse check (`impact.admissible`: "it was not run by head's runner",
`validation/v23/impact.py:866`) — the owner-anticipated broad invalidation.

## Strategy: ADDITIVE new kill files now; ONE batched registry change later

1. **W-A (additive, zero invalidation now):** write NEW precise kill-test files
   (`tests/v2/test_f5_wa_kills_<cluster>.py`), red-before/green-after verified standalone
   against the exact surviving mutants (generator-materialized, same harness as
   `test_pe8_deadline_integrity_kills.py`). A new file appears in no recorded `kill_files`,
   so nothing currently MEASURED becomes stale.
2. **W-B (one batched registry change):** register the new files via `V23_KILL_APPEND`
   **together with** the deadline-integrity file (ruling §4) and the RELEASES closure fix
   (ruling §3) — ONE `mutation.py` edit, ONE re-measurement wave, preceded by the empirical
   impact-classify experiment that measures the exact invalidation set (package item F).

## Clusters (grouped by target/kill-set closure)

| batch | targets | WA survivors | mutants to re-measure at W-B | what the new tests pin |
|---|---|--:|--:|---|
| WA-1 `RELEASES` row | `bundle_cli.py::RELEASES` | 24 | 92 | the full 2.2.0 matrix row: every probe id string, digest, capability version, `SubjectKind` binding and dict entry (exact equality, not label-iteration) — extends the `test_pe8_cr8_compat.py` idiom |
| WA-2 ledger text | `_authentic` 15, `_ground` 5, `_journal` 5, `_closed` 1, `exposure_of` 2 | 28 | 152 | exact refusal/exposure messages, exact set/ordering, boundary rows the b1gap files exercise but under-assert |
| WA-3 CLI surface | `migrate` 5, `seal` 1 | 6 | 398 | exact stderr/stdout fragments and ordering the mutants empty or reorder |
| WA-4 shape text | `bundle.py::shape_problems` | 2 | 114 | the exact `(it holds [...])` parenthetical and sorted key order of the held-keys refusal |
| **total** | 9 targets | **60** | **776** (worst case if each target re-measured once) | |

Expected W-B re-measurement, at the measured campaign rate (3,599 mutants / 77.1 worker-hours
≈ 46.7 mutants/wh): **776 mutants ≈ 16.6 worker-hours ≈ ~4.2 h wall on 4 workers** — *if* the
registry change's invalidation is contained to the targets whose kill sets changed. If the
empirical impact experiment shows the runner-sha change invalidates all 133 (3,793 mutants),
the wave is **~81 worker-hours ≈ ~20 h wall on 4 workers**. The experiment decides; no edit
happens before its result is owner-reviewed (ruling §3).

## Sequencing guard

W-A test-writing for a batch starts only after the full-suite re-check (ruling §2) reports on
that batch's survivors — a WA mutant the broader suite already kills is a closure gap
(registration-only, no new test), not an assertion gap. Exact affected-target and cost report
precedes each batch (this table is the template; numbers re-stated per batch at execution).

No mutation evidence is reused after its inputs change: every W-B registration is followed by
the re-measurement of exactly the invalidated targets before any qualification claim.
