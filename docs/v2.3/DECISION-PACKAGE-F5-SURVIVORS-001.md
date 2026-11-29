# DECISION PACKAGE — F5 survivor verification & test-quality remediation (owner ruling 2026-11-29)

Status: **IN ASSEMBLY — sections A and the two empirical slots (D-pilot, F-experiment) pending the
staged full-suite pilot.** Everything else is final. BASE `2682d1ba`; evidence commit `23bde674`
(pushed to `evidence/v2.3-f5-pe8-batch1` under §6's limited authorization); remediation commit
`0b1567b8` (local). Qualification remains **RED**; no registry/runner/source edit has been made.

## A. Full-suite re-check of the 118 survivors — COMPLETE (baseline VALID; P-A 4/4 + P-B 8/8 piloted, all attributed)

**Baseline3 declared VALID** (all owner §1 gates; full record `fsreck/baseline3_validation.json`
in the session work area, to be archived with the pilot results):

- CI-parity command on a git-ful shared clone at BASE (full history), venv Python 3.14.7 +
  cryptography 50.0.2, `env -i` + guarded PATH (opencode/claude ABSENT) + fresh `HOME`/`TMPDIR`/
  `XDG_*`: `python -P validation/v2/owned_run.py -- python -m unittest discover -s tests -q`.
- Result: `Ran 8918 tests in 5354s / OK (skipped=151, expected failures=1)`, exit 0, wall
  **5,357 s (89 min)**; zero FAIL/ERROR; owned-process ledger clean (`escaped=0`,
  `harness_orphans 0->0`). Tree HEAD == BASE `2682d1ba4c58…`, worktree clean.
- Discovery: 8,922 unique ids, 0 duplicates, 0 loader errors — stable across census env, the
  suite's exact env, and under the `owned_run` wrapper. `Ran 8918 = 8922 − 4`: two run-time
  `setUpClass` SkipTest holders swallow their tests from `testsRun` (unittest reports one skip per
  holder, no `startTest`): `TestParseBmadSample` (3 tests; `references/bmad-method` absent) and
  `_Pair` (1 test; abstract adapter base).
- Skip ledger exact: **151 = 146 decorator + 2 holders + 3 runtime** (`TestTrenSkillThat` external
  156-skill fixture absent; `NonPosixRecorder` POSIX negative control — skips by design;
  `TestMockupCommand` playwright absent). Decorator census bucketed by reason (playwright 39,
  sealing tier 26, v2.2-replay history 20, references/ 18, docker 10, record-currency 6, OCR 4,
  win32 4, linux-only 7, paid-client/dogfood 5, release 2, pytest 3, bench 1, posix-probe 1).
  Expected failure: the V21-36 OPEN guard (`tests/v23/test_v23_testenv.py`).
- **CI parity EXACT**: workflow run 45958343761 on `3c1eb713` — whose tree differs from BASE only
  by `closure-evidence/v2/v2.3/MUTATION.json` (zero source/test diff) — reports
  `Ran 8918 tests … OK` on all five posix jobs (ubuntu 3.11–3.14, macos 3.12). CI macos
  `skipped=160` vs local 151 = 9 history-dependent tests CI's shallow checkout skips but the local
  full-history clone runs. The earlier "~8,895" comparator was CI on `dc0cc47d` (8,905) = BASE
  minus the 7 PE8 commits that add 13 tests — fully reconciled.
- Invalid predecessors retained as diagnostics only: baseline1 (COPY subset, 55 red), baseline2
  (git-less archive, 76 red: git-at-import loader errors + missing cryptography).

**Pilot structure (owner directive):** P-A = 2 `RELEASES` closure-gap mutants + `_watch` L978 +
`bundle.load` L189 on two workers, then gates, then P-B = remaining 8 (4 `_watch` L995 + 4
representative EQ candidates). Per mutant: fresh shared clone at BASE, generator-exact source
**committed** (live == HEAD; a dirty tree would manufacture cleanliness kills), synthetic-commit
integrity block (parent == BASE, changed-files == exactly the target file, clean worktree, patch +
SHA-256 preserved under `f5_audit/pilot_patches/`; any violation → INVALID, never KILLED), full
CI-parity suite, verdict by failure-set diff vs baseline3 (whose red set is empty — every red on a
mutant run is a new failure). Generator note: data-table targets (e.g. `RELEASES`) rewrite the
whole enclosing region in generator-canonical form (the a0_0 patch: 18 hunks, −602/+327, mutation
verified present — 5×`'2.2.0'` on the minus side, 0 on the plus side); these are byte-identical to
what the campaign measured.
**Owner acceptance + additional mandatory gate (2026-11-29):** baseline3 ACCEPTED as the valid
CI-parity comparison baseline. The large generator-canonical patches triggered a mandatory causal-
attribution gate, executed with cheap structural/diff checks plus targeted killer-module runs only
(no extra full-suite spend). Protocol and results (`fsreck/attr_struct.json`,
`fsreck/attr_null_report.json`):

1. **Generator-exact**: each P-A mutant regenerated from frozen BASE source; SHA-256 equals the
   pilot's recorded digest (`dd2da75e…` RELEASES, `d74cf42b…` _watch). `aisef2/` byte-identical
   between the audit tree's HEAD and BASE.
2. **Compared against the generator's own unmutated canonical render** (`null_mutant()` in the
   frozen runner), not merely BASE: BASE↔null is **AST-identical** for both files — every
   incidental change (comment drops, quote normalization, table collapsed to one line) is
   semantics-preserving. Null↔mutant differs in **exactly one AST node**: `'2.2.0'`→`''`
   (RELEASES key) resp. `'RESULT'`→`''` (_watch L978); unified diff = one changed line each.
3. **The five removed `2.2.0` occurrences accounted exactly**: 4 comment lines (incidental
   canonical drops) + 1 code line (the intended mutation). Null retains the code occurrence;
   the mutant empties it.
4. **Unrelated-cause exclusion, empirical**: every killer module ran on a tree whose only change
   is the NULL render (no mutation), then on the mutant in isolation.
   - RELEASES: `test_pe8_cr8_compat.py` and `test_v21_kills3_T03b.py` green on null, red on
     mutant → **MUTATION_ATTRIBUTED**; `test_v21_authority_limits.py` fails on the null render
     alone → REWRITE_CONFOUNDED (byte/digest pin), excluded from attribution. **KILLED stands on
     clean causal evidence.**
   - _watch L978: **all 8 killer modules REWRITE_CONFOUNDED with identical failure counts on null
     and mutant** — the full-suite kill is entirely the byte/digest-pin channel; the mutation adds
     no failure on top. **No behavioral kill of the deadline defect exists in BASE's suite** —
     reconciling campaign SURVIVED with pilot KILLED_BY_SUITE and upholding the owner's
     TEST-COVERAGE GAP disposition verbatim.
   - Corollary: `bundle_cli.py` and `process_effect.py` are byte-pinned, so every committed-
     canonical mutant in them is killed a priori through that channel; the null-render
     classification is therefore a mandatory interpretation layer for every pilot verdict in
     these files (applied to P-B as well).

**P-A COMPLETE — 4/4 valid, every transition gate passed** (integrity blocks all clean: parent==BASE,
changed-files == exactly the target file, clean worktree, patch+SHA preserved, generator-exact regen
verified for all four; census identical to baseline3 on every run — Ran 8918 / 151 skips / 1 xfail;
ownership ledgers clean; `baseline_red_not_reproduced` empty; no timeout; no environmental failure
promoted to KILLED; the `replay v2.2: FAIL` tail line appears identically in baseline3 — parity, the
replay harness's nested output inside a passing test):

| mutant | verdict | new failing tests | wall | attribution (null-render isolation) |
|---|---|--:|--:|---|
| `bundle_cli.py::RELEASES` `'2.2.0'` emptied | KILLED_BY_SUITE | 21 | 5,399 s | **MUTATION_ATTRIBUTED** (pe8_cr8 ×4 + kills3_T03b green-null/red-mutant); authority_limits confounded, excluded |
| `bundle_cli.py::RELEASES` digest `f31a…` emptied | KILLED_BY_SUITE | 16 | 5,543 s | **MUTATION_ATTRIBUTED** (pe8_cr8 green-null/red-mutant); authority_limits confounded, excluded |
| `process_effect.py::_watch` L978 `'RESULT'` emptied | KILLED_BY_SUITE | 27 | 5,417 s | **100 % REWRITE_CONFOUNDED** — all 8 killer modules fail identically on the null render; no behavioral kill in BASE's suite |
| `bundle.py::load` L189 element 0 dropped (EQ rep.) | KILLED_BY_SUITE | 2 | 5,613 s | **100 % REWRITE_CONFOUNDED** (authority_limits source-scan pins `bundle.py` too); **no behavioral counterexample** — the upheld EQUIVALENT proposal survives, un-promoted |

Measured P-A cost: ~3.05 h wall per worker (two ~92-min CI-parity suites each), two workers in
parallel; attribution passes cost minutes (targeted module runs only).

**P-B COMPLETE — 8/8 valid, every mandatory gate passed** (same regime as P-A: all 8 integrity
blocks clean — parent==BASE `2682d1ba`, changed-files == exactly the target file, clean worktree,
patch+SHA preserved; census identical to baseline3 on all 8 runs — Ran 8918 / 151 skips / 1 xfail;
`baseline_red_not_reproduced` empty; ownership ledgers clean; no timeout; no environmental failure
promoted to KILLED):

| mutant | why piloted | full-suite verdict | new failing tests | wall |
|---|---|---|--:|--:|
| `_watch` L995 OBSERVED→HARNESS_FAILED | REAL_GAP(confirmed) | KILLED_BY_SUITE | 27 | 5,600 s |
| `_watch` L995 OBSERVED→SUBJECT_DEADLINE | REAL_GAP(confirmed) | KILLED_BY_SUITE | 27 | 5,607 s |
| `_watch` L995 OBSERVED→UNSUPPORTED | REAL_GAP(confirmed) | KILLED_BY_SUITE | 27 | 5,602 s |
| `_watch` L995 OBSERVED→NON_CONTROLLER_SIGNAL | REAL_GAP(confirmed) | KILLED_BY_SUITE | 27 | 5,617 s |
| `bundle_cli.py::main` L1111 string emptied (EQ rep.) | EQ_CANDIDATE | KILLED_BY_SUITE | 15 | 5,451 s |
| `bundle_cli.py::seal` L553 tuple()→list() (EQ rep.) | EQ_CANDIDATE | KILLED_BY_SUITE | 15 | 5,443 s |
| `process_effect.py::HARNESS/main` L285 dict entry dropped (EQ rep.) | EQ_CANDIDATE | KILLED_BY_SUITE | 28 | 5,493 s |
| `bundle_cli.py::_group` L312 returns None (EQ rep.) | EQ_CANDIDATE | KILLED_BY_SUITE | 15 | 5,498 s |

All 8 full-suite verdicts carry the mandatory null-render interpretation layer (all three touched
files are byte-pinned): per-mutant generator-exact regen (8/8 SHA == pilot record) + diff vs the
generator's unmutated null render (each mutant differs by exactly the one intended line; the
`HARNESS/main` SCRIPT target's null re-unparses the child script, and its child-AST is verified
identical to BASE's child — semantics-preserving) + every killer module run in isolation on a
null-only tree and on the mutant tree.

**Attribution result (attr3): all 8 P-B kills are 100 % REWRITE_CONFOUNDED.** Every killer module
fails on the unmutated null render with a fail count identical to the mutant run — for every module
of every mutant; not one module anywhere is green-on-null/red-on-mutant. Interpretation:

- The four `_watch` L995 enum-swaps (REAL_GAP family): **no behavioral kill exists in BASE's
  suite** — the KILLED_BY_SUITE verdicts are byte/digest/source-scan pin artifacts of committing
  canonicalized source. This reconciles the campaign's SURVIVED with the pilot's KILLED and extends
  the owner's TEST-COVERAGE GAP disposition (given verbatim for L975/L976) to the whole L995
  family. The new deadline-integrity kill tests (section C) are the remediation track.
- The four EQ representatives (`main` L1111, `seal` L553, `_group` L312, `HARNESS/main` L285):
  **no behavioral counterexample produced by a full CI-parity suite for any of them.** Combined
  with `bundle.load` L189 from P-A: **all 5 piloted EQ representatives — 0 behavioral
  counterexamples.** The upheld EQUIVALENT proposals survive their strongest practical test;
  none promoted (hard hold).

Attribution cost: 17 deduplicated null-render module runs + 43 mutant module runs ≈ 25 min total —
versus ~1.53 h per full-suite run (the byte-pin layer is resolved with targeted runs, not more
suites, per the owner's cheap-checks-first gate).

## B. The 51 equivalence-audit proposals + independent adversarial review — COMPLETE

Method: 15 proposer agents (one per target; every owner-required field: target, **index**,
mutation, **source digest**, original/mutated behavior from generator-exact diffs, contract with
citations, observable outputs, equivalence argument never inferred from tests, consumers/exception
paths/boundaries checked) + 15 independent adversarial reviewers attempting concrete
counterexamples. Full data: `docs/v2.3/f5-audit/eq_proposals_reviewed.json` (51 entries).

| outcome | count |
|---|--:|
| proposed EQUIVALENT, review UPHELD | **29** |
| proposed AUDITED, review UPHELD | **20** |
| review COUNTEREXAMPLE (both `_watch`: L975, L976 `'RESULT'` emptied) | **2** |

- The two counterexamples are substantive: the mutants force a protocol **re-read the original
  never performs** on the RESULT-in-snapshot path; `ci._protocol` fails open to `{}` on OSError and
  B1 protects line *authenticity*, not file *existence* — so a vanished/unreadable marker file at
  exactly that read flips OBSERVED → HARNESS_FAILED/SUBJECT_DEADLINE. Deterministic unit-level
  reproductions are sketched in the review notes. **Disposition: not EQUIVALENT; moved to the
  kill-test track (or corrected AUDITED naming the regression) — owner's call.**
- Cross-check: the faithful timing-race model in the new deadline tests does NOT kill L975/L976
  (an earlier apparent kill was a harness artifact, found and removed) — consistent: the divergence
  channel is fault-injection of the protocol read, not the race.
- **No final audit record written; no bulk approval; NO_AUDIT rules untouched** (none of the 21
  survivor-bearing targets is in NO_AUDIT, verified). Proposals await per-survivor owner review,
  annotated with full-suite pilot outcomes where piloted.
- **All 5 piloted EQ representatives produced no behavioral counterexample** under a full CI-parity
  suite: `bundle.py::load` L189 (P-A), `bundle_cli.py::main` L1111, `::seal` L553, `::_group` L312
  and `process_effect.py::HARNESS/main` L285 (P-B). In every case the full-suite failures are
  byte-pin/source-scan tests that fail identically on the unmutated null render
  (rewrite-confounded; attr2/attr3 reports). This is the strongest practical corroboration the
  EQUIVALENT proposals can receive without a formal proof; **none promoted** (hard hold — the 29 EQ
  + 20 AUDITED remain un-promoted proposals awaiting per-survivor owner review).

## C. The five deadline-integrity gaps — FIXED (tests), production verified correct

`tests/v2/test_pe8_deadline_integrity_kills.py` (committed `0b1567b8`, local): 12 tests driving the
real `_watch` with explicit authenticated stamps — present-RESULT-after-deadline on the controller's
own clock (strict boundary pinned), §9.3 signal/harness/absent never masked behind SUBJECT_DEADLINE
(INV-MUTATION-AUTHORITY), missing/malformed/non-finite/out-of-order stamps fail closed, and the §9.4
read-to-end honoring a RESULT that lands at the bound (modeled mutant-agnostically).

- **Green-before on unmutated BASE: ALL PASS — the production behavior is correct.** The
  stamp-based `_overran` compensating control works; no product defect, so no product repair and no
  re-measurement is triggered by this item. (The underlying FINDING-PE8-DEADLINE-INTEGRITY-001
  parent-side window-arming correction is already present in BASE source.)
- **Red-after: all five surviving mutants killed** (`L978 'RESULT'` emptied; `L995 OBSERVED→
  HARNESS_FAILED/UNSUPPORTED/SUBJECT_DEADLINE/NON_CONTROLLER_SIGNAL`), clean assertion failures.
- NOT registered in any kill set yet — registration is a registry change, gated by F. **Ruling D
  remains OPEN** until registration + the re-measurement wave produce qualification evidence.

## D. The two RELEASES closure gaps — CAUSE ESTABLISHED; fix path gated by F

- Kill sets are **static declarations** (`TARGETS`/`V23_NEW_TARGETS` + the `V23_KILL_APPEND`
  extension point) in `validation/v2/mutation.py`. When `e9817341` added
  `tests/v2/test_pe8_cr8_compat.py` (which indexes `RELEASES["2.2.0"]` and calls
  `load_for_release(…,"2.2.0")`), no declaration added it to the RELEASES target's kill set.
  Verified at BASE: the file kills both mutants; it is absent from the recorded 6-file kill set.
- Proposed regression control for the eventual fix: a static check that a committed test naming a
  registered target's symbol is either in that target's kill set or explicitly waived; negative
  control: the check fails when the declaration is removed.
- Empirical confirmation: **ESTABLISHED for both RELEASES mutants.** Each is KILLED_BY_SUITE with
  `test_pe8_cr8_compat` among the killers, and the attribution gate proved both kills causal: the
  module is green on the generator's unmutated null render and red on each mutant, whose only
  semantic delta is the single emptied constant (`'2.2.0'` key resp. `f31a…` compiler digest).
  The closure finding stands exactly as diagnosed — the file kills these mutants and its absence
  from the recorded kill set was the only reason they survived the campaign.
- The registry edit itself is **not performed** (see F).

## E. Test-strengthening & remeasurement plan for the 60 WEAK_ASSERT — COMPLETE (plan)

`docs/v2.3/PLAN-F5-WEAKASSERT-REMEDIATION-001.md` (committed `0b1567b8`): additive NEW kill files
only (measured blast radius: editing `tests/v2/test_v21_identity.py` alone invalidates **108
targets / 3,090 mutants** via the `identity.kill_files` byte-pin; editing every cited file,
129/3,599), grouped into 4 batches (RELEASES row, ledger text, CLI surface, shape text), each
batch's test-writing starting only after its survivors' full-suite re-check verdicts, exact
affected-target + cost tables re-stated per batch, registration folded into the ONE batched
registry change of F. Contained wave ≈ 776 mutants ≈ 17 worker-hours; global wave ≈ 81.

## F. Exact F5 impact of changing runner / registry / test-closure inputs

**Mechanism (verified):** every runner-2 entry records `identity.env.runner_sha256 =
sha256(validation/v2/mutation.py)`; the observation-reuse admissibility
(`validation/v23/impact.py:866`) requires `runner_sha256 == blob_sha(MUTATION_REL)` at head —
*"it was not run by head's runner"*. Therefore **any** edit to `mutation.py` (including a one-line
`V23_KILL_APPEND` addition) breaks reuse for every observation of the fresh campaign. Per ruling
§3 the broad path is **STOPPED**; nothing was edited.

**Plan:** ONE batched registry change (deadline file registration + RELEASES closure fix + WA file
registrations + the static closure-control) preceded by an **empirical blast-radius experiment** —
a throwaway scratch worktree at BASE with exactly the batched edit committed, running the
`--affected` classification read-only per change class. Decision input: contained ≈ 10 targets / 832
mutants ≈ 18 wh; global ≈ 133 / 3,793 ≈ 81 wh ≈ 20 h wall at 4 workers (measured campaign rate
46.7 mutants/wh). No stale MEASURED status will be preserved by weakening any identity check.

**Measured result (E0–E4, `exp_affected_report.json` + raw outputs `exp_E*.txt`):**

| class | synthetic commit | `--affected` output vs control |
|---|---|---|
| E0 control | none (plain BASE) | **671 INVALIDATED already** — 564 × I4 "kill test changed: `tests/v2/conformance/test_freeze_f1_f11.py`", 107 × I1 target-slice-changed (78 `process_effect`, 9 `bundle_cli` incl. `::RELEASES`, 11 `story_runner`, …) + 4 `transitions` record reasons; wall ≈ 644 s |
| E1 audit-record data append | SURVIVOR-AUDITS.json entry | **byte-identical** — audits are data, zero blast radius (now measured, not just argued) |
| E2 comment-only `mutation.py` edit | runner sha changes, tables identical | **byte-identical** — `--affected` does not surface runner-sha drift at all |
| E3 RELEASES closure fix (`V23_KILL_APPEND`) | declared kill set 6 → 7 | **byte-identical** — masked: the classifier reports ONE reason per target and `::RELEASES` is already I1-invalidated at control |
| E4 deadline-test registration | new kill file + append for `_watch` | **byte-identical** — same masking (`_watch` already I1-invalidated) |

Interpretation (verified against the classifier source, `mutation.py --affected` →
`impact.classify(ROOT, impact.BASE="da3ea33f" = v2.2.0, "HEAD")`):

1. The saturation is real and pre-existing: at BASE the engine classifies drift **from v2.2.0** and
   the fresh campaign's round records are not committed there, so the 671 are precisely the v2.3
   drift the F5 campaign exists to re-measure. Nothing in this experiment weakened or rebound any
   identity check.
2. The runner-sha blast radius (**any** `mutation.py` edit breaks reuse of all fresh observations)
   is enforced in the observation-reuse admissibility leg (`v23_admissible`,
   `validation/v23/impact.py:866`), **not** in `--affected`'s target classification — E2's
   byte-identical output confirms the instrument is blind to it; the mechanism itself stands as
   source-verified above.
3. Consequence: in the current saturated state, `--affected` **cannot measure the incremental
   blast radius of the batched registry change** (one reason per target masks kill-set expansion),
   and it is **not acceptable as a release gate** (also an explicit owner hard hold). The governing
   cost model for the batched change remains the mechanism analysis + the E-plan cost table; the
   one measured zero that does stand is E1: survivor-audit records as data cost nothing.

**Ruling-#5 comparison — targeted selection vs CI-parity full suite (12 piloted mutants,
`compare_affected_report.json`):** the engine's own per-target selection (`_v23_kills`) would detect
**0/12** of the full-suite kills (raw) — self-consistent with their campaign SURVIVED status. The
attribution layer resolves the discrepancy: 10/12 full-suite kills are byte-pin artifacts with no
behavioral content to miss; the only behaviorally real missed kills are the **2 RELEASES mutants**,
whose behavioral killer `tests/v2/test_pe8_cr8_compat.py` is absent from the recorded 6-file kill
set (the exact closure gap of D; fixed by the E3 line in the batched change — on the '2.2.0' mutant
`test_v21_kills3_T03b.py` is a second behavioral killer, registered to `::migrate`, not
`::RELEASES`). False exclusions beyond those are entirely byte-pin/identity modules. Runtime: mean
full suite 5,524 s/mutant vs targeted module isolation ≈ 25 s/module (measured attr3 aggregate:
60 module runs ≈ 25 min) — for 10 of the 12, the extra full-suite cost bought byte-pin noise, no
behavioral signal.

## G. Whole-branch F5 blockers, separated from PE8 — COMPLETE

`--check` at the evidence commit: **125 RED = 21 + 4 + 100**
(`docs/v2.3/f5-audit/blocker_split.json`):

| class | count | nature | resolution path |
|---|--:|---|---|
| PE8 survivor-bearing (this package) | 21 | newest round entry has unaudited survivors → not current qualification | survivor audits (B) + kill tests (C/E) + batched re-measure (F) |
| `transitions.py` successors | 4 | **measured, committed, `v23_admissible`=YES**; the check CLI still shows the documented staged-cut-over "has no mutation result" display | cut-over wiring, outside this package's authority |
| Pre-existing stale (OUTSIDE scope) | **100** | "target changed since the mutation run" — `old_path_audit` 33, `app/run.py` 25, `format3` 19, `story_runner` 11, `event` 9, projections 3 | unchanged from prior rulings; untouched by this campaign |

## Consolidated verdict (owner ruling 2026-11-29 #5: evidence, disposition, residual risk, recommendation)

| slot | disposition | residual risk | recommendation |
|---|---|---|---|
| **A** re-check | 12/12 pilots valid (integrity, census parity, attribution all gated); raw: 12 KILLED_BY_SUITE; attributed: **2 behavioral kills** (both RELEASES), **10 byte-pin artifacts** with zero behavioral coverage | the byte-pin channel a-priori kills every committed-canonical mutant in pinned files, so full-suite verdicts there carry no behavioral meaning without the null-render layer | **ACCEPT** the measurement + the null-render attribution protocol as the standing interpretation layer for pinned files |
| **B** 51 EQ/AUDITED proposals | 29 EQ + 20 AUDITED upheld by adversarial review; 2 counterexamples (L975/L976) stand; 5/5 piloted EQ representatives produced **no behavioral counterexample** under full CI-parity suites | equivalence is corroborated, not proven; 24 EQ + 20 AUDITED unpiloted beyond their reviews | **ACCEPT as evidence** for per-survivor owner review; promotion stays **HELD** (hard hold honoured) |
| **C** deadline-integrity tests | 12 kill tests committed local (`0b1567b8`); production `_watch` verified correct on the executed reproductions; owner's TEST-COVERAGE GAP disposition now extended by measurement to the whole L995 family (all four enum-swap kills 100 % rewrite-confounded) | gap remains open in the shipped suite until the tests are registered — registration is a `mutation.py` edit, gated by F | **ACCEPT tests; HOLD registration** for the ONE batched registry change |
| **D** RELEASES closure gaps | cause established and **empirically confirmed causal** (green-on-null/red-on-mutant for both mutants); fix is the one-line E3 append + static closure-control | none on the diagnosis; fix cost is F's re-measure | **ACCEPT diagnosis; HOLD fix** for the batched change |
| **E** WEAK_ASSERT plan | plan complete, batched, costed (contained ≈ 776 mutants ≈ 17 wh; global ≈ 81 wh) | plan untested until batch 1 executes | **ACCEPT plan; HOLD execution** pending owner batch authorization |
| **F** blast radius | mechanism source-verified (runner-sha reuse break); measured: audits-as-data = **zero** blast radius; `--affected` saturated at BASE (671 pre-existing INVALIDATED) and structurally blind to runner-sha drift and masked on kill-set expansion | the batched change still invalidates reuse of all fresh observations → re-measure wave is the price; `--affected` cannot gauge it in this state | **REJECT `--affected` as gauge or gate** (per hard hold); audits-as-data may proceed as data; batched change + re-measure wave is an owner GO decision with E/F cost table |
| **G** blocker split | 125 RED = 21 PE8 (this package) + 4 transitions cut-over display + 100 pre-existing stale | the 100 stay stale until their own remediation; untouched here | **ACCEPT split**; the 100 remain outside this package's scope |

Recommended owner decision set: (1) per-survivor review of the 51 proposals with the pilot/attribution
annotations; (2) GO/NO-GO on the ONE batched registry change (C registration + D fix + E batch-1
registrations + static closure-control) accepting the re-measure wave cost; (3) disposition of
L975/L976 (kill-test track vs corrected AUDITED); (4) Ruling D remains OPEN as held.

## Standing constraints honoured

Measurement evidence append-only and unrewritten (the 129-target record stays historical evidence of
what was measured, never represented as qualification for changed inputs); no master change, release
tag, PyPI publication, qualification waiver or production activation; pushes limited to the §6
authorization (`23bde674` only — `0b1567b8` is local pending review). Hard holds of ruling #5
honoured in full: no `mutation.py` implementation or successor cut-over; no promotion of 29 EQ + 20
AUDITED; Ruling D open; no registry change, suppressed diagnostic, exception list or BASE
modification (every experiment ran in throwaway clones, EXPERIMENT-labelled commits, never pushed);
`--affected` not accepted as a release gate.

## Erratum (2026-11-30, appended; the text above is the record accepted at `d17a901f` and is unchanged)

Two statements in section F are superseded by later measurement, recorded in
`docs/v2.3/OWNER-AUTHORIZATION-F5-BATCH-001.md` section G:

1. *"the fresh campaign's round records are not committed there"* as the cause of the `--affected`
   saturation — **wrong**. The same 671 appear at `d17a901f` where all 180 entries are committed;
   `impact.classify` never reads round-v2.3 entries, and at the release basis every classifiable
   legacy target is already INVALIDATED (I4 564, I1 103, record 4; VERIFIED_REUSE 0).
2. *"any `mutation.py` edit breaks reuse of all fresh observations"* as the cost model of the
   batched registry change — **too broad**. It holds for the legacy reuse layer (rule R6 and
   observation runner-SHA binding); round-v2.3 admissibility does not byte-bind `mutation.py`
   (0 of 180 entries), and the one-line registry change alters no entry's verdict. The derived
   remeasurement scope is one target, not the 133 / 3,793 stated above.

The measurements of E0–E4 themselves stand as recorded.
