# D-procedure — what a v2.3.0 release requires, and where 04706084 stands

Base: IW `integ/pe8-batch1` @ `04706084` (clean). Measured 2026-11-30 15:20–15:58 +07 in clone `d_proc` (darwin arm64, CPython 3.14.7, guarded env). Raw outputs: `<SCRATCH>/ws/out/D/run/`.
Tags: **[M]** measured here · **[R]** read at file:line · **[N]** session note, not re-verified · **[I]** inferred. No network contacted (`gh` not run). The clone was clean (`git status` empty) after every run; the one prototype edit (§4) was reverted.

## 0. Bottom line
- **A v2.3.0 tag is not reachable from 04706084.** `v2-gate` fails on 6 counts [M]; the `sealing` job (a `needs` of publish, via `tests`) is red on at least 4 counts — 2 gated tests run red here, 2 more established by measured inputs (§6); governance and publish authority are owner-only.
- **The frozen procedure puts the tag after W2–W5 → CODE-FREEZE → one RC campaign** (plan target publish ≤ 2027-02-26, a target not a commitment: ACCELERATED-DELIVERY-PLAN.md:122-124, :312). As committed, MASTER-CHECKLIST has 68 in-scope NEW_WORK + 9 OWNER_DECISION rows unticked and 7 lane branches are unmerged. A narrower v2.3.0 needs a dated owner charter amendment (RELEASE-CHARTER.md:31-32, :77-79).
- **New finding [M]:** the `destructive_authority` checker is red (2 unledgered `unlink` sites in test files). It is not in ledger seq 14's REMAINS_RED list (3 checkers, 56/59); Q0 is now **55/59**, and two sealing-GATED tests fail. Unit tier and branch CI cannot see it (both tests are gated).
- **13 commits have never run CI**: 5 pushed only to `origin/evidence/**` (no workflow filter matches) + 8 on no remote.

## 1. Version and branches
| Item | Current value | Evidence |
|---|---|---|
| Package version | `2.2.0` (already on PyPI) | pyproject.toml:12 [R]; BASELINE.md:12 [R] |
| Version constants | none in `aisef2/`; `aisef.__version__` reads installed metadata | aisef/__init__.py:4 [R] |
| Round constants | `ROUND="v2.3"`; calibration `ROUND_VERSION="2.3.0.dev0"` | validation/v23/q0_round.py:48; validation/qualification/release_calibration.py:86 [R] |
| CHANGELOG | newest section `2.2.0 — 2026-11-20`; no 2.3.0 | CHANGELOG.md:3 [R] |
| Tags | newest `v2.2.0` → `da3ea33f` (ancestor of HEAD; HEAD is 141 commits past it); no `v2.3.0` | `git tag`, `merge-base --is-ancestor` [M] |
| Release branch | `release/v2.3-big` | RELEASE-CHARTER.md:70-71; RELEASE-DECISIONS.json seq 13 `BRANCH` (:443) [R] |

Refs, no fetch (remote-tracking state as last fetched) [M]:
| Ref | SHA | HEAD ahead/behind | Merge base |
|---|---|---|---|
| `origin/release/v2.3-big` | 3c1eb713 (11-27) | 13 / 0 | 3c1eb713 — fast-forwardable |
| `origin/evidence/v2.3-f5-pe8-batch1` | 23bde674 (11-29) | 8 / 0 | 23bde674 |
| `origin/master` (= local `master`) | 399b775f (11-21) | 138 / 0 | 399b775f |
| local `release/v2.3-big` (main checkout) | dc0cc47d | 22 / 0; 9 behind its origin | dc0cc47d |

- `integ/pe8-batch1` has no upstream. **Local-only (on no remote ref), 8:** 0b1567b8, 6bea8071, d17a901f, c0d69d4c, 3d5f380e, 6a96b30c, a202bdc3, 04706084. On `origin/evidence` but not `origin/release`, 5: fdc0f33e, cfcf643c, 31ef9402, 2682d1ba, 23bde674.
- The 8 touch 99 files: docs/v2.3 ×95, `tests/v2/test_pe8_deadline_integrity_kills.py`, `tests/v2/test_v23_releases_closure_control.py`, `validation/v2/mutation.py`, `closure-evidence/v2/v2.3/MUTATION.json`. Shipped trees (`aisef`, `aisef2`, pyproject, README, MANIFEST.in) are identical to `origin/release/v2.3-big` (empty diff) [M].
- **30 of those files embed a local home/scratch path** (`git grep` on HEAD) [M] — sanitise before any push.
- Unmerged local lane branches, one commit each (11-27): `c2-signing-ci`, `e1-verify-oracle`, `e2e4-accounting`, `e7-run-record`, `f-d2-e3-security`, `g-c5-g6-orchestration`, `h-product-l5` [M].

## 2. The documented procedure
- **Spine** (DEPENDENCY-DAG.md:246, :252-258, :324-325): W2..W5 exits → CODE-FREEZE → VERSION-BUMP-2.3.0 (+ BUILD-REPRO-01, PUBLIC-DOCS README) → RC-FREEZE → XPLAT-QUAL → REL-GOV-OBSERVED → OWNER-PUBLISH-AUTH → PUBLISH.
- **Mandatory gates** (RELEASE-CHARTER.md:36-46): unit ubuntu 3.11–3.14 + macOS 3.12 + native Windows 3.11; sealing; lint; wheel+sdist; clean install; offline `aisef run`; `aisef demo`; signed `--verify`; historical-2.2 read; digests == frozen RC == PyPI; mutation green on changed scope with 0 false-current reuse; REL-GOV-01 closed; no P0/P1. No allowlist.
- **Final RC qualification** (W1-DESIGN.md:1432-1436, Amendment A3): one comprehensive campaign at the source-frozen RC, owner-authorised separately; F5 rc tier exits 0; sealing green. "No release, tag or publication happens on W1b engineering acceptance alone."
- **release.yml** [R]: trigger = tag `v[0-9]+.[0-9]+.[0-9]+` (:30-32); `tests` = all of tests.yml (:54-56); `staging` (:58-60); `governance` reads the `pypi` environment over the GitHub API (:67-80); `v2-gate` needs governance (:82-94); `publish` needs `[stable-tag, tests, staging, v2-gate]`, `environment: pypi`, OIDC `id-token: write`, `sha256sum -c`, `release_rc.py --verify-dist`, then `pypa/gh-action-pypi-publish` (:96-120). The `needs` list is pinned by tests/test_release_gate.py:85. No explicit attestation or signing step exists in the workflow.
- **Ledger** = closure-evidence/v2/cycle2/RELEASE-DECISIONS.json, append-only, 14 entries; **latest seq 14** (`AISEF_V2_3_PIN57_OPTION_C`, :473). Latest `PRODUCTION_PUBLISH` ruling = seq 12, VERSION 2.2.0 (:425). Owner rulings of 11-27..11-30 are recorded as amendments/packages, not ledger entries. No seq-15 draft in docs/v2.3/drafts.
- **What v2.2.0 did** [R] (V2.2.0-STATUS.json `history`; V2.2.0-RC2-FREEZE.json; BASELINE.md:50-51): RC1 2258235c frozen from staging run 44628683949 → Windows fix → RC2 ad0630c7 frozen (wheel 8c94dd6b…, sdist 102cda44…) → STATUS `FINAL_RELEASE_READY: PASS`, `OPEN_BLOCKERS: []` → ledger seq 12 with RC sha, kernel tree/digest, both digests → tag `v2.2.0` on later commit da3ea33f (shipped trees == RC2) → release run 44822406556 green incl. the tag `sealing` job. The `pypi` environment had no reviewer, so publish never paused (RELEASE-GOVERNANCE-FINDING.md:9-24).

## 3. Q0, round v2.3
- Tool: `validation/v23/q0_round.py --check | --write` (:17-21). Record path is **docs/v2.3/evidence/q0-round/Q0-CHECKER-CALIBRATION-V23.json** (:47) — deliberately not under closure-evidence (test_v23_q0_round.py:193). **It does not exist** anywhere in the tree [M].
- `--check` at HEAD [M, 902 s]: **rc 1, calibrated 55/59**. Not calibrated: `b1_bindings` (sources moved since the manifest froze; waits on OD-B1B), `currency_dag` (CONFORMANCE-RULING: process_effect.py changed and the round states no reason; P5-PROPOSAL; Q5; P5-FALSIFIABILITY and P5-REVERIFICATION upstream), `mutation` (§6), `destructive_authority` (tests/v2/test_pe8_deadline_integrity_kills.py:203 from local-only 6bea8071; tests/v23/test_v23_calibration_round_version.py:51 from pushed 1cbc96d2; no rows in validation/v2/destructive_sites.json).
- Round is open: `round_v23_missing() == []`, seq-13 problems `[]`, all 6 `V23_PINNED` hold [M].
- To produce the record: every `problems()` rule holds (59/59, v2.2 contracts, scope) → `--write` once (refused otherwise, :229-250) → commit. **Who:** seq 14 `NOT_AUTHORIZED` lists "writing or committing the round-v2.3 Q0 record" and "touching b1_bindings, currency_dag or mutation calibration states" — owner ruling required. Gate consumer: `Q0RoundV23` (sealing tier; test_v23_q0_round.py:68-74) and qualification.yml's Q0 rung.

## 4. RC freeze and `validation/v2_release_gate.py`
Checks (:46-69): frozen RC exists for the version; RC `--check` (kernel identity; HEAD shipped trees == RC's, release_rc.py:113-122); version is stable X.Y.Z; pyproject == tag; `V<ver>-STATUS.json` `FINAL_RELEASE_READY == "PASS"` and `OPEN_BLOCKERS == []`; latest `PRODUCTION_PUBLISH` ledger entry is `human:owner` / `AUTHORIZED` / this VERSION.
- `v2_release_gate.py 2.3.0` at HEAD [M]: **FAIL ×6** — frozen candidate is 2.2.0; shipped files moved (README.md, aisef2, pyproject.toml); pyproject 2.2.0; STATUS absent (×2); ledger seq 12 authorises 2.2.0.
- Prototype, clone only, reverted [M]: pyproject → 2.3.0 gives 4 FAILs (no `V2.3.0-RC1-FREEZE.json`, STATUS ×2, ledger). `release_calibration` then resolves `V2.3.0.dev0-PROBE-CALIBRATIONS.json` as VERIFIED_REUSE, `state_problems() == []` — no new calibration record needed. **4 unit tests go red on the bump**: 3 in tests/v23/test_v23_calibration_round_version.py (pin at :31) and `test_N34…` in tests/v23/test_v23_version_bump.py:145. Only those 3 modules were run; other bump fallout is UNKNOWN.
- Freeze mechanics (release_rc.py:4-17, :153-165): `--freeze RC_SHA --sums SHA256SUMS --ci-run RUN_ID`, where SHA256SUMS comes from the **staging.yml run of the pushed RC commit**; written once in a harness-only commit; a later commit may be tagged only if its shipped trees equal the RC's.

## 5. CI matrix
| Workflow | Jobs × OS × Python | Runs on | Gates the release? |
|---|---|---|---|
| tests.yml | `unit`: ubuntu 3.11/3.12/3.13/3.14, windows 3.11, macos 3.12 (:17-26), + V1 and released-evidence guards and closure-evidence clean step (:67-84); `lint` ruff 0.16.4 (:113-121); `wheel` build/install/smokes (:128-172); `sealing` ubuntu 3.12 (:95-107) | push `master`, `release/**`; PRs; `workflow_call` (:3-7). `sealing` only on master or a tag (:96) | Yes — whole workflow is release.yml `tests` |
| staging.yml | `build` (SHA256SUMS, :28-66); `install` ubuntu + windows 3.11, product smoke incl. demo, historical-2.2 read (:69-130); `repro` ubuntu 3.11–3.14 + v2.2.0 rebuild (:141-192) | push `release/**`; rc/dev tags; dispatch; `workflow_call` (:17-22) | Yes — release.yml `staging` |
| mutation-incr.yml | `gate` develop tier; `rc` tier; `plan` — ubuntu 3.12, engine only | `release/**`, tags, PRs, dispatch (:21-31, :38, :61) | **`rc` runs on the tag but is not in publish's `needs`** — it blocks by charter, not by wiring |
| qualification.yml | Q0→Q3, ubuntu 3.11–3.14 + windows 3.11 | `release/**` push whose message has `[qualify]` (:5-11) | Not wired; the charter's qualification evidence |
- `integ/**` and `evidence/**` match no push filter → the 13 commits above have had **no CI**. Last commit with a CI run: **3c1eb713** (`origin/release/v2.3-big`); run 45958343761, posix legs "Ran 8918 … OK" [N]; its Windows leg verdict is unknown to me. `gh run list` not executed (network).
- Local, not CI: `ruff check .` (0.16.4) at 04706084 → "All checks passed" [M]. Full suite rc 0 at a202bdc3 on macOS/3.14 [N].
- A stable tag's release run is the **first** CI execution of `sealing` on that commit unless master is pushed first; rc tags trigger staging only.

## 6. Sealing and provenance
- `GATED` = 18 ids (tests/v2/sealing_gate.py:101-123). 11 `V22_REPLAYED` (:34-46) + the Q0 class (:53) are skipped at HEAD while pins hold, replaced by `V23_GATED` = RoundV23, Seq13Wiring, Q0RoundV23, Q0Wiring (tests/v23/test_v23_rounds.py:81).
- The 6 non-replayed GATED tests, each module run alone with `AISEF_SEALING=1` [M]: **FAIL** `test_destructive_authority.py::Checker.test_this_tree_passes_and_every_site_is_ledgered`; **FAIL** `p5/test_invariants.py::MutationAuthority.test_INV_MUTATION_AUTHORITY_…ledgered`; OK `test_freeze_manifest.py` (V2_007), `test_cycle2_wp201.py::Baseline`, `test_c2_orchestration_conformance.py` (test_15b), `test_p9_reproduction.py` (Q5_18). `test_sealing_gate.py` OK.
- V23_GATED, not run as tests (cost); red is established by their inputs: `Q0RoundV23` (55/59 + record missing); `RoundV23.test_MUTATION_historical` (test_v23_rounds.py:330-339 requires every live legacy target MEASURED or VERIFIED_REUSE) — `ci_gate.py --tier rc` at HEAD [M, 1481 s]: **995 of 995 targets lack evidence** (671 INVALIDATED: I4 564, I1 103, record 4; 324 UNRESOLVED I6), rc 1. Other RoundV23 nodes follow the currency_dag reds in §3 [I]. `test_replay_v22` not run — UNKNOWN.
- `mutation.py --check` at HEAD [M]: rc 1, **125 FAIL** = 121 "target changed since the mutation run" (old_path_audit.py 33, run.py 25, format3.py 19, bundle_cli.py 16, story_runner.py 11, event.py 9, process_effect.py 3, terminal_state.py 2, bundle.py 2, story_state.py 1) + 4 `transitions.py` "has no mutation result". tests/v2/p2/test_mutation_targets.py:107, :139, :141, :164 pin this red in the unit tier and must change in the commit that turns it green.
- `released_evidence_guard.py --check` → PASS; `v1_evidence_guard.py --check` → PASS [M]. Protected set = closure-evidence/v2 at v2.2.0 (`RELEASED` da3ea33f, :43) and at 399b775f (:44); the ledger is checked as an append-only byte prefix (:69-97). A seq-15 entry must be a pure append.
- Digest chain: staging SHA256SUMS → freeze record `artifacts.sha256` (release_rc.py:107) → publish `sha256sum -c` + `--verify-dist` (release.yml:111-119) → PyPI. Reproducibility: frozen `SOURCE_DATE_EPOCH` (release_rc.py:125-128), `repro` job.

## 7. Requirement status
| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Scope delivered per charter §1 / MASTER-CHECKLIST | NOT_SATISFIED | 68 NEW_WORK + 9 OWNER_DECISION unticked (file last changed 99bd417a); lanes unmerged; no `--expect-pubkey` in CLI or workflows (`git grep`, [M]); C-2 FREEZE HOLD (drafts/C-2-FREEZE-PACKAGE-CANDIDATE.md:1-3) |
| 2 | CODE-FREEZE declared | OWNER_ONLY | DEPENDENCY-DAG.md:246, :252 |
| 3 | pyproject == 2.3.0; CHANGELOG entry | NOT_SATISFIED | §1, §4 |
| 4 | Branch pushed; CI green on the release head | NOT_SATISFIED / OWNER_ONLY (push, DISC-1 :460) | §1, §5 |
| 5 | Unit ×6 legs | UNKNOWN_NEEDS_CI | §5 |
| 6 | Lint | SATISFIED locally; CI leg UNKNOWN_NEEDS_CI | §5 |
| 7 | Wheel/sdist, clean install, smokes, demo, historical-2.2 read, repro | UNKNOWN_NEEDS_CI | not run here |
| 8 | Signed `--verify` gate | NOT_SATISFIED | row 1 |
| 9 | `mutation.py --check` | NOT_SATISFIED | 125 FAIL, §6 |
| 10 | F5 rc tier (every target MEASURED/VERIFIED_REUSE) | NOT_SATISFIED | 995/995, §6 |
| 11 | Currency DAG, round v2.3 | NOT_SATISFIED | 5 nodes INVALIDATED, §3 |
| 12 | Destructive-authority ledger | NOT_SATISFIED | §3, §6 |
| 13 | Q0 59/59 | NOT_SATISFIED | 55/59, §3 |
| 14 | Q0 record written and committed | NOT_SATISFIED → OWNER_ONLY | absent; seq 14 NOT_AUTHORIZED |
| 15 | Sealing job green | NOT_SATISFIED | rows 9–14; 2 GATED tests FAIL [M] |
| 16 | Round v2.3 open, wiring pinned | SATISFIED | §3 |
| 17 | Released/V1 evidence untouched; closure-evidence clean | SATISFIED | §6 |
| 18 | RC freeze record `V2.3.0-RC1-FREEZE.json` | NOT_SATISFIED | absent; needs a staging run of a pushed RC |
| 19 | `V2.3.0-STATUS.json` PASS / no blockers | NOT_SATISFIED | absent |
| 20 | Ledger `PRODUCTION_PUBLISH: AUTHORIZED`, VERSION 2.3.0 | OWNER_ONLY | latest is seq 12 / 2.2.0 |
| 21 | REL-GOV-01: `pypi` required reviewer + tag policy, `waiting` observed | OWNER_ONLY; live state UNKNOWN | last record OPEN (RISK-REGISTER.md:9); probe "prepared, not run" (drafts/relgov/RUNBOOK.md:3) |
| 22 | Trusted publishing | SATISFIED in YAML; PyPI-side publisher not verifiable here | release.yml:99-101, :120 |
| 23 | Published digests == frozen RC | NOT_SATISFIED (no RC) | §4 |
| 24 | No open P0/P1 | NOT_SATISFIED | REL-GOV-01 is P1 OPEN |
| 25 | Push hygiene | NOT_SATISFIED | 30 files with local paths, §1 |

## 8. Ordered checklist, current local state → `v2.3.0` tag
**[O]** owner-only · **[MG]** blocked by the mutation gates · **[CI]** needs GitHub CI. Only step 7's content depends on the scope answer; every other step stands under either answer, because the tag-time gates do not read scope.
1. **[O] Scope ruling.** Either the frozen spine (finish W2–W5, then CODE-FREEZE) or a dated charter amendment naming what v2.3.0 ships. Everything below assumes one exists.
2. **[O]** Accept or drop the two out-of-count commits (a202bdc3 lint, 04706084 docs) [N].
3. Ledger the 2 destructive sites in validation/v2/destructive_sites.json (tests/validation only) → destructive_authority calibrated, 2 GATED tests green. Sanitise the 30 files.
4. **[O]** Authorise the push (DISC-1); fast-forward `origin/release/v2.3-big` 3c1eb713 → head. **[CI]** first tests.yml (unit ×6, lint, wheel), staging.yml and mutation-incr `gate` on these 13 commits.
5. **[O][MG]** Mutation rulings: survivor audits; kill-test registration (deadline / WEAK_ASSERT hold); successor cut-over for the 4 `transitions.py` targets; re-measurement of stale targets; Ruling D; both `_group` L313 items. All held by the owner today (sprint ground rules). Then `mutation.py --check` PASS, with the test_mutation_targets.py pins edited in the same commit.
6. **[O]** OD-B1B (b1_bindings); round-v2.3 CONFORMANCE-RULING row for the PE8 `process_effect.py` change; P5-PROPOSAL currency decision; Q5 re-derivation → `currency_dag` `[]`.
7. Merge the remaining in-scope lanes; tick MASTER-CHECKLIST rows with SHA + test (DEPENDENCY-DAG.md:502). **[O]** declare CODE-FREEZE.
8. VERSION-BUMP-2.3.0: pyproject.toml:12, CHANGELOG, final README (README and pyproject are shipped trees — frozen from here), the 4 pin tests of §4. Full suite on the main tree + ruff (orchestrator).
9. **[O]** push the RC commit → **[CI]** staging.yml → SHA256SUMS → `release_rc.py --freeze …` → commit `V2.3.0-RC1-FREEZE.json` (harness-only). Any later shipped-tree change means RC2.
10. **[O][MG]** Final source-frozen RC qualification: the one comprehensive campaign (A3), or the engine cut-over/ruling that lets legacy targets read MEASURED → `ci_gate.py --tier rc` exit 0 (today 995/995 short).
11. `q0_round.py --check` 59/59 → **[O]** authorise `--write` → commit the Q0 record.
12. Sealing tier, full, on the main tree (`AISEF_SEALING=1`, orchestrator): 6 GATED + 4 V23_GATED classes green, `replay_v22.py` exit 0; `git status closure-evidence/` clean.
13. **[CI]** XPLAT-QUAL: unit ×6, staging install ubuntu + windows, repro ×4, `[qualify]` Q0–Q3 ×5.
14. Write `closure-evidence/v2/release/V2.3.0-STATUS.json` (`FINAL_RELEASE_READY: "PASS"`, `OPEN_BLOCKERS: []`).
15. **[O]** REL-GOV-01: configure the `pypi` environment, run the probe, observe `status: waiting`.
16. **[O]** Append ledger seq ≥ 15: `PRODUCTION_PUBLISH: AUTHORIZED`, `VERSION: 2.3.0`, RC sha, kernel tree/digest, wheel and sdist digests.
17. On the commit to tag: `release_rc.py --check` PASS, `v2_release_gate.py 2.3.0` PASS, `released_evidence_guard.py --check` PASS.
18. **[O]** Fast-forward master (public docs land there), create and push `v2.3.0` → release.yml. mutation-incr `rc` runs beside it and must also be green.
19. **[O]** Approve the `pypi` deployment → publish. Then verify PyPI digests == freeze record and a clean `pip install aisef==2.3.0`.

## 9. Not verified
- Anything on GitHub: CI runs, the `pypi` environment, the PyPI trusted publisher, whether remote refs moved since the last fetch.
- Full unit suite and full sealing suite at 04706084; `test_replay_v22`; the wheel/staging/repro jobs.
- Whether the MASTER-CHECKLIST rows are open work or only unticked — I counted row statuses, I did not audit each feature.
- Whether step 3 needs an owner word: seq 13 names site-ledgering for validation/v23 and tests/v23; the tests/v2 site falls under the pre-existing scope [I].
