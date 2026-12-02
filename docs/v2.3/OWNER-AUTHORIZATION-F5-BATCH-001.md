# OWNER-AUTHORIZATION-F5-BATCH-001 — final authorization package for the ONE batched registry change

Status: **PREFLIGHT COMPLETE — STOPPED AT THE OWNER APPROVAL BOUNDARY.** Nothing in this package is
implemented: no registry change is committed anywhere (the diff exists only as a file and inside a
throwaway clone), `validation/v2/mutation.py` is untouched on every real branch, no survivor
proposal is promoted, Ruling D is open, nothing was pushed.

Governing ruling: OWNER RULING — F5 SURVIVOR REMEDIATION, FINAL AUTHORIZATION PREFLIGHT (2026-11-30).
Evidence record accepted by that ruling: `docs/v2.3/DECISION-PACKAGE-F5-SURVIVORS-001.md` at local
commit `d17a901f` (branch `integ/pe8-batch1`). Frozen BASE: `2682d1ba4c585a99723e9e8821f05b33ffaa31c2`.

Epistemic labels used throughout: **[FACT]** read from source or deterministic computation, anyone
can re-derive it; **[OBS]** measured in an experiment recorded here; **[INF]** inference from facts
and observations; **[ASSUME]** unresolved assumption the Owner should weigh.

Artifacts (all under `docs/v2.3/f5-audit/` at the commit that carries this file):

| artifact | content |
|---|---|
| `adjudication_matrix.json` | the 51-row machine-readable decision matrix (section B) |
| `batch/batch_registry.diff` | the exact proposed registry diff (section H) |
| `batch/preflight_report.json` | before/after sweeps, `--affected` pair, regression probes (C, H, I) |
| `batch/pref_before.txt`, `batch/pref_after.txt` | raw `--affected` outputs at integ HEAD, without/with the line |
| `batch/calib_C0.json`, `batch/calib_C3.json` (+ `.txt`) | calibration-basis classify, control and batch line (G) |
| `batch/calib_REL.json` (+ `.txt`) | release-basis classify at `d17a901f`, full state composition (G) |
| `batch/preflight.py`, `batch/build_matrix.py`, `batch/calib.sh`, `batch/calib_rel.sh` | the harnesses that produced the above |
| `pilot/*` | the 12 pilot verdicts, attribution reports, synthetic-commit patches (accepted record) |
| `watch_redgreen_evidence.json` | red/green evidence for the seven `_watch` survivors (D) |

## A. Executive decision summary

**The decision requested:** authorize ONE registry change — a single added line in
`V23_KILL_APPEND` registering `tests/v2/test_pe8_cr8_compat.py` for `aisef2/app/bundle_cli.py::RELEASES`
— and its remeasurement wave: **one target, 92 mutants, ≈ 2 worker-hours (hard cap proposed: 4).**

What the preflight established:

1. **[OBS] The line does exactly one thing.** Across all 996 registry targets the declared kill set
   changes for `::RELEASES` only (6 → 7 files). Admissibility and target-problem verdicts of all 180
   committed round entries are identical before and after; `v23_newest` is identical; the
   `--affected` output is byte-identical; four targeted regression modules are green on the edited
   tree.
2. **[FACT] The line invalidates no existing evidence.** Round-v2.3 admissibility (`v23_admissible`)
   binds the live bytes of each entry's recorded `closure` / `kill_files` / `enum_modules` and only
   requires `runner_sha256` to be *present*; no entry records `mutation.py` in any group (0 of 180).
3. **[FACT] The line is inert until RELEASES is re-measured.** No currency leg compares an entry's
   recorded kill set with the currently declared one (`_v23_kills` is consulted only by the
   measurement path). The remeasurement is therefore an explicit step of the batch, not an automatic
   consequence — and this is a standing gap in the currency model (section J).
4. **[OBS] Both RELEASES closure-gap mutants are behaviorally killed by the file being registered**
   (green on the generator's unmutated render, red on each mutant, in isolation).
5. **Two earlier statements are corrected by measurement** (section G): the "any `mutation.py` edit
   invalidates all 3,793 fresh observations" cost model belongs to the legacy observation-reuse layer
   of `impact.classify`, not to round-v2.3 admissibility; and the `--affected` saturation is
   structural (the engine never reads round-v2.3 entries), not caused by uncommitted records.

Scope deliberately excluded from the batch: deadline-test registration (owner §3: held behind its
own impact gate and authorization), WEAK_ASSERT registrations (plan only), the successor cut-over
(proposal only), promotion of any EQ/AUDITED proposal, `--affected` as a gate.

**Recommendation (section K): GO** for the one-line batch and its bounded RELEASES remeasurement;
**HOLD** everything else listed above.

## B. The 51-item adjudication matrix

Machine-readable: `docs/v2.3/f5-audit/adjudication_matrix.json` — per row: target, generator
identity (module@BASE, function, description, proposal index), frozen BASE, target-file SHA-256 at
BASE, regenerated mutant SHA-256, mutation category, campaign result, pilot result, null-render
attribution, equivalence evidence, behavioral counterexamples, review verdict, proposed disposition,
registry action, regression risk, recommendation, evidence references, unresolved questions.

**Reconciliation [FACT]:** 51 = **29** EQUIVALENT/UPHELD + **20** AUDITED/UPHELD + **1**
AUDITED/COUNTEREXAMPLE (`_watch` L975) + **1** EQUIVALENT/COUNTEREXAMPLE (`_watch` L976). Proposed
classes: 30 EQUIVALENT + 21 AUDITED. Confidence: 47 high, 4 medium (the two counterexamples and two
`_group` L313 items).

**Identity [OBS]:** all 51 mutants were regenerated from the frozen generator at BASE for this
matrix — 51/51 descriptions resolve to an exact generator output, digests computed fresh. The five
piloted rows' regenerated SHA-256 equals the pilot record's (5/5).

**How the recommendation was formed (and what it does not claim):**

- Equivalence is **not** inferred from the full suite finding no counterexample. A row's basis is
  the code-level argument (contract, observable outputs, consumers, exception paths, boundaries) plus
  the independent adversarial review. Pilot results are corroboration for the 5 piloted rows only and
  are not extended to the other 46.
- **ACCEPT** here means: accept the proposal *as an audit-record write* — data in
  `SURVIVOR-AUDITS.json`, no registry action, no code change. It is a recommendation for the Owner's
  per-item review; **no audit record has been written and nothing is promoted.**
- **HOLD** = medium-confidence argument that deserves the Owner's own read before acceptance.
- **REJECT** = the proposal as written is refuted by a standing counterexample.

Result: **47 ACCEPT, 2 HOLD, 2 REJECT.**

| # | target / mutant | class | review | conf. | pilot | recommendation |
|--:|---|---|---|---|---|---|
| 1 | `bundle.py::load` — L189 element 0 dropped | EQUIVALENT | UPHELD | high | KILLED(byte-pin only) | **ACCEPT** |
| 2 | `bundle_cli.py::_closed` — L511 sorted() -> list() | AUDITED | UPHELD | high | — | **ACCEPT** |
| 3 | `bundle_cli.py::_closed` — L512 string ')' emptied | AUDITED | UPHELD | high | — | **ACCEPT** |
| 4 | `bundle_cli.py::_declared` — L240 returns None | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 5 | `bundle_cli.py::_declared` — L242 returns None | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 6 | `bundle_cli.py::_group` — L312 returns None | EQUIVALENT | UPHELD | high | KILLED(byte-pin only) | **ACCEPT** |
| 7 | `bundle_cli.py::_group` — L312 string 'current' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 8 | `bundle_cli.py::_group` — L313 element 4 dropped | EQUIVALENT | UPHELD | medium | — | **HOLD** |
| 9 | `bundle_cli.py::_group` — L313 element 5 dropped | EQUIVALENT | UPHELD | medium | — | **HOLD** |
| 10 | `bundle_cli.py::_read` — L1092 element 1 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 11 | `bundle_cli.py::approve` — L690 string ' in the bundle' emptied | AUDITED | UPHELD | high | — | **ACCEPT** |
| 12 | `bundle_cli.py::continue_from` — L1047 tuple() -> list() | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 13 | `bundle_cli.py::coverage` — L745 string 'clause -> criteria. Every clause of | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 14 | `bundle_cli.py::main` — L1111 string "The project bundle's own tools (no | AUDITED | UPHELD | high | KILLED(byte-pin only) | **ACCEPT** |
| 15 | `bundle_cli.py::main` — L1113 string "write an example (authoring docume | AUDITED | UPHELD | high | — | **ACCEPT** |
| 16 | `bundle_cli.py::main` — L1114 sorted() -> list() | AUDITED | UPHELD | high | — | **ACCEPT** |
| 17 | `bundle_cli.py::main` — L1115 string 'a new directory' emptied | AUDITED | UPHELD | high | — | **ACCEPT** |
| 18 | `bundle_cli.py::main` — L1116 string 'derive every hash and spec id: the | AUDITED | UPHELD | high | — | **ACCEPT** |
| 19 | `bundle_cli.py::main` — L1118 string "the project's repository: HEAD and | AUDITED | UPHELD | high | — | **ACCEPT** |
| 20 | `bundle_cli.py::main` — L1120 string 'an earlier bundle whose still-bind | AUDITED | UPHELD | high | — | **ACCEPT** |
| 21 | `bundle_cli.py::main` — L1123 string 'approve one contract as a named hu | AUDITED | UPHELD | high | — | **ACCEPT** |
| 22 | `bundle_cli.py::main` — L1126 string 'human:<name> — the person approvin | AUDITED | UPHELD | high | — | **ACCEPT** |
| 23 | `bundle_cli.py::main` — L1128 string 'approvals, admission, calibration, | AUDITED | UPHELD | high | — | **ACCEPT** |
| 24 | `bundle_cli.py::main` — L1128 string 'each criterion, plainly' emptied | AUDITED | UPHELD | high | — | **ACCEPT** |
| 25 | `bundle_cli.py::main` — L1130 string 'the stories a run did not commit,  | AUDITED | UPHELD | high | — | **ACCEPT** |
| 26 | `bundle_cli.py::main` — L1135 string 'continue although main holds commi | AUDITED | UPHELD | high | — | **ACCEPT** |
| 27 | `bundle_cli.py::main` — L1136 string 'SHA256' emptied | AUDITED | UPHELD | high | — | **ACCEPT** |
| 28 | `bundle_cli.py::main` — L1137 string 'the evidence anchor the run printe | AUDITED | UPHELD | high | — | **ACCEPT** |
| 29 | `bundle_cli.py::main` — L1139 string "re-bind an earlier release's bundl | AUDITED | UPHELD | high | — | **ACCEPT** |
| 30 | `bundle_cli.py::main` — L1142 string 'the migrated bundle (a new file; n | AUDITED | UPHELD | high | — | **ACCEPT** |
| 31 | `bundle_cli.py::migrate` — L432 tuple() -> list() | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 32 | `bundle_cli.py::migrate` — L447 element 0 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 33 | `bundle_cli.py::migrate` — L447 element 1 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 34 | `bundle_cli.py::migrate` — L447 string 'contract' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 35 | `bundle_cli.py::migrate` — L447 string 'requirement' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 36 | `bundle_cli.py::seal` — L553 tuple() -> list() | EQUIVALENT | UPHELD | high | KILLED(byte-pin only) | **ACCEPT** |
| 37 | `bundle_cli.py::seal` — L590 tuple() -> list() | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 38 | `bundle_cli.py::seal` — L627 tuple() -> list() | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 39 | `bundle_cli.py::seal` — L634 tuple() -> list() | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 40 | `bundle_cli.py::seal` — L583 element 0 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 41 | `bundle_cli.py::seal` — L628 element 0 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 42 | `bundle_cli.py::with_commands` — L388 dict entry 0 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 43 | `process_effect.py::HARNESS/inside` — HARNESS L67 And swapped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 44 | `process_effect.py::HARNESS/main` — HARNESS L285 dict entry 0 dropped | EQUIVALENT | UPHELD | high | KILLED(byte-pin only) | **ACCEPT** |
| 45 | `process_effect.py::HARNESS/main` — HARNESS L285 dict entry 7 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 46 | `process_effect.py::HARNESS/main` — HARNESS L285 dict entry 8 dropped | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 47 | `process_effect.py::HARNESS/main` — HARNESS L285 string 'instance' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 48 | `process_effect.py::HARNESS/main` — HARNESS L286 string 'i' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 49 | `process_effect.py::HARNESS/main` — HARNESS L286 string 'fired' emptied | EQUIVALENT | UPHELD | high | — | **ACCEPT** |
| 50 | `process_effect.py::_watch` — L975 string 'RESULT' emptied | AUDITED | COUNTEREXAMPLE | medium | — | **REJECT** |
| 51 | `process_effect.py::_watch` — L976 string 'RESULT' emptied | EQUIVALENT | COUNTEREXAMPLE | medium | — | **REJECT** |

Rows needing the Owner's attention:

- **Rows REJECT (2): `process_effect.py::_watch` L975 and L976 `'RESULT'` emptied.** Counterexample
  stands (the mutant forces a later protocol re-read that fails open on an unreadable marker file).
  The Owner has accepted the disposition on the recorded reproductions (section D); the proposals
  as written — AUDITED resp. EQUIVALENT — must not be accepted.
- **Rows HOLD (2): `bundle_cli.py::_group` L313 element 4 dropped / element 5 dropped.** Upheld by
  review but argued at medium confidence; unpiloted (the piloted `_group` representative is the
  distinct L312 `returns None` row).

## C. The two confirmed RELEASES closure fixes

Both gaps are treated as CONFIRMED (owner §2). One registration closes both:

```
"aisef2/app/bundle_cli.py::RELEASES": ["tests/v2/test_pe8_cr8_compat.py"],
```

| owner criterion | evidence |
|---|---|
| Covers both confirmed mutants | **[OBS]** `'2.2.0'` key emptied (SHA `dd2da75e…`): `test_pe8_cr8_compat` green on the null render, red on the mutant; digest `f31a…` emptied (SHA `2a636528…`): same (null rc=0 ran=6 fails=0; mutant 1 fail). `pilot/attr_null_report.json`, `pilot/attr2_report.json` |
| Correct frozen target identity | **[FACT]** the key is an existing `TARGETS` key (not a new target); **[OBS]** before the edit `_v23_kills` resolves it to its 6 declared files, after to the same 6 + the new file, appended last. The current entry was measured on `2682d1ba` with 92 mutants / 26 survivors |
| No unrelated registry change | **[OBS]** sweep of `_v23_kills` over all 996 registry targets, before vs after: the delta is exactly this one target |
| Fail-closed conditions preserved | **[OBS]** `v23_admissible` and `target_problems` over all 180 committed entries: 0 differences; `v23_newest` (append-only prefix, I7) identical. **[FACT]** the edit adds one dict item; it removes or relaxes no check |
| No diagnostic suppressed | **[OBS]** `--affected` output byte-identical (671 lines, same reasons); every per-entry problem list identical |
| No authenticity bypass | **[FACT]** the registered file is committed at BASE (blob `ef87f5a3…`, added by `e9817341`); at remeasurement its bytes enter `identity.kill_files` like every other kill file and are byte-checked by `v23_admissible` from then on |

`test_v21_kills3_T03b.py` also behaviorally kills the `'2.2.0'` mutant but is registered to
`::migrate`; it is **not** added — `test_pe8_cr8_compat.py` alone covers both mutants, and the
minimal registration is one file. **[INF]**

Targeted regression plan for the change: section I. Not implemented.

## D. `_watch` survivors and Ruling D

Disposition maintained verbatim: **TEST-COVERAGE GAP — MUTANTS KILLED BY NEW TESTS; NO PRODUCT
DEFECT DEMONSTRATED IN THE EXECUTED REPRODUCTIONS.** L975/L976 disposition accepted by the Owner on
the recorded reproductions. **Ruling D remains OPEN.**

Red/green evidence preserved for all seven survivors (`watch_redgreen_evidence.json`; kill file
`tests/v2/test_pe8_deadline_integrity_kills.py` at `6bea8071`, green on unmutated source: 14 tests):

| mutant | mutated-source SHA-256 | red under the new tests | full-suite pilot (attribution) |
|---|---|---|---|
| L975 `'RESULT'` emptied | `98a8d31b…` | 1 failure (`ProtocolReadFailsClosed`) | not piloted |
| L976 `'RESULT'` emptied | `f319a577…` | 1 failure (`ProtocolReadFailsClosed`) | not piloted |
| L978 `'RESULT'` emptied | `d74cf42b…` | 1 failure (`ResultLandsAtTheBound`) | KILLED — 100 % rewrite-confounded |
| L995 OBSERVED→HARNESS_FAILED | `f94da5c4…` | 8 failures | KILLED — 100 % rewrite-confounded |
| L995 OBSERVED→UNSUPPORTED | `a6adb834…` | 7 failures | KILLED — 100 % rewrite-confounded |
| L995 OBSERVED→SUBJECT_DEADLINE | `a307d1e2…` | 7 failures | KILLED — 100 % rewrite-confounded |
| L995 OBSERVED→NON_CONTROLLER_SIGNAL | `0dfa9c81…` | 8 failures | KILLED — 100 % rewrite-confounded |

**[OBS]** For the five piloted mutants the SHA-256 in the red/green evidence equals the pilot
record's `mutated_source_sha256` — the same bytes were judged by both instruments.

Behavioral tests are kept apart from identity tests; rewrite-confounded failures are **not** counted
as behavioral kills:

| class | modules | what a failure means |
|---|---|---|
| Behavioral deadline integrity | `tests/v2/test_pe8_deadline_integrity_kills.py` (drives the real `_watch` with authenticated stamps) | the observation `_watch` returns changed |
| Behavioral closure | `tests/v2/test_pe8_cr8_compat.py` (indexes `RELEASES`, calls `load_for_release`) | the release table's behavior changed |
| Source-byte / digest identity | `test_v21_identity_bytes`, `test_v21_authority_limits` (source scan), `test_c2_delivery_experiment`, `test_c2_p5_acceptance`, `test_p5_plan_v22_proposal`, `test_qualification_release_mode`, `test_v21_conformance_ruling`, `test_v23_calibration_rows`, `test_v23_version_bump` | the committed bytes of a pinned file changed — true of **every** committed-canonical mutant, including the unmutated null render |

Deadline-test registration is **not** in the batch (owner §3). When the Owner opens that gate, the
registration is one more `V23_KILL_APPEND` line for `process_effect.py::_watch` with the same
preflight shape as section H, and a `_watch` remeasurement.

## E. EQ / AUDITED evidence review

| evidence tier | rows | what it establishes | what it does not |
|---|--:|---|---|
| Code-level argument + independent adversarial review UPHELD, high confidence | 47 | no reviewer found a reachable divergence in consumers, exception paths or boundaries **[OBS]** | a proof of equivalence |
| …of which additionally piloted under a full CI-parity suite, attribution clean | 5 | no behavioral test in 8,918 distinguishes the mutant **[OBS]** | anything about the 46 unpiloted rows; absence of a test is not equivalence |
| UPHELD, medium confidence | 2 | review found no counterexample | enough for acceptance without the Owner's read |
| COUNTEREXAMPLE | 2 | the proposal is false as written **[OBS]** (executed reproductions) | a product defect (none demonstrated) |

AUDITED (20 upheld) asserts a benign, documented survivor — a lower claim than EQUIVALENT (29
upheld); both are audit-record data. **[FACT]** None of the 21 survivor-bearing targets is in
`NO_AUDIT`, so audits are admissible in principle for all 51 rows.

**[OBS]** Audit records as data have zero effect on the legacy impact classification (E1,
byte-identical) and **[FACT]** in the round-v2.3 layer they only clear `unaudited survivor`
findings at read time. **The 29 EQ + 20 AUDITED remain un-promoted proposals** (hard hold).

## F. Successor cut-over — HOLD (proposal only)

`docs/v2.3/PROPOSAL-V23-SUCCESSOR-CUTOVER-001.md` stays separate from the registry batch; no
`mutation.py` edit implements it.

Review of the satisfaction predicate (a successor absent from the phase record is satisfied iff
its newest round entry is committed, `v23_admissible == []`, `target_problems == []`, and
`v23_retirement_problems == []`): **[FACT]** every condition is an existing fail-closed function;
failing any one leaves the original `has no mutation result` error verbatim; retirement alone grants
nothing. The seven negative controls each map to a distinct condition and are complete for the
failure classes they name.

Remaining risks to settle before any implementation:

1. **Mutant-census source [ASSUME].** `_problems_v2` checks `len(results) == t["mutants"]` — the
   entry's own count. Whether an entry's census equals the head generator's enumeration is enforced
   elsewhere (engine leg I5) for legacy targets; for successors the predicate should require it
   explicitly, or a self-consistent but shrunken entry could satisfy condition 3. Proposed eighth
   negative control: *entry lists fewer mutants than the head generator produces → stays RED.*
2. **`symbol_of` membership is an open Owner decision.** The proposal conditions the successor set
   on it ("if the Owner rules it in").
3. **Registry growth widens the branch.** The predicate keys on `set(V23_RETIRED.values())`; any
   future retirement inherits this satisfaction path without a new review. Each future retirement
   ruling should state that explicitly.
4. **Kill-set closure applies here too.** Section J's currency gap (recorded vs declared kill set)
   means "admissible and fully killed" is relative to the kill set the entry ran, not the one
   declared at head.
5. **Cost model correction.** The proposal's impact note assumes a `mutation.py` edit invalidates
   every runner-2 observation. Section G shows that holds for the legacy observation-reuse layer
   only; round entries are not runner-byte-bound. The cut-over's real blast radius must be
   re-derived with the section-H method when it is taken up.

## G. `--affected` — what the instrument is, what it measured, what it cannot say

The measured E0–E4 saturation finding is preserved unchanged. Identical outputs are **not** read as
"every change class has zero impact": they show that this instrument, at this basis, had no headroom
left to register any change. Five different things were being conflated; they are separate:

| layer | where it lives | what it responds to | status for this batch |
|---|---|---|---|
| **Impact classification** | `validation/v23/impact.py` `classify(root, base, head)`; `mutation.py --affected` calls it with `base` = the pinned v2.2.0 commit and no observations | drift of each *legacy* target's inputs between basis and head (rules I1–I9, R4–R8). It never reads round-v2.3 entries: by its own docstring, MEASURED is "never produced here" | **[OBS]** saturated at the release basis; unsaturated at a calibration basis (below) |
| **Reuse admissibility of observations** | `impact.py` `admissible()` (`:866`) | an observation record is usable only if bound to head's commit, kill-file bytes, runner tree and runner (`mutation.py`) | not exercised: `--affected` passes no observations, and by ruling of 2026-11-21 observations carry authority "none" |
| **Runner-SHA invalidation** | the line above, `runner_sha256 == blob_sha(mutation.py)` | any byte change of `mutation.py` makes every observation inadmissible | **[FACT]** applies to observations only. Round-v2.3 `v23_admissible` requires `runner_sha256` to be present and does not compare it |
| **Kill-set closure** | `_v23_kills` — consulted by the measurement path only | which files a *new* measurement runs | **[FACT]** engine rule I3 fires on a *dropped* kill file; no rule in either layer fires on a *grown* declared set (risk J-1) |
| **Audit-as-data** | `SURVIVOR-AUDITS.json`, read at read time by `audit_of` | clears `unaudited survivor` findings in the round layer | **[OBS]** no effect on the classification (E1) |

**Measurements.**

| run | basis → head | MEASURED | VERIFIED_REUSE | INVALIDATED | UNRESOLVED |
|---|---|--:|--:|--:|--:|
| E0–E4 (accepted record) | v2.2.0 → BASE `2682d1ba` ± four change classes | — | — | 671 listed, byte-identical ×5 | — |
| Preflight pair | v2.2.0 → `d17a901f`, without / with the batch line | — | — | 671 listed, byte-identical | — |
| Release basis, full states | v2.2.0 → `d17a901f` | 0 | **0** | 671 (I4 564, I1 103, record 4) | 324 (I6: no platform evidence) |
| **Calibration control C0** | `d17a901f` → `d17a901f` (Δ = ∅) | 0 | **496** (12,083 mutants) | 175 (I1 129, I8 42, record 4) | 324 |
| **Calibration C3** | `d17a901f` → `d17a901f` + the batch line | 0 | **0** | 671 (the same 175 + **496 × R6**) | 324 |

Read-outs:

1. **[OBS] The saturation is structural, and my earlier explanation of it was wrong.** The accepted
   record attributed it to the campaign's round records not being committed at BASE. The same 671
   appear at `d17a901f`, where all 180 entries are committed, and the full-state run shows zero
   VERIFIED_REUSE at the release basis: every classifiable legacy target is already INVALIDATED —
   564 through the conformance kill file `tests/v2/conformance/test_freeze_f1_f11.py` (I4), 103
   through target-slice drift (I1). Round entries play no part.
2. **[OBS] An unsaturated comparison exists and has been run.** With the engine's own calibration
   basis (`impact.py --classify --base REV`, read-only; 45 s for the control, 12 min for C3) the
   control has 496 targets of headroom, and the single batch line flips **all 496** to
   INVALIDATED R6 — *"import-time statements of validation/v2/mutation.py changed in S(kill
   file)"*. Every kill file's static closure reaches `mutation.py`, so any module-level edit of that
   file invalidates all legacy reuse. The other 499 targets do not move.
3. **[INF] This is the real origin of the "any `mutation.py` edit forces a global remeasure" cost
   model** — it is a property of legacy VERIFIED_REUSE (rule R6) and of observations (runner SHA),
   not of round-v2.3 entries. On this branch it costs the batch nothing: at the release basis there
   is no VERIFIED_REUSE left to lose **[OBS]**.
4. **[INF] It becomes a real cost the moment legacy reuse is re-established** by any future route:
   each later `mutation.py` edit would then re-invalidate every reused target. Registry lines, the
   deadline registration and the cut-over should therefore all land *before* any effort that
   depends on legacy reuse or on observations (risk J-8).

**Minimum controlled experiment for a meaningful unsaturated comparison** — recommended design, of
which the first two runs are already done: calibration-basis classify at the commit the change
would land on, one control (Δ = ∅) and one run per change class. Remaining classes (audit-data
append, comment-only runner edit, deadline-test registration) would cost ≈ 12 minutes each,
read-only, no measurement. **[INF]** Expected from rule R6 as written: a comment-only edit changes
no import-time statement and should leave the 496 untouched, which would separate "runner bytes"
from "module layout"; this is not yet measured. A per-target graded answer finer than that needs
admissible observations, which are runner-bound and carry no authority — not worth a campaign, and
none is proposed.

`--affected` is **not** adopted as an acceptance gate.

## H. Exact proposed registry diff (the ONE batch)

`docs/v2.3/f5-audit/batch/batch_registry.diff` — applies to `validation/v2/mutation.py` at
`d17a901f` (the file is byte-identical to BASE's: SHA-256 `bccf5b78…`):

```diff
--- a/validation/v2/mutation.py
+++ b/validation/v2/mutation.py
@@ -1503,6 +1503,7 @@
 V23_KILL_APPEND: dict[str, list[str]] = {
     "aisef2/orchestrate/story_runner.py::_attempt": ["tests/v2/test_v23_story_lifecycle.py"],
     "aisef2/app/run.py::execute": ["tests/v2/test_v23_story_lifecycle.py"],
+    "aisef2/app/bundle_cli.py::RELEASES": ["tests/v2/test_pe8_cr8_compat.py"],
 }
```

The batch contains this one line and nothing else. It uses the extension point the table's own
comment designates for "round-v2.3 kill-set growth for EXISTING targets, appended LAST at
measurement time", leaving the import-time tables byte-identical. **[FACT]**

**Before / after registry entry.** `V23_KILL_APPEND` has no key for `::RELEASES` before; after, the
key maps to `["tests/v2/test_pe8_cr8_compat.py"]`. `TARGETS["aisef2/app/bundle_cli.py::RELEASES"]`
is unchanged.

**Per-target justification.** `::RELEASES` — two campaign survivors (`'2.2.0'` key emptied; compiler
digest `f31a…` emptied) are behaviorally killed by a committed test that no declaration ever added
to this target's kill set (sections C, and D of the accepted record). No other target is touched.

**Expected kill-set selection change [OBS].** `_v23_kills("aisef2/app/bundle_cli.py::RELEASES")`:

| | files |
|---|---|
| before (6) | `test_v21_bundle_tools`, `test_v21_identity`, `test_v21_review`, `test_v21_continue_usage`, `test_v21_continue_integrity`, `test_v21_migrate_semantics` |
| after (7) | the same six, in the same order, + `tests/v2/test_pe8_cr8_compat.py` last |

All other 995 registry targets: identical kill sets before and after.

**Existing negative-control coverage [OBS, on the edited tree].**
`tests/v2/test_v23_execution_order_rule2.py` (12 tests — a table that omits or reorders an appended
kill file is refused), `tests/v2/test_no_dual_authority.py` (19 — authority inventory),
`tests/v2/test_pe8_cr8_compat.py` (6 — the registered file is green on unmutated source),
`tests/v2/test_v21_migrate_semantics.py` (59 — an existing RELEASES kill file): all exit 0, 0
failures. Controls that do **not** exist yet and are proposed with the implementation: the static
closure-control (a committed test naming a registered target's symbol is declared for that target
or explicitly waived; negative control: removing this line makes it fail).

**Rollback.** Before commit: discard the worktree — nothing else exists. After commit: revert the
one line. A RELEASES entry measured under the 7-file set stays in the append-only record as history;
it is byte-current only while its seven recorded kill files are unchanged, and the previous entry is
never rewritten. **[FACT]**

## I. Expected impact and compute cost — the remeasurement plan

Scope derived from the admissibility rules as they are written, then measured on a throwaway clone
at `d17a901f` (`batch/preflight_report.json`):

| class | scope | basis |
|---|---|---|
| Tests required to validate the registry | 4 modules above (96 tests, minutes) + the static closure-control written with the change (red-before / green-after) | **[OBS]** all green on the edited tree |
| Observations requiring remeasurement | **1 target — `bundle_cli.py::RELEASES`, 92 mutants, 7 kill files** | **[FACT]** only this target's declared kill set changes; the remeasurement is what makes the new coverage count |
| Previously collected observations that remain admissible | **119 targets / 2,316 mutants** fully admissible, unchanged; **21 targets** (RELEASES among them) whose evidence is byte-current and whose only finding is unaudited survivors | **[OBS]** `v23_admissible` over the newest entry of each of 176 targets, identical before and after the line |
| Observations invalidated by runner or registry drift from this batch | **0** in the round-v2.3 layer | **[OBS]** 0 of 180 entries change verdict; **[FACT]** no entry byte-binds `mutation.py` |
| Stale before and after, not caused by the batch | 36 targets / 1,873 mutants (`app/run.py` 25, `story_runner.py` 11 — measured on `9b30df44`, dirty identity, stale closure) | **[OBS]**; these are part of the 100 pre-existing blockers of the accepted record's section G — outside this batch |
| Legacy reuse (`impact.classify`) lost to the batch | **0 at the release basis** — nothing is VERIFIED_REUSE there before the line; at a calibration basis the same line would flip 496 targets / 12,083 mutants (R6) | **[OBS]** both figures (section G); the second is a property to plan around, not a cost of this batch |

**Compute budget.** 92 mutants at the measured campaign rate (46.7 mutants per worker-hour) ≈
**2.0 worker-hours**; proposed hard cap **4 worker-hours**, one worker, no parallel fan-out needed.
Validation probes: minutes. No full-suite run and no campaign is part of this batch.

**Procedure (after authorization, in this order).**

1. Apply the one-line diff on the authorized branch; write the static closure-control test; commit.
2. `ruff` + the four probe modules + the closure-control (red without the line, green with it).
3. Remeasure on the clean committed tree, worker environment guarded (PATH without the real
   `opencode`, XDG data/state/cache in scratch, COPY-tree baseline green before any "killed" is
   trusted): `python3 -P validation/v2/mutation.py --run-affected "aisef2/app/bundle_cli.py::RELEASES"`
   — **[OBS]** the target is in the affected set at `d17a901f`, so the flag accepts it.
4. Commit the appended round entry (append-only; supersession is read-time); re-run the
   admissibility sweep and report survivors before/after.

**Expected outcome.** **[INF]** the two closure-gap mutants become KILLED (26 → at most 24
survivors). **[ASSUME]** whether the new file also kills any of the other 24 RELEASES survivors is
unknown until measured; the remaining ones stay with their audit proposals / WEAK_ASSERT plan.

No remeasurement begins before authorization.

## J. Residual risks

1. **Currency gap — declared vs recorded kill set [FACT].** Nothing in `v23_admissible`,
   `_problems_v2`, `target_problems` or `check()` compares an entry's `kill_tests` with
   `_v23_kills(target)` at head. A kill-set growth therefore never makes an old entry non-current;
   this batch closes it for RELEASES only by an explicit remeasurement. The same gap is the
   mechanism by which the two RELEASES survivors persisted. A general control (entry kill set ⊇
   declared kill set, fail closed) is a design question for a separate ruling — it is not in this
   batch and no check was weakened to work around it.
2. **Runner / generator drift is not bound in the round layer [FACT].** `identity.env.runner_sha256`
   and `identity.generator` are required to be present, not compared with head. A future
   `mutation.py` change that altered the generator would not invalidate round entries by itself.
   For this batch the edit is one table line; **[FACT]** by inspection of the diff, no generator or
   runner code changes.
3. **The static closure-control does not exist yet.** Until written, nothing prevents the next
   target-naming test from being committed undeclared.
4. **Remeasurement surprises [ASSUME].** The 7-file run could expose an order or timing interaction
   the 6-file run did not; any TIMEOUT / INFRA class is refused by `_problems_v2` and would be
   reported, not audited away.
5. **Unpiloted proposals.** 46 of the 51 rows rest on argument + adversarial review alone.
6. **Qualification remains RED after this batch.** 21 survivor-bearing targets (pending audits /
   kill tests), 4 transition successors (cut-over held), 100 pre-existing stale. The batch moves
   two survivors, not the gate.
7. **`--affected` cannot confirm or refute any of this** (section G).
8. **Sequencing of `mutation.py` edits [INF].** Every module-level edit of `mutation.py`
   invalidates all legacy VERIFIED_REUSE (rule R6, measured at a calibration basis: 496 targets /
   12,083 mutants) and every observation (runner SHA). That costs nothing today — no reuse exists at
   the release basis — but it would cost a global re-derivation after any future re-establishment of
   legacy reuse. This batch, the deadline registration and the cut-over are three separate
   `mutation.py` edits; whichever of them the Owner eventually authorizes should land before such an
   effort, not after it.

## K. GO / NO-GO recommendation

| item | recommendation | kind of support |
|---|---|---|
| The ONE batched registry change — the single `V23_KILL_APPEND` line of section H | **GO** | **[OBS]** exact-delta sweep, 0-change admissibility sweep, green probes; **[OBS]** both mutants behaviorally killed by the registered file |
| RELEASES remeasurement wave — 1 target, 92 mutants, cap 4 worker-hours | **GO**, same authorization | **[FACT]** scope from the admissibility rules; **[INF]** expected outcome; **[ASSUME]** effect on the other 24 survivors |
| Static closure-control test written with the change | **GO** (test-only, red-before / green-after) | **[INF]** prevents recurrence of this gap class |
| Audit-record writes for the 47 ACCEPT rows | **Owner per-item review**; data-only, zero blast radius **[OBS]** — promotion stays held until the Owner rules | argument + adversarial review; 5 piloted |
| 2 HOLD rows (`_group` L313) | **HOLD** for the Owner's read | medium confidence |
| 2 REJECT rows (`_watch` L975/L976) | **REJECT as written**; disposition already accepted (D) | executed reproductions |
| Deadline-test registration (`_watch`) | **HOLD** — own impact gate + authorization (owner §3) | — |
| WEAK_ASSERT registrations | **HOLD** — plan only | — |
| Successor cut-over | **HOLD** — proposal only; five risks in F to settle | — |
| `--affected` as an acceptance gate | **NO-GO** | **[OBS]** saturated at the release basis; **[FACT]** blind to the round layer |
| Ruling D | **OPEN** | — |

The next Owner decision: authorize, or not, the one-line registry change and its bounded RELEASES
remeasurement.
