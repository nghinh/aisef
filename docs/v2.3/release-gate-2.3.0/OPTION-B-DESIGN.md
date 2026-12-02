# OPTION B — v2.3 cut-over, REPAIRED (prototype in clone `c_optB`; nothing merged)

Base `04706084`; repaired prototype `80d67503` (clone-local). `optB.patch` = `git diff 04706084 80d67503`, 4 files
+626/−6: `validation/v2/mutation.py` (+126/−2), `validation/v23/impact.py` (+36/−1), `validation/v23/ci_gate.py`
(+7/−3), new `tests/v23/test_v23_successor_cutover.py` (457). No `aisef2/`/`aisef/`/workflow/record byte;
`test_mutation_targets.py` is back to base. Tags: **[M]** measured (validation.txt, `repair/`), **[I]** inferred.
Repair round (11 defects → resolutions): validation.txt §R. **As shipped, B makes NO target MEASURED and every gate
output is the base's: B is a fail-closed mechanism, not a release path. B alone does NOT reach a green gate.**

**One rule, one place:** `mutation.v23_measured(root, why=None)` (`mutation.py:2833-2945`). Per target, its newest
committed round-v2.3 entry counts only if ALL hold: (1) **owner acceptance** — `impact.V23_ACCEPTED` (`impact.py:131`,
`None`) names a commit of HEAD's history whose `v2.3/MUTATION.json` holds the entry byte for byte and whose audit files
hold every survivor's audit row byte for byte; (2) clean COPY tree, `v23_admissible == []`, `target_problems == []`;
(3) **its own measurement** — `slice.func` is the symbol, `kill_tests == _v23_kills`, the results are exactly the
generator's mutants, `descriptions_sha`/`mutated_slices_sha`/`null_sha256` re-derived; (4) **currency, rule 5 with no
observation** — the runner's tree (COPY less the runner's own records, FS-4/tier C) is unchanged from `measured_on`
to HEAD, and `runner_sha256`/`tree_sha256` equal that tree's re-derived digests; (5) I6 claim; plus a sound
retirement for a V23_RETIRED successor. Readers: `problems_of` (P3 successors only, `:2959-2971`) and
`impact._measured` (`impact.py:1541`). The pin lives outside COPY, so setting it re-opens nothing.

## 1 Exact gate behaviour before/after

| gate | before `04706084` | after B as shipped (`V23_ACCEPTED=None`) [M] | after B + owner pin + final-tree campaign [I] |
|---|---|---|---|
| sealing `RoundV23.test_MUTATION_historical` | FAIL 8/8, 328 lines (324 I6 + 4 no-result) | identical: 328 | green only if all 995 rows MEASURED |
| `mutation.py --check` | exit 1, 125 FAIL | identical 125 (the 4 transitions lines stay) | STORY/WITHIN/RUN lines clear; `symbol_of` held |
| `mutation.py --check --states` | exit 1, F5 0/995 + 125 | identical | n/995 for n targets measured at the pinned tree |
| `ci_gate.py --tier rc` | exit 1, "995 of 995 … lack", 4 controls | identical verdict; **5** controls, all pass | same red until 995/995 |
| `mutation.py --affected` | 671 (derived) | 671, all INVALIDATED; 0 of 324 I6 (base `:3018`) | — |
| release.yml (`publish.needs` `:97`) | `tests`→sealing RED; `unit`×6, `wheel`, `staging` not run here; `governance` RED (`RELEASE-GOVERNANCE-FINDING.md:4` "Status: OPEN"); `v2-gate` RED (6 lines); `publish` blocked; mutation-incr `rc` RED, outside `publish.needs` | unchanged | unchanged |

## 2 Targets covered and excluded (crosstab.json; 995 F5 rows + `_Stages.advance`)

MEASURED today: **0** (no owner pin) [M]. Under a hypothetical pin at HEAD: **0 of 181** entries [M,
`repair/sweep_after_summary.txt`]: 119 admissible+clean entries pass every content check (acceptance, own-target,
kill set, generator, I6, audits) and fail only currency (runner tree moved since `measured_on`); 36 dirty, 22 unaudited
survivor, 4 stale bytes. Even at base the runner tree moved since every `measured_on` (`2682d1ba`→`04706084`: 3
files incl. `mutation.py`) [M]. **After the sprint's other work** (+47 audit rows, RELEASES and `_watch`
re-measured): still **0** [I] — `_watch` edits `mutation.py` (COPY); any later COPY commit moves the tree.

| group (crosstab) | targets | mutants | recorded | B today | needs under repaired B |
|---|---:|---:|---|---|---|
| newest entry admissible+clean (I1/I4 + STORY/WITHIN/RUN) | 117 | 2,286 | 17.0 wh | red (no pin; stale) | re-measure at final tree + pin |
| `symbol_of` | 1 | 23 | – | red both legs | + owner ruling |
| unaudited survivors only | 21 | 1,686 | 58.3 wh | red | survivors audited + accepted (110 today; 38 after the sprint) |
| newest stale/dirty | 36 | 1,873 | 103.4 wh | red | re-measure; their 40 survivors return |
| no round entry, F5 I4 | 496 | 12,083 | 178.9 wh | red | first v2.3 measurement |
| no round entry, F5 I6 | 324 | 10,007 | unknown | red | first measurement + `:3018` selection fix |

A green rc tier needs **all 995 targets (27,958 mutants by crosstab counts; ≥357.6 wh recorded for 670, unknown for
324) measured at ONE frozen runner tree**, T0 PASS there for every kill file, every survivor audited in rows the owner
accepts (today's 110 unaudited, the 40 that re-measurement of the 36 brings back, an unknown number of new ones; an
audit carries over only at identical source digest, index and description), the `symbol_of` ruling and the pin.

## 3 Treatment of existing mutation evidence

No record byte changes; the 181 entries and both audit files are read only. `v23_admissible`/`target_problems` are
unchanged: lists identical 181/181 before/after [M]. No legacy row moves; VERIFIED_REUSE not widened. The 119
admissible+clean entries are honest measurements of OLDER trees (content checks pass) — history, never MEASURED now.

## 4 Authenticity and currency enforcement

Enforced (each with a unit test, §5): owner acceptance of entry AND survivor audit rows (fail closed while `None`, a
non-40-hex or non-ancestor value); clean tree (catches a working-tree-only audit); admissible + clean; own symbol, kill
set, generator output and digests; `measured_on` an ancestor; runner tree unmoved since `measured_on` (an unbound
helper of a kill file re-opens it); recorded runner/tree digests authentic (145/145 non-dirty real entries' recorded
digests equal git's re-derivation at their `measured_on`, so real runs satisfy it [M]); I6. With Δ = ∅, I1–I5/I9
re-derive equal by construction. **Not enforced:** who measured — a hand-written bracket or a no-authority audit row
committed BEFORE the pin passes every content check; the owner's review at pinning is the only bar (W1-DESIGN §2.7(3);
signed provenance = A2/W2). Observations are not used (unwired, owner ruling 2026-11-21), so any Δ ≠ ∅ re-opens.

## 5 The seven negative controls (`tests/v23/test_v23_successor_cutover.py`, 18 tests, toy repos; all pass [M])

| control | mechanism | test (phase leg / F5 leg) |
|---|---|---|
| 1 missing successor entry | absent from `v23_newest` | `PhaseLeg.test_NEG1_…` / `F5Leg.test_NEG_every_entry_short…` |
| 2 uncommitted entry | I7 stub + dirty tree; F5 → UNRESOLVED dirty | `test_NEG2_…` / same |
| 3 dirty entry (true / unstated) | `v23_admissible` | `test_NEG3_NEG4_…` (subTests, reason asserted) / same |
| 4 inadmissible/malformed provenance (+ forged runner/tree, bad `measured_on`, dropped result, forged digest, kill set) | admissibility + rule (3)/(4) | same (17 forms, each refused for its own reason, even when pinned) |
| 5 unaudited survivor (+ working-tree audit, audit after the pin) | `target_problems`; clean tree; accepted audits | `test_NEG5_…` / `test_NEG_every_entry_short…` |
| 6 retired-symbol resurrection | `v23_retirement_problems` | `test_NEG6_…` / `test_a_target_with_no_phase_entry…` |
| 7 historical v2.2 replay untouched | other phases never call the rule; harness without it → no MEASURED; `replay_v22.py`, `test_v23_rounds.py` not edited | `test_NEG7_…` / `test_NEG_a_tampered…` |

Attack tests: `test_ATT_another_symbols…` (F1), `test_ATT_any_change…` (K1), `test_ATT_after_acceptance…` (F2b/F4),
`test_an_acceptance_that_is_no_commit…`; ci_gate's new control `F5Leg.test_CONTROL_…`. Load-bearing [M, `repair/weaken2*`]:
of 21 conditions switched off in memory 20 turn ≥1 test red (`v23_newest` is subsumed by the clean-tree check and the
pin); D1 ("any committed non-stub entry") turns `ci_gate.run_controls()` red. Real record [M, `repair/att/`]: the
doctorings replayed give 0 MEASURED with no pin, a pre-forgery pin ("not an entry of the owner-accepted record"; F3a
"audit row … not accepted") and a pin of the forged commit (F1a–e, F2a, F2c, F4 refused by content, F5 by the digests;
F2b/F3a only by currency, as real entries are stale — §4's residual).

## 6 Implementation effort

Done: the 4 files above; ruff clean. To land: owner approval; one batched registry change (`_watch` also edits
`mutation.py`); per accepted campaign a ledger entry + the `V23_ACCEPTED` pin. Real cost: a final campaign at one
frozen tree (§2, ~28k mutants). Owner records needed (none fabricated): W1-DESIGN §2.3 rule 5 amendment (records-excluded
Δ; MEASURED needs a pin); CI-TWO-TIER amendment (`:18` "79609ac7…, unedited", `:19` four controls); `symbol_of` ruling.

## 7 Required regression tests

New: the 18 tests above (always run). Edited existing tests: none (`test_mutation_targets.py` restored: its live-tree
assertions pin the successors red again). Must stay as base [M, §R]: 62 raw modules (importers of `mutation.py`/`impact.py`;
1,067 run, 0 fail, 0 regression id by id) and 19 sealing modules (0 regression, identical red messages); ci_gate's 5
controls. Not run: full suite, `test_replay_v22`, Windows/Linux/py3.11–3.13 unit legs, `wheel`, `staging`, `governance`.

## 8 Remaining release risk

- **Not release-ready; B changes no red.** Every gate is base-identical as shipped (§1).
- **Release chain:** `governance` RED (the `pypi` environment unprotected); `v2-gate` RED (pyproject 2.2.0, no
  `V2.3.0-STATUS.json`, frozen RC, ledger seq 12); 6 unit legs, `wheel`, `staging` unrun; new tests darwin/3.14 only.
- **Q0RoundV23 (sealing) RED**, 5 failures, messages identical before/after [M]: `…fixture_that_fails_it…` for
  `b1_bindings`, `currency_dag`, `destructive_authority`, `mutation`, and `…calibrated_and_the_committed_record_is_current`.
- **Ordering trap:** any COPY commit after the final campaign re-opens every MEASURED row — including the release
  ledger entry (`closure-evidence/v2/cycle2/RELEASE-DECISIONS.json`), `pyproject.toml` and STATUS files. They must
  land before the campaign, or the owner must rule the order.
- **Residual authenticity:** owner review at pinning is the only bar to hand-written brackets/audits (§4).
- **Pre-existing, not B:** `check()`'s read-time supersession (`mutation.py:2993`) still lets an appended admissible
  forgery clear its legacy line (5 cleared in the replay, as with base code); base `:3018` blocks all 324 I6 targets from
  `--run-affected`; single platform (all entries darwin; no Windows-claim target measured).

## 9 Blast radius (measured, `04706084` vs `80d67503`)

| file edited | could move | measured |
|---|---|---|
| `validation/v2/mutation.py` (COPY; `9c17bc12…`→`776c62d0…`) | runner/tree digests of future runs; R0; I9 | sweep of 181 entries: `v23_admissible`, `target_problems` and entry digests identical 181/181; admissible 119→119, clean 159→159, newest admissible 119→119; 0/181 bind the file; runner == head 1→0, tree == head 0→0 (presence-only in admissibility: no verdict moved); head runner tree `e3979dc3…`→`b6c92919…` binds future runs only; I9 components differing: none [M] |
| `validation/v23/impact.py` (not COPY; `79609ac7…`→`2e176deb…`) | engine digest quoted in docs (DISPOSITION.json, PIN-57, calib_*.json, `CI-TWO-TIER.md:18`, `F5-DISPOSITION-3/README.md`) | documentary for tests (`test_v23_ci_gate`, `test_v23_impact`, `test_v23_unregistered_checkers` green) but CI-TWO-TIER.md:18 is now false → owner amendment (§6) |
| `validation/v23/ci_gate.py` (not COPY; `b44fd50e…`→`9c28de1d…`) | rc/develop controls (4→5) | real rc run: 5 controls pass; D1 (file edit) turns them red |
| new test file (not COPY) | destructive-authority scan | same 2 pre-existing unledgered sites before/after |

`--check` 125 → 125 and F5 table 995/995 rows identical to base; sealing F5 leg 328 → 328; DAG 2/10 → 2/10 identical.
