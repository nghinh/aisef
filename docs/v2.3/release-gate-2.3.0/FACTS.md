# C-FACTS — why the v2.3.0 release gates are red

Clone `ws/clones/c_facts` @ `04706084` (clean before and after), 2026-11-30 15:17–16:02 +07, darwin, CPython 3.14.7.
Tags: **[M]** measured here · **[R]** read in code (file:line) · **[I]** inferred · **[P]** prior material, not re-verified.
Per-target rows: `crosstab.json` (996 rows). Raw outputs are in the same directory (listed at the end).

## Key numbers [M]

| | |
|---|---|
| Universe | 996 targets = 995 `TARGETS` + 1 `V23_NEW_TARGETS` (`story_runner.py::_Stages.advance`). 991 have a live historical entry; 5 have none (4 `transitions.py` + `_Stages.advance`). 123 record entries are superseded/retired (not checked). |
| `mutation.py --check` | exit 1, **125 FAIL** = 121 "target changed since the mutation run" + 4 "has no mutation result". 871/996 targets clean. |
| F5, release basis `da3ea33f`→HEAD | 995 rows, **0 MEASURED, 0 VERIFIED_REUSE**. INVALIDATED 671 / 17,322 mutants (I4 564 / 14,004 · I1 103 / 3,318 · record 4 / 0); UNRESOLVED I6 324 / 10,007. Per target identical to `fsreck/calib_REL.json` @ d17a901f (0 differences). 1,630 s. |
| `ci_gate.py --tier rc` | exit 1: "995 of 995 targets lack valid MEASURED or VERIFIED_REUSE evidence" (controls passed). |
| Round record `closure-evidence/v2/v2.3/MUTATION.json` | 181 entries, 176 targets. Newest per target: **119 admissible**, 57 inadmissible (21 unaudited-only · 4 stale identity · 32 dirty + stale identity). 5,875 mutants: 5,719 KILLED, 156 SURVIVED (46 audited, **110 unaudited**). Recorded rows 643,275 s = 178.7 worker-h. |
| No round entry | **820** targets (22,090 legacy mutants). |

Contingency, F5 component × `check()` × newest round entry (targets / legacy mutants / round mutants):

| F5 (release basis) | check() | round entry | targets | legacy mut. | round mut. |
|---|---|---|---:|---:|---:|
| I4 | PASS | none | 496 | 12,083 | – |
| I6 | PASS | none | 260 | 7,670 | – |
| I6 | STALE | none | 64 | 2,337 | – |
| I1 | PASS | admissible | 83 | 1,710 | 1,710 |
| I4 | PASS | admissible | 31 | 405 | 405 |
| I4 | STALE | dirty + stale identity | 21 | 581 | 581 |
| I1 | STALE | dirty + stale identity | 11 | 544 | 549 |
| I4 | STALE | unaudited survivors only | 13 | 888 | 888 (48 unaud.) |
| I1 | STALE | unaudited survivors only | 8 | 738 | 798 (62 unaud.) |
| I4 | STALE | stale identity (clean) | 3 | 47 | 47 |
| I1 | STALE | stale identity (clean) | 1 | 326 | 696 |
| record | NO_RESULT | admissible | 4 | 0 | 194 |
| (no F5 row) | PASS | admissible | 1 | 0 | 7 |

## Q1 — why the legacy (F5) leg blocks 995/995

The leg is `impact.classify(ROOT, BASE=v2.2.0, HEAD)` with **no observations**. Consumers: `ci_gate.py:176,191-194` (rc
tier, all 995); `mutation.py --check --states` (`mutation.py:2965-2971`); `RoundV23.test_MUTATION_historical`
(`tests/v23/test_v23_rounds.py:204-207,235-245,330-339`), which reads only the 8 `V22_HISTORICAL` records — 324 entries.

Which rule fires (first failing rule wins, so later rules were never evaluated for a target) [M]:
- **I6, 324** (`impact.py:1118-1119`, "no platform evidence"): every live entry of P1 19 · P2 32 · P3 38 · P4 68 · P5 45 ·
  P6 78 · C2-ORCH 5 · C2-P10 39. Runner-1 rows carry no traceback tail or worker record. **None of the 324 has a round entry.**
- **I1, 103** (`impact.py:1143-1146`, V2.1 record): `process_effect.py` 78, `story_runner.py` 11, `bundle_cli.py` 9,
  `bundle.py` 2, `destructive_authority.py` 2, `run.py` 1. All 103 have a round entry (83 admissible).
- **I4, 564** (`impact.py:1166-1174`, V2.1 record): every row names the same file, `tests/v2/conformance/test_freeze_f1_f11.py
  (Conformance)` (edited at b939506c). That is the first hit only — see Surprise 3.
- **record, 4** (`impact.py:1427`): the four `transitions.py` targets, no entry in the P3 record.

MEASURED is never emitted for a mutation target [R]: `impact.py` has 13 `done("INVALIDATED")`, 4 `done("UNRESOLVED")`,
2 `done("VERIFIED_REUSE")` and no `done("MEASURED")`; docstring `:8` says "never produced here". The only `"MEASURED"`
producers in the repo are `currency_dag.py:147` (DAG nodes) and `release_calibration.py:229` (calibration rows).

What a target would need on the release basis [R]:
- **MEASURED**: the engine would have to read the round record. It does not: `_live()` (`impact.py:1410-1428`) walks
  `RECORDS × PHASE_TARGETS` only; `V23_REL` is not referenced anywhere in `impact.py`.
- **VERIFIED_REUSE**: all of I7 (entry byte-equal to v2.2.0's), I6 (platform evidence, family = claim), I1 (slice
  unchanged), I3, I4 (no changed existing segment of any `tests/` file in S(F)), I5, I9 — and then **either Δ = ∅**
  (`impact.py:1193-1194`; impossible for any release that changes a COPY root) **or** an admissible observation of every
  kill file. No gate passes observations, so `impact.py:1269-1271` returns `INVALIDATED R1` whenever Δ ≠ ∅. Even with
  observations, `RESOLVED_SITES` is empty (`impact.py:134`) and `aisef2/invariants/registry.py` has 9 open computed-name
  sites (`:206-239,417`) [M] reached from `tests/v2/__init__.py:4`, so R8 (`impact.py:1331-1335`) fires [I].
  ⇒ at any HEAD whose COPY roots differ from v2.2.0, 0 targets are current by construction; re-measuring cannot change it.

Frozen design vs code:
- §2.3 rule 5 (`W1-DESIGN.md:98`), a v2.3 entry is MEASURED when its recomputed identity matches and R0–R8 from
  `measured_on` fire nothing: **not implemented.**
- §2.3 rule 1 (`:77-95`), `state_problems` and an engine-backed `check(root, *, states=None)`: **not implemented** (no
  such function or parameter in `mutation.py`).
- §2.5 staged cut-over (`:220`), the commit that "lands with the measurements (or the owner ruling) that clear the 327":
  **neither exists** — 0 of the 324 measured; no I8/PLAT-1 ruling (`:186`; the engine pins Option C only, `impact.py:127-129`).
- §2.4.5 (`:183`), measure INVALIDATED ∪ UNRESOLVED(I6) ∪ new: implemented (`mutation.py:2994-2996`), but written to a
  record the engine never reads, so `--affected` cannot shrink.
- Amendment A3 (`:1432-1436`) keeps "F5 rc tier exits 0", sealing and the round battery mandatory for the final RC.

## Q2 — why round-v2.3 evidence is not consumed by the legacy gate, and who does consume it

Not consumed [R]: `ci_gate.main` → `impact.classify` → `_live()` reads phase records only → `judge()` compares each
historical entry against v2.2.0. `test_MUTATION_historical` loads each raw phase record (`test_v23_rounds.py:337`), calls
`m.problems_of(record, ROOT, phase)` (`:238`) with **no** `v23_substituted`, and requires an F5 state in (MEASURED,
VERIFIED_REUSE) per live entry (`:241-244`). Only the STALE suffix is filtered (`:66,238`), so the four "has no mutation
result" lines also stay red in subTest P3 [M].

Consumed (read-time supersession) [R]:
- `mutation.check()` `mutation.py:2857-2877`: `v23_newest` (`:1531-1550`, HEAD-committed prefix, I7 stub for uncommitted) →
  `adm` = entries with `v23_admissible == []` (`:2869`) → `problems_of(v23_substituted(record, adm), …)` (`:2875`);
  new targets at `:2861-2862`.
- Through `check()`: the Q0 `mutation` checker (`checker_calibration.py:328-329,710-718`) → `Q0RoundV23` (sealing);
  guard sets that shell out to `mutation.py --check` (`c2_orchestration_repair.py:118` and the c2_* builders).
- `b1_bindings_check._v23_accepts` (`b1_bindings_check.py:14-31`); `--run-affected` (`mutation.py:2988-2996,3057`).

## Q3 — the 125 `--check` lines by mechanism [M]

| mechanism | lines | targets by file | mutants |
|---|---:|---|---:|
| (a) newest round entry inadmissible **only** for unaudited survivors | 21 | bundle_cli 16, process_effect 3, bundle 2 | 1,686 (110 unaudited), 58.3 wh recorded |
| (b) newest round entry stale and/or dirty (all measured at 9b30df44, 2026-11-23) | 36 | run.py 25, story_runner 11 | 1,873, 103.4 wh recorded |
| – of which dirty + stale identity | 32 | run.py 22, story_runner 10 | 1,130 |
| – of which clean but stale identity | 4 | run.py 3, story_runner 1 | 743 |
| (c) no round entry and the legacy entry is stale | 64 | old_path_audit 33, format3 19, event 9, terminal_state 2, story_state 1 (P6 52, P3 12) | 2,337 |
| (d) no mutation result | 4 | transitions.py STORY, WITHIN, RUN, symbol_of | 194 measured, unused |

(b) stale identity = recorded `identity.closure`/`enum_modules`/`kill_files` hashes no longer match (`mutation.py:2755-2763`):
`arch/enums.py`, `journal/event.py`, `journal/format3.py`, `story_state.py`, `terminal_state.py` for all 36; `bundle.py`,
`bundle_cli.py`, `calibrations.py`, `process_effect.py` for the 25 run.py targets; `tests/v2/test_v21_identity.py` for 20.

Why (a) and (b) print "target changed … re-run it": `check()` substitutes only admissible entries (`:2869`), so an
inadmissible newest entry is dropped and the **historical** entry stays in force; its `source_sha256` is the v2.2-era
module digest, so `_problems_v2` (`:2655-2657`, V2.1 runner-2 entries) or `target_problems` (`:2709-2711`, P3/P6) prints
the stale line. The entry's own problems ("unaudited survivor", "measured on a dirty tree", "identity.closure[…] no longer
matches") are printed only for `V23_NEW_TARGETS` (`:2862`), never for a registered target: the message names the wrong
cause for 57 of 121 lines. With no round record the rule gives 239 lines (235 stale + 4); supersession clears 114.

## Q4 — the four `transitions.py` targets vs PROPOSAL-V23-SUCCESSOR-CUTOVER-001 [M unless tagged]

| claim | verdict |
|---|---|
| committed round entries exist and pass `v23_admissible` | TRUE. Indexes RUN [44], STORY [45, 48], WITHIN [46, 49], symbol_of [47, 50]; newest: `v23_admissible == []`, no I7 stub, `dirty` false, kill set == `_v23_kills`. |
| `target_problems == []` | TRUE. 102 + 25 + 44 + 23 = 194 mutants, all KILLED, 0 survivors. |
| red via `problems_of` (`:2846`) "has no mutation result" | TRUE; the line is `mutation.py:2847` at HEAD (off by one). All four are in `P3_TARGETS` (`:224-227`); the P3 record has 52 entries and none for them. `v23_substituted` (`:1553-1556`) can only replace an entry already in the record, never add one. |
| round leg validates only `V23_NEW_TARGETS` | TRUE (`:2861-2862`; the dict holds `_Stages.advance` only, `:1496-1500`). |
| `v23_retirement_problems == []`; retired symbols absent, provenance present | TRUE. `_OUTCOMES`, `_WITHIN`, `_RUN` are in the P3 record and absent from source. |
| impact note: editing `mutation.py` invalidates "every runner-2 observation" (`impact.py:866`) | TRUE only for `observe.py` observation records (R0), which no gate consumes. It does **not** stale the round entries under `check()`: `v23_admissible` requires `identity.env.runner_sha256` to be present, not equal (`:2752-2754`); 0/176 entries bind `mutation.py` bytes; the 176 entries carry 5 distinct runner digests and only 1 equals HEAD's. |
| not stated in the proposal | An always-run unit test pins the current red: `tests/v2/p2/test_mutation_targets.py:136-139` asserts `"<succ> has no mutation result" in mu.check(ROOT)` for STORY/WITHIN/RUN; `:141` asserts `old_path_audit.py::check` is stale; `:164` asserts the gate is red. The cut-over turns `:136-139` red unless edited in the same commit. `symbol_of` is not in `V23_RETIRED` (`:2784-2788`), so the proposal's condition set needs the owner's ruling to cover it. The F5 leg stays red for these four regardless (`impact.py:1427`). |

## Q5 — every gate a `v2.3.0` tag meets (release.yml, trigger `push: tags vX.Y.Z`, `:30-32`)

| job | if / needs | asserts | today |
|---|---|---|---|
| `stable-tag` `:38-52` | – | ref is exactly `vX.Y.Z` | passes [R] |
| `tests` `:54-56` → tests.yml `unit` ×6 (`:9-84`) | needs stable-tag | raw `unittest discover -s tests -q` under `owned_run` (the allowlist path is `v2.1.0` only, `:59-63`), then `v1_evidence_guard`, `released_evidence_guard`, clean `closure-evidence/` | suite NOT RUN (forbidden); both guards PASS on the clean clone [M]; Windows/Linux legs unknown |
| tests.yml `sealing` `:95-107` | `if` master or tag | `AISEF_SEALING=1` full discover | **RED** — details below |
| tests.yml `lint` `:113-121` | – | `ruff check .` (0.16.4) | PASS [M] |
| tests.yml `wheel` `:128-172` | – | build, twine, packaging, install smokes | not run (needs pip/network) |
| `staging` `:58-60` → staging.yml build / install ×2 / repro ×4 | needs stable-tag | one build, sha256, clean installs, reproducibility | not run |
| `governance` `:67-80` | – | `pypi` environment has a required reviewer and tag-only policy (GitHub API) | not run (network); OPEN per RELEASE-GOVERNANCE-FINDING.md [P] |
| `v2-gate` `:82-94` | needs stable-tag, governance | `v2_release_gate.py 2.3.0` | **FAIL, 6 lines** [M]: frozen RC is 2.2.0; shipped files differ from the RC; pyproject is `2.2.0`; no `V2.3.0-STATUS.json` (2 lines); ledger's last PRODUCTION_PUBLISH is seq 12 for 2.2.0 |
| `publish` `:96-120` | needs stable-tag, tests, staging, v2-gate; environment `pypi` | sha256 of staged files, `release_rc --verify-dist`, upload | blocked |
| mutation-incr.yml `rc` `:60-81` | `if` tag (own workflow, tag filter `:24`) | `ci_gate.py --tier rc` | **FAIL exit 1, 995/995** [M]. Not in `publish.needs` — see Surprise 4 |

Not triggered by a stable tag [R]: staging.yml's own filter (rc/dev), qualification, b1-*, conformance, pins, diagnostic.

Sealing tier, what I ran (`AISEF_SEALING=1`, one module each, `-k` selection) [M]:
- `tests/v23/test_v23_rounds.py` without `test_replay_v22`: 20 tests, **16 failures**.
  - `test_MUTATION_historical`: 8/8 subTests fail (324 `UNRESOLVED (I6…)` + the 4 no-result lines in P3).
  - Round currency DAG (`currency_dag.validate(round="v2.3")`, `gate_currency_dag_v23.json`): **2/10 current**
    (P10-COHORT, P10-PROFILE). Root causes: CONFORMANCE-RULING "aisef2/probe/process_effect.py: changed since v2.2.0 and the
    round states no reason"; P5-PROPOSAL "…/v2.3/P5-PLAN-V2.2-PROPOSAL-1.json does not re-derive from the tree"; Q5 "stale:
    kernel_2_1 recorded d9be340e…, now fa83a4f3…". Downstream: P5-FALSIFIABILITY, P5-REVERIFICATION, PLAN, K-NOWORK, ORCH.
    Failing counterparts (8): CONFORMANCE_RULING, K_NOWORK, ORCH, P5_PROPOSAL ×2, P5_REVERIFICATION, PLAN, Q5.
  - Green (11): test_P10_COHORT, test_P10_PROFILE, test_v22_selection…, Seq13Wiring ×3, Coverage ×4, LedgerHistory.
- The six `GATED` tests that are not replayed: 4 pass; **2 fail** — `test_destructive_authority.py::Checker.test_this_tree_…`
  and `test_invariants.py::MutationAuthority.test_INV_MUTATION_AUTHORITY_…`: `destructive_authority.check(ROOT)` reports two
  unledgered sites, `tests/v2/test_pe8_deadline_integrity_kills.py:203` (added 0b1567b8) and
  `tests/v23/test_v23_calibration_round_version.py:51` (added 5d222c90). `test_sealing_gate.py`: 3/3 pass.
- The 11 `V22_REPLAYED` tests and the v2.2 Q0 class are skipped at HEAD (pins hold; Seq13Wiring green).

Only read: `test_replay_v22` (clones v2.2.0 and re-runs the whole v2.2 Q0 calibration; up to 3,600 s per test) and
`Q0RoundV23`/`Q0Wiring`. Q0RoundV23 is red [I]: `docs/v2.3/evidence/q0-round/Q0-CHECKER-CALIBRATION-V23.json` is in no ref
of the clone (`q0_round.py:131-133`), and three checkers have a non-empty clean [M] — `mutation` 125,
`destructive_authority` 2, `currency_dag` 8 (`checker_calibration.py:191,289,329`; calibrated needs `[]`, `:718`).

## Q6 — the 820 legacy targets with no round entry

Under `check()` [M]: **756 current** (19,753 mutants), 64 stale. The 756 = V2.1 496 (all F5 I4) + P1 19, P2 32, P3 26,
P4 68, P5 45, P6 26, C2-ORCH 5, C2-P10 39 (260, all F5 I6). The 64 stale are all F5 I6 (P6 52, P3 12).
No legacy entry is carried by Option C today (0 of 991): `bundle_cli.py` moved past the ruled digest.

What the v2.2 rule compares [R] (`mutation.py:2699-2719`; runner 2 `:2650-2696`): the LF sha256 of the **whole target
module in the working tree** vs the entry's `source_sha256`; `mutants != 0`; every survivor audited; for runner-2 entries
their internal consistency. Nothing else.

What F5 compares instead:
- **I1** (`impact.py:1124-1146`): the target's slice (its segment, same-module segments it references, imports and module
  statements) at v2.2.0 vs HEAD, and that the entry was current at v2.2.0. Narrower than the whole-file digest.
- **I4** (`:1166-1174`): the exact text of every existing top-level segment of every `tests/` file in S(F), per kill file.
- **I6** (`:1112-1121`): the platform family proven by the entry's own traceback frames or a committed worker record.

Risk the v2.2 rule does not exclude for the 756:
1. **Kill tests moved (496).** 13 `tests/v2` files changed existing segments since v2.2.0. The recorded KILLED verdicts
   came from test bytes that no longer exist; whether each mutant still dies is unmeasured. `check()` never reads
   kill-test bytes and never compares `kill_tests` with `TARGETS` (I3).
2. **Platform unproven (260).** Because I6 fires first, I1/I4/I5/I9 were never evaluated for these: their kill-test
   currency is unknown, not clean.
3. **Never bound**: code the target calls in other modules (I2), the mutant generator (I5), runner settings (I9), and
   whether a historical entry is the committed one (I7; phase records are read from the working tree, `:2875`).
   How many of the 756 would also fail I2/I5/I9 is not measured — the engine stops at the first rule.

## Surprises (against the prior material)

1. **The round currency DAG is 8/10 INVALIDATED and two GATED destructive-authority tests are red.** Neither is in
   `verify_scratch/wf2_gates.txt` (it lists the DAG as "not verified"). These are sealing-tier reds with no mutation cause.
2. **The cut-over proposal is incomplete in two ways** (Q4): an always-run unit test asserts the successors are red, and
   the "edit to mutation.py forces re-measurement" impact note does not hold for round entries under `check()`.
3. **"I4 564 — all from one changed file" is a first-hit artefact.** By the engine's own segment rule, all 13 modified
   `tests/v2` files carry a changed existing segment (`i4.py` output) [M], and S(F) holds all of `tests/v2` through the
   literal `registry.TESTS_V2 = "tests/v2"` (`registry.py:40`, `impact.py:971-977`) [I]. Fixing or excluding
   `test_freeze_f1_f11.py` alone would not clear I4.
4. **The rc tier does not gate publication structurally.** `publish.needs` is `[stable-tag, tests, staging, v2-gate]`
   (`release.yml:97`, pinned by `tests/test_release_gate.py:85`); mutation-incr.yml is a separate workflow. The F5 leg in
   the publish path is `test_MUTATION_historical` (sealing job): 324 targets, not 995 (wf2_gates notes this; confirmed).
5. **None of the 324 I6 targets was ever measured in round v2.3**, and all 36 newest entries measured at 9b30df44 (the E5
   campaign) are inadmissible. Usable round evidence today: 119 targets / 2,316 mutants / 17.0 of 178.7 recorded worker-h.
6. **`_Stages.advance` is outside the F5 table and outside `ci_gate._registry()`** (`ci_gate.py:78-81`): its 3 audited
   survivors are judged by `check()` only.
7. `release_qualify.py`'s 2.3 "typed marker" path is wired into no workflow; a `v2.3.0` tag runs the raw suite.

Confirmed from prior material: 125 = 21 + 36 + 64 + 4; 110 unaudited; RELEASES 11,377 s; F5 counts; v2-gate red by design.

## Ran vs read, and files

Ran in the clone, all through `genv.sh`: `mutation.py --check`; `impact.py --classify --json`; `ci_gate.py --tier rc`;
`v2_release_gate.py 2.3.0`; `ruff check . --no-cache`; both evidence guards; the sealing tier of `test_v23_rounds.py`
(minus the replay), the six non-replayed GATED tests and `test_sealing_gate.py`; `currency_dag.validate(round="v2.3")`.
Read only: full unit suite, `test_replay_v22`, Q0 round, wheel, staging, governance, publish. No mutant was executed.

Under `ws/out/C/`: `crosstab.json` · `classify_release.json` (+ `.stdout`) · `check.stdout` · `gate_ci_rc.txt` ·
`gate_v2_release.txt` · `gate_lint.txt` · `gate_evidence_guards.txt` · `gate_currency_dag_v23.json` · `sealing_rounds.txt` ·
`sealing_gated.txt` · `summary.json` · scripts `facts.py`, `q.py`, `q4.py`, `i4.py`, `r8.py`, `dag.py`, `run_gated.sh`.
