# OPTION A — v2.3.0 release qualification policy for the mutation leg (prototype v5, repair round; nothing merged)

Clone `ws/clones/c_optA`, base `04706084`, v5 = clone commit `d0768dfe`; measured 2026-11-30 22:30 – 2026-12-01 00:38 +07 (darwin, CPython 3.14.7; generator also on 3.12.14).
Tags: **[M]** measured here · **[R]** read (file:line) · **[I]** inferred · **[P]** prior (`ws/out/C/FACTS.md`, the two attack reports).
`MP` = `validation/qualification/mutation_policy.py` (new) · `RQ` = `validation/qualification/release_qualify.py` · `T` = `tests/v23/test_v23_mutation_policy.py` (new).
Patch `optA.patch` (sha256 `20a02991…`): 4 files, +854/−12. Nothing under `aisef/`, `aisef2/`, `validation/v2/`, `validation/v23/`, `closure-evidence/` or any existing test file changes.

**Not release-ready.** Option A accounts for ONE structural red — the F5 leg of `test_MUTATION_historical` — and only with two owner inputs that do not exist (the ledger entry, and its independent pin in `test_v23_seq14_ledger.py`). As delivered the gate is RED. With them, a `v2.3.0` tag still fails (§1 list) and Q0RoundV23 stays red for causes Option A does not touch.

## 1 Exact gate behaviour before/after
Mechanism (precedent: the v2.1.0 allowlist; target-level, derived, pinned by digest, RED by default):
- `MP.derive()` runs `mutation.check()` unchanged, gives every printed line to the live target that owns it, and gives each of the 996 targets one class (`MP:120-151`). `MP.problems()` compares that with a committed policy and the owner's ruling entry (`MP:224-268`).
- `RQ.decide()` (`2.3.0` only): the failing method `v23.test_v23_rounds.RoundV23.test_MUTATION_historical` counts as `EXCEPTED [mutation-policy]` iff `MP.problems()==[]` (read AFTER the suite) and every raw failing id of it is an ASSERTION failure of a subTest `[P1]…[C2-P10]` raised by that very method of the class discovered from `tests/v23/test_v23_rounds.py` (`RQ.Result._bind`, `RQ:164`). Anything else: blocker. In the sealing tier RQ honours no test marker (`RQ:205-207`), as the raw discover it replaces.
- `tests.yml` `sealing` job: only the exact tag `v2.3.0` runs the suite through `RQ --version 2.3.0`; every other ref runs the raw discover, byte-identical.

| gate | before (04706084) | v5 as delivered (no owner input) | v5 + committed policy + owner entry + its seq-14-style pin |
|---|---|---|---|
| sealing `test_MUTATION_historical` (`test_v23_rounds.py:330-339`) | RED 8/8 subTests [P] | same bytes; RED 8/8 [M: `runs/r5_sealing_rounds.txt`, 20 tests / 16 failures, the base's set] | RED raw and printed under "RAW SUITE VERDICT" on every ref; on tag `v2.3.0` only it is counted as explained; nothing skipped |
| `mutation.py --check` | exit 1, 125 FAIL [M] | byte-identical [M] | unchanged. 125 lines owned: 122 EXCEPTION rows + 3 registered successors (STORY/WITHIN/RUN); 0 orphans [M] |
| `mutation.py --check --states` | F5 0/995 current [P] | exit 1, `F5 states: 0/995 current`; output byte-identical to the v1 run [M] | unchanged — the policy never reads F5 states |
| `ci_gate.py --tier rc` | exit 1, "995 of 995" [P] | exit 1, "995 of 995"; identical to the v1 run but the head sha [M] | unchanged: RED on the tag in `mutation-incr.yml`, not in `publish.needs` (`release.yml:97`) [R] |
| `release.yml` chain | tests (sealing RED) · staging · governance · v2-gate RED 6 lines [P] · publish blocked | identical, except the tag's sealing job runs RQ: FAIL, BLOCKER "policy … missing" [M] | sealing job passes only if the bound method is the only failing method — it is not (below) |

What stays RED on a `v2.3.0` tag after Option A with every owner input (each independent of the mutation leg):
1. The four raw legs above — by design, visible and named.
2. Sealing job, other failing methods: 8 RoundV23 methods [M] (CONFORMANCE_RULING, K_NOWORK, ORCH, P5_PROPOSAL ×2, P5_REVERIFICATION, PLAN, Q5); 2 destructive-authority tests (2 unledgered sites) [M]; `test_v23_sign.BackendPolicy.test_ci_never_skips_the_vectors` — the sealing job installs no `cryptography` (`tests.yml:95-107`; only `unit` does, `:43`) and `CI=true` makes it FAIL [M: python 3.12 without the backend, `repair/sign_nocrypto_CI_py312.txt`]; `test_v23_seq14_ledger` (`:46` "strictly 1..14") once any seq 15 exists, unless the owner amends it (§6) [M: attack setup].
3. Q0RoundV23: the round Q0 record `docs/v2.3/evidence/q0-round/Q0-CHECKER-CALIBRATION-V23.json` is absent [M], so `q0_round.record_problems` fails (`q0_round.py:131-133`) whatever the mutation leg does; its `mutation` checker also needs `check()==[]` (`checker_calibration.py:328-329`) [R]; other checkers are uncalibrated [P]. Option A explains none of it.
4. Round currency DAG, v2-gate (version/status/ledger, 6 lines), governance (pypi reviewer): untouched [P].

## 2 Targets covered and excluded
Every one of the 996 live targets (995 `TARGETS` + `_Stages.advance`) has one row; the 123 superseded/retired entries are not targets. F5 states are not consumed.

| class | today [M] | mutants | after the sprint [I] | composition |
|---|---:|---|---:|---|
| MEASURED_V23 | 118 | 2,293 round | 130 | V2.1 114 · P3 successors STORY/WITHIN/RUN (raw "has no mutation result" kept in the row) · `_Stages.advance` |
| CURRENT_V22_RULE — **not measured in v2.3** | 756 | 19,753 legacy | 756 | V2.1 496 (F5 I4) · P1 19, P2 32, P3 26, P4 68, P5 45, P6 26, C2-ORCH 5, C2-P10 39 (260, F5 I6) |
| EXCEPTION — **not measured, not qualified** | 122 | 5,461 legacy / 3,582 round | 110 | 21 unaudited-only (110 survivors) · 32 dirty + stale · 4 stale · 64 no round entry and stale legacy · **`symbol_of`**: admissible round entry, but not a registered successor (`V23_RETIRED`), so its "has no mutation result" is not waived (PROPOSAL-…-001 §Narrow: only "if the Owner rules it in") |

- v4→v5: exactly one row moved (`symbol_of` MEASURED_V23→EXCEPTION); 995 rows byte-identical; the new generator/runner/history checks refute 0 of today's 119 admissible newest entries (also 119/119 on 3.12.14) [M].
- After the sprint [I, `ws/out/A/reconcile.json`]: +47 audit rows fully audit 10 targets; RELEASES and `_watch` re-measured clean ⇒ 12 move to MEASURED_V23. Left 110: 9 unaudited-only (38 survivors: 36 MESSAGE_ONLY, 2 `_group` L313 on HOLD), 36 stale/dirty, 64 never measured, `symbol_of` (until the owner rules it in). Every re-measure moves a pin: re-derive and re-sign (intended).
- The bound sealing leg reads the 8 historical phases: 260 CURRENT_V22_RULE + 65 EXCEPTION + 3 successors [M].
- As delivered the gate accepts 0 targets. With the owner inputs: 874 pass on an evidence class (118 measured in v2.3 + 756 on the v2.2 rule, NOT measured in v2.3); 122 only by the owner's authority, as EXCEPTION.

## 3 Treatment of existing mutation evidence
- No record, audit or registry byte is edited, rebound or relabelled. A row cites its evidence by digest (`round`, `legacy`) and its live reason lines verbatim (`check`, `round_problems`).
- A round entry counts only through `v23_newest` (`mutation.py:1531-1550`) + `v23_admissible == []` (`:2722-2767`) and, new in v5, `MP.provenance_problems` (`MP:96-117`): the declared kill set; the entry's mutant list equals `m.mutants()` on the live source and `identity.slice.func` is the target's (refutes an entry copied from another target or hand-edited — F1/F2/F6); `identity.env.runner_sha256` is `validation/v2/mutation.py` at `identity.measured_on`, a commit in HEAD's history (C4f). Inadmissible newest entries are never dropped for the historical one (`check()` does that, `:2869`).
- "has no mutation result" is waived only for `set(V23_RETIRED.values())` (F10's generalisation is closed).
- CURRENT_V22_RULE proves module bytes = mutated bytes, mutants generated, survivors audited (`:2650-2719`). It does NOT prove kill tests unchanged since recording (I4: 13 `tests/v2` files moved [P]), platform (I6), I2, I5, I9.

## 4 Authenticity and currency enforcement
Recomputed on every run (≈70–90 s on this tree, dominated by the generator) — nothing cached. `MP.problems()` fails closed on:
- version ≠ `2.3.0`; a shallow clone, any `git replace` ref, or no git; git runs with `GIT_GRAFT_FILE=/dev/null` (a grafts file cannot cut history);
- policy missing, not HEAD's committed bytes, duplicate JSON keys, or sha256 ≠ the ledger entry's `POLICY_SHA256`;
- ledger not its committed bytes or duplicate keys (L3); not exactly one `AISEF_V2_3_0_MUTATION_QUALIFICATION_POLICY` with `approver: human:owner`; not a ruling entry (`ledger_digest.FIELDS`); `authority` empty, `<placeholder>` or **not quoting its canonical ruling digest** (seq-13 rule, L5); `VERSION`/`POLICY_SHA256`/`CLASS_COUNTS` ≠ the tree; **the entry rewritten or removed after it was first committed** (`released_evidence_guard.ledger_problems(first blob, HEAD)`, L2);
- **`pins`**: HEAD's git object id of every COPY part except closure-evidence (`aisef2`, `tests/v2`, `validation/v2`, …: everything a kill test can read) and of every evidence file — any byte moved after signing is RED (F5a, F7–F11);
- **history**: every committed revision of the round record and round audits is a prefix of HEAD's (in-place rewrite or deletion before OR after signing: F2, F4b, F6, F7, F7b, F8);
- `released_evidence_guard.check()` problems (F9, F10, L3 — no longer left to the unit job);
- uncommitted evidence by BYTES vs HEAD's blob, not `git status` (assume-unchanged, a broken index: D1, L4); a live target missing/extra; a row ≠ derivation; an EXCEPTION without that ledger id (`--derive` writes `null`); an orphan `check()` line.

Not enforced — stated limits [M/R]:
- **The owner is not cryptographically authenticated.** Like seq 13/14, the entry is trusted on commit rights: anyone who can commit can write a ruling entry whose authority quotes its digest (attack L0 on v5: GREEN [M]). v5 makes a casual or agent-written entry fail unless it follows the ruling form, makes it immutable once committed, and §6 adds an independent always-run pin. A real signature needs an owner key (`aisef2/journal/sign.py` exists; no owner public key exists) — owner decision.
- **A forged kill bracket in a NEWLY APPENDED entry** (F4: SURVIVED relabelled KILLED with another mutant's bracket rows copied, generator list unchanged) still derives MEASURED_V23; forged first and then signed, `problems()==[]` [M: `repair/att/first_sign_F4.out`]; only re-executing the mutant refutes it. In-place, it is RED (history). A fully consistent fabrication for a target whose mutant list equals the generator's is the same case.
- `tree_sha256` stays presence-only (recomputing it needs the COPY tree at `measured_on`, incl. 1.8 GB of closure-evidence). Bound subTest messages are printed raw, not matched line by line. `MP` is not Q0-calibrated. Kill tests are pinned from signing on, not against their recording time (I4).

## 5 The seven negative controls
Each is a unit test in `T` on a toy repository; the undoctored repository gives `problems() == []` (`T:145-146`). 31 tests pass, raw and `AISEF_SEALING=1` [M]. Each was also re-run against the real tree from a simulated-GREEN state (repair/att, §9 of validation.txt).

| control | mechanism | unit test → result [M] | real tree (re-run v5) [M] |
|---|---|---|---|
| 1 missing successor entry | no round entry ⇒ EXCEPTION ≠ recorded MEASURED_V23 (+ history) | `test_control_1…` RED | RED (11 lines): STORY → EXCEPTION, + history + pin lines |
| 2 uncommitted entry | `v23_newest` I7 stub; uncommitted evidence bytes | `test_control_2…` RED | RED (5): I7 + `uncommitted evidence` |
| 3 dirty entry | `identity.dirty` true/absent ⇒ inadmissible | `test_control_3…` RED (2 subTests) | RED (5): `measured on a dirty tree` |
| 4 inadmissible / malformed provenance | missing runner/tree digest, no identity, T0 not PASS, malformed results, other kill set, moved kill-file bytes; v5: fabricated runner digest, `measured_on` not a commit or not in HEAD's history, edited mutant list | `test_control_4…` RED (9 cases + kill-file move) | RED: no runner digest (5); kill file moved (10); fabricated runner/tree digest (5) — GREEN-by-limit in v4, now `runner_sha256 is not … at measured_on` |
| 5 unaudited survivor | `_problems_v2` ⇒ inadmissible | `test_control_5…` RED | RED (5): `unaudited survivor` |
| 6 retired-symbol resurrection | `v23_retirement_problems` line owned by no target | `test_control_6…` RED | RED (81): orphan `resurrected legacy symbol` |
| 7 v2.2 replay untouched | no pinned file edited; `sealing_gate.V23_PINS_HOLD`; Seq13Wiring | `test_control_7…` passes | untouched: no pinned/replayed file in the patch; V23_PINS_HOLD |

48/48 hand-made weakenings of `MP`/`RQ` turn `T` red (`repair/selfcheck5.txt`: 47/48 on `0fcab885`; the survivor — the placeholder clause, redundant for a plain `<…>` because the digest-quote rule also rejects it — is killed by a case added in `d0768dfe`, re-judged RED: `selfcheck5_only_placeholder.txt`).

## 6 Implementation effort
- Prototype: done. To land, ≈1–1.5 engineer-days plus owner review; 0 mutation worker-hours:
  1. owner: the seq-15 ruling entry (`seq, id, decision{VERSION, POLICY_SHA256, CLASS_COUNTS}, subject_to, cost`, `approver: human:owner`, `authority` in the owner's words quoting `ledger_digest.digest(entry)`), and a ruling that amends RELEASE-CHARTER §2 / F2 ("a sealing verdict is never masked") and W1-DESIGN A3 for 2.3.0 only; the ruling also decides `symbol_of` (EXCEPTION as derived, or into the successor set — a `V23_RETIRED`/registry change, outside this option);
  2. **in the same owner commit, amend `tests/v23/test_v23_seq14_ledger.py:46`** ("strictly 1..14") to "1..14 unchanged + seq 15 whose canonical digest is <owner's>": without it that always-run test is RED on all 6 unit platforms and in sealing [M]. It stays an independent witness (the seq-14 rule), not a loosening; any 2.3.0 PRODUCTION_PUBLISH entry needs the same amendment anyway. Not in the patch: the digest is the owner's;
  3. at the frozen RC: `MP --derive` (≈70–90 s), owner reviews every EXCEPTION row, authority filled, committed, digest pinned. Any later byte in a pinned COPY part or evidence file turns it RED until re-derived and re-pinned (intended);
  4. the sealing job's missing `cryptography` (§1.2) is a separate one-line fix, not part of Option A;
  5. register `MP` as a calibrated Q0 checker with a known-bad fixture (PIN-57 principle) — edits `validation/v2/checker_calibration.py` (COPY root), moves the Q0 record; not in the prototype.
- Cost on the tag: +≈70–90 s in the sealing job (generator over 118 entries; 60 s on 3.12 [M]).
- The tag path cannot be exercised before the tag: `RQ.main`/`run_suite` are covered by mocked-suite tests, not a real sealing run.

## 7 Required regression tests
- In the patch (31): positive case; version; derived-policy-is-RED; digest pin and committed-ness; ruling entry (8 cases incl. not-a-ruling, any-words, duplicate key, uncommitted); entry immutable once committed (rewrite, delete-and-re-add); missing/extra target; class/count drift; unexplained raw line; changed exception signature; inadmissible entry vs the v2.2 rule; successor-only waiver; controls 1–7; copied entry; history append-only (rewrite, delete, audit edit, grafts); pins (kill test, inert audit edit); uncommitted bytes vs status/assume-unchanged/corrupt index; replace refs and shallow clone; guard included; `decide` (6 never-explained cases); genuine-vs-impostor binding incl. `run_suite`; `main` (policy after suite; no markers in sealing); this tree RED without the owner's record; the `tests.yml` wiring.
- To add at landing: the owner's seq-15 pin in `test_v23_seq14_ledger.py`; the Q0 known-bad fixture for `MP`; one real sealing-tier `RQ --version 2.3.0` run on CI before the tag.
- Must stay green (run on v5 [M]): `test_v23_rounds`, `test_sealing_gate`, `p2/test_mutation_targets` (raw + sealing), `test_v23_ci_gate`, `test_v23_markers_meta`, `test_v23_testenv`, `test_meta`, `test_closure`, `test_release_gate`, `test_v23_sign`, `test_v23_release_governance`, `test_v23_platform_parity`, `test_v23_unregistered_checkers`, `test_v23_releases_closure_control`, `test_v23_q0_round`, `test_v23_b1_admissibility`, `test_v23_released_evidence_guard`, `test_v23_mutation_round`, `test_v23_version_bump`, `test_no_dual_authority`, `test_v23_seq14_ledger`, `p0/test_freeze_manifest`, `test_v21_candidate_evidence`; `ruff check .`.

## 8 Remaining release risk
- 756 targets / 19,753 mutants ship on the v2.2 rule, unmeasured in v2.3 (I4 for 496, I6/I1/I4/I5/I9 for 260) [P].
- 122 (110 projected) EXCEPTION targets are not qualified; each keeps Q0RoundV23 red, which is red for other reasons too (§1.3).
- Authority = commit rights (no signature); a forged bracket in an appended round entry is not refuted without re-execution (§4). Both are owner-visible residuals, not fixed here.
- The F5 engine stays 0/995; `mutation-incr / rc` RED on the tag; the owner must accept that in writing.
- Other sealing reds (§1.2) incl. the sign-backend and seq-14 tests; Option A alone releases nothing. One version only: 2.3.1 needs a new ruling.

## 9 Blast radius
Measured base (04706084) vs v5 [M: `runs/r5_*`, `check_before.txt`, `sweep_before.json`, `da_before.txt`]:

| file edited | round-v2.3 entries / legacy states whose admissibility changes |
|---|---|
| `validation/qualification/mutation_policy.py` (new) | 0 entries; its own classification moves 1 row (`symbol_of`, §2) — no entry's `v23_admissible`/`target_problems` changes |
| `validation/qualification/release_qualify.py` | 0 |
| `tests/v23/test_v23_mutation_policy.py` (new) | 0 — and 0 new destructive sites (`destructive_authority.check`: the same 2 lines) |
| `.github/workflows/tests.yml` | 0 |

- Sweep over all 181 entries: `v23_admissible == []` 119, `target_problems == []` 159, before and after; sweep JSON byte-identical (0 entries differ, 996 kill sets, `runner_sha256` unchanged — `mutation.py` not edited).
- None of the 180 paths bound by any entry's `closure`/`kill_files`/`enum_modules` is touched; none of the 4 files is in a COPY root, so no `pins`, `tree_sha256` or F5 state moves.
- `mutation.py --check`: 125 FAIL lines, byte-identical. Long legs re-run on `0fcab885` (= `d0768dfe` minus one subTest case in `T`): `--check --states` byte-identical to the v1 run; `ci_gate --tier rc` identical but the head sha; sealing `test_v23_rounds` (all but `test_replay_v22`) 20 tests, 16 failures, the base's set, Seq13Wiring/LedgerHistory/Coverage 8 ok [M, `runs/r5_*`].
