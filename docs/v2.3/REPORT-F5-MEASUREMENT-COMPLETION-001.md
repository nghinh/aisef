# F5 Measurement Completion — full evidence audit (Report A)

Status: **MEASUREMENT COMPLETE AND VERIFIED.** Not a checkpoint — the bounded run
finished cleanly. No global F5 PASS is claimed; affected qualification remains **RED**
pending survivor disposition (Report B).

BASE: `2682d1ba` (frozen). Platform: Darwin 25.5.0 arm64, Python 3.14.7, 8 cores,
git 2.53.0. Provider PATH guarded (opencode stripped) for the entire run.

---

## 1. Completion status

| | value |
|---|---|
| Authorized scope | 133 targets (129 this run + 4 frozen transition targets in BASE) |
| Targets completed this run | **129 / 129** |
| Targets remaining / not-run | **0** |
| In-flight / incomplete | **0** (no `stopped`, `INFRA`, or `NOT_RUN` on any entry) |
| Completion signal | `F5_LAUNCH_DONE 2026-11-29 12:53:02` (all 4 workers reported done) |
| Termination cause | Normal completion — **not** a disk-threshold or fault shutdown |
| Orphaned campaign processes after exit | **0** (launcher, workers, `range_anchor`, `unittest discover` all absent — owner safeguard 2 verified) |

## 2. Measured results by capability (verified against BASE)

| capability | targets | mutants | KILLED | SURVIVED | TIMEOUT | INFRA | NOT_RUN | targets w/ survivors |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| `aisef2/app/bundle.py` | 6 | 251 | 248 | 3 | 0 | 0 | 0 | 2 |
| `aisef2/app/bundle_cli.py` | 45 | 1705 | 1604 | 101 | 0 | 0 | 0 | 16 |
| `aisef2/probe/process_effect.py` | 78 | 1643 | 1629 | 14 | 0 | 0 | 0 | 3 |
| **TOTAL (129)** | **129** | **3599** | **3481** | **118** | **0** | **0** | **0** | **21** |

Raw mutation score (killed / mutants) = **3481 / 3599 = 96.72%**.
Surviving mutants: **118** across **21** targets (survivor-heavy in `bundle_cli`, as expected).

> Survivor count rose from the mid-run **41** (observed at the resource-exhaustion
> checkpoint window) to the final **118** — these are the "subsequently observed survivors"
> the checkpoint ruling anticipated. All 118 are preserved; **none** is declared equivalent
> or qualified (see Report B). The increase is expected run-to-completion growth, not a
> regression.

## 3. Evidence / BASE identity

- **BASE record** `2682d1ba:closure-evidence/v2/v2.3/MUTATION.json` — raw whole-file
  sha256 `0ef95de460e26099f4782181e52a8051f9883924ffc05518b206b2fbe0f05771`, **== recorded**.
  51 entries, append-only, containing the 4 transition targets + 3 clean re-measures.
- **Consolidated record** = 51-entry BASE prefix (**byte-identical**, verified per-entry) +
  129 appended = **180 entries**. Whole-file sha256
  `e48f1b2b3a0931f2f450d82d4b6fda3fdd89290a3065707147912266ff7ed66b` (38,481,739 bytes).
- Every appended entry: `measured_on == 2682d1ba`, `dirty == False`, complete classes
  (sum == mutants), `generator.mutated_slices_sha` / `slice.null_sha256` / `closure` /
  `enum_modules` / `kill_files` / `kill_tests` all re-verified live against BASE bytes by
  the single controlled integration gate (`f5_merge.py`): **ACCEPTED 129/129, ERRORS 0,
  MISSING 0**.
- **Partition integrity**: the four worker partitions (33/32/32/32) union to exactly the
  129 authorized targets — **no stray/unauthorized target, no duplicate, none missed**; the
  4 transition targets appear in **no** partition (correctly excluded, frozen in BASE).
- **No unauthorized execution surface**: guarded PATH in force; the first-launch empty-target
  incident is separately dispositioned (`FINDING-F5-FIRSTLAUNCH-INCIDENT-001`, DISPOSED).

## 4. Integrity finding (resolved) — stale scope manifest

The pre-run scope manifest undercounted **9** of the 129 targets by a combined **127**
mutants. The gate correctly rejected them; investigation proved the **measurement** matches
the live generator on frozen BASE (slice-sha/source-sha/count all agree) and the **manifest**
number was stale. Corrected from BASE (stale copy preserved); scope reconciled
**3,666 → 3,793** mutants across 133 targets. Full detail:
`FINDING-F5-MANIFEST-STALECOUNT-001`. No measurement was altered; no target added.

## 5. Resource accounting

- **Wall-clock**: 2026-11-28 11:07:25 → 2026-11-29 12:53:02 = **25.76 h** (4 workers,
  continuous; the run was never checkpoint-halted — disk recovered and stayed above thresholds).
- **Worker-hours** (sum): **~77.1 h**. Per worker: w0 25.76 h (survivor-heavy `bundle`
  front, slowest), w3 18.72 h, w1 18.42 h, w2 14.15 h (fastest). The front-loaded slowness
  is the survivor-heavy bundle phase — healthy, not a worker failure.
- **Disk**: entered a low window (~18–19 GiB free; the 20/18/15 GiB checkpoint ladder was
  armed and snapshotting), then recovered to **40 GiB free (29% capacity)** at completion
  and held. No ENOSPC; no user data touched; no new target started under the floor.
- **Required resume headroom**: N/A — run completed; no resumption needed.

## 6. Checkpoint / preserved artifacts (hashes in `scratchpad/f5_audit/`)

- `F5-MANIFEST-133.json` (BASE-true, 3,793) + `F5-MANIFEST-133.stale.json` (preserved).
- `worker_w{0..3}_record.inprogress.json` + `.log.latest` (final forced snapshot: 129 beyond BASE).
- `snapshot_counts.json` = {0:84,1:83,2:83,3:83}; `survivors.json` (118/21); `survivor_payload.json`.
- `BASE_record_prefix.sha256`, `platform_identity.txt`, `watchdog.log`, `f5-full.log`.

## 7. Remaining F5 blockers (qualification stays RED)

1. **118 survivors unaudited** → `mutation.py --check` refuses a global PASS by design;
   affected qualification is **RED** until each survivor is dispositioned (Report B).
2. **100 unrelated pre-existing stale targets** remain **OUTSIDE** this authorization and
   still block the full F5 affected set; untouched by this run.

No master merge, release tag, or PyPI publication performed or implied by this run.
