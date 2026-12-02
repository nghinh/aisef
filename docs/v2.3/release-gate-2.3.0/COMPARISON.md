# C-judge — Option A vs Option B for the v2.3.0 mutation leg

Read-only judgement, 2026-12-01 01:57 +07. I ran nothing against any tree. Every number below is quoted from the sources.
- Option A: `FACTS.md`, `crosstab.json`, `optA/` (DESIGN v5 = `d0768dfe`, `optA.patch` sha256 `20a02991…`, validation.txt §9, attack_reg, attack_auth, attack_auth_recheck).
- Option B: `optB/` (DESIGN = repaired `80d67503`, `optB.patch` `dbbd8abb…`, validation.txt §R, attack_reg on the *first* prototype, attack_auth, attack_auth_recheck).

Tags: **[M]** measured by the author or attacker named in the source · **[I]** inferred · wh = worker-hours.
The "structured results so far" in the task describe A **v4** (119/756/121, 22 tests). v5 supersedes v4: 118/756/122, 31 tests.

**Verdict: neither patch can be adopted as delivered.**
- Both FAIL their latest independent authenticity re-check.
  - A: `optA/attack_auth_recheck.md` §Verdict (L2m).
  - B: `optB/attack_auth_recheck.md` §8, defects 1–2.
- No repair followed either re-check:
  - A: last repair 00:36, re-check 01:52.
  - B: last repair 23:29, re-check 01:17.
- Each option FAILed its regression attack only on understated docs. Neither showed a pass→fail regression [M].

## 1. The owner's eight fields

| field | Option A — target-level qualification policy (v5) | Option B — engine reads round-v2.3 entries (repaired) |
|---|---|---|
| Gate behaviour before → after | **As delivered, byte-identical to base [M]:** `--check` 125 FAIL; `--check --states` 0/995; `ci_gate --tier rc` "995 of 995"; sealing `test_v23_rounds` 20 run / 16 fail.<br>New: `MP --check` exits 1, "policy missing". The exact tag `v2.3.0` routes sealing through `RQ --version 2.3.0` and FAILs. Every other ref runs the raw discover unchanged.<br>**With the owner entry and the seq-14 pin [M, simulated]:** `test_MUTATION_historical` stays RED in the raw output, which is printed. On that tag only, it is counted as EXCEPTED. The job still FAILs on 8 RoundV23 DAG methods, 2 DA tests, `test_v23_sign` and Q0RoundV23. | **As shipped (`V23_ACCEPTED=None`), base-identical [M]:** 125 FAIL; 0/995; "995 of 995"; sealing F5 leg 328 lines; `--affected` 671; DAG 2/10. rc controls go 4→5 and all pass.<br>**With a pin:** a target is MEASURED only if it was measured at the pinned tree and that tree has not moved. Even pinned at HEAD, 0/181 entries qualify today: 119 fail on currency alone [M]. No workflow edit. |
| Targets covered / excluded | All 996 are classified [M; recomputed independently, 0 disagreements]:<br>• MEASURED_V23 118 (2,293 round mutants)<br>• **CURRENT_V22_RULE 756** (19,753 legacy mutants; NOT measured in v2.3)<br>• EXCEPTION 122 (5,461 legacy / 3,582 round mutants; includes `symbol_of`)<br>After the sprint: 130/756/110 [I]. The bound sealing leg = 260 CURRENT + 65 EXCEPTION + 3 successors. | MEASURED = 0 today and after the sprint [M/I]. A target is covered only after a new measurement at one frozen tree. A green rc tier needs all 995 (27,958 mutants), plus `_Stages.advance`, which is outside the F5 table. `symbol_of` stays red in both legs. |
| Existing evidence | No byte edited.<br>A round entry counts only if it is the newest committed entry, has `v23_admissible==[]` and passes its own provenance checks: generator list, `slice.func`, and `runner_sha256` = `mutation.py` at `measured_on`. An inadmissible newest entry never falls back to the historical one.<br>Legacy entries pass on the v2.2 whole-file rule. That rule does NOT bind kill-test bytes (13 `tests/v2` files moved → 496 targets), platform (260), or I2/I5/I9. | No byte edited; 181/181 admissibility lists are identical [M].<br>The 119 admissible+clean entries are treated as history: since every `measured_on`, 1–47 COPY files have moved.<br>**0 reuse:** everything is re-measured. An audit carries over only when source digest, index and description are identical. |
| Authenticity / currency | Recomputed on every run (70–90 s): owner ruling entry (`human:owner`, quotes its own digest, binds VERSION/POLICY_SHA256/CLASS_COUNTS); policy digest pin; history prefix of record and audits; git-object pins of the COPY parts and evidence; released-evidence guard; uncommitted bytes; replace / shallow / grafts.<br>**Open blocker L2m [M]:** `MP:211-220` takes the first holder in `git log --reverse` (date order). A backdated side-branch entry merged with `--no-ff` gives `problems()==[]`, with a forged `_read` = MEASURED_V23 and a gutted kill test for 46 targets.<br>**Declared residuals [M]:** L0 (commit rights = authority); F4fs (a forged bracket appended before signing); F5b (an unreviewed audit row moves a target EXCEPTION→MEASURED_V23). | Owner pin; own-measurement content checks; rule 5 with no observation (runner tree unmoved, records excluded); re-derived runner/tree digests.<br>**Open MAJOR (1) [M]:** a REPLAY or DELETE after the pin turns red targets MEASURED, with no owner act and no test noticing. Causes: `mutation.py:2877` accepts any entry ever in the record at the pin; newest is decided at HEAD (`:1546`); append-only compares HEAD with the worktree (`:1544`); `supersedes` is never checked.<br>**Open MAJOR (2) [M]:** the pin is a bare constant (`impact.py:131`) with no ledger entry, and it works uncommitted (`_dirty` is COPY-only, `impact.py:1536`). A REBASE of 4 fields gives 6 MEASURED / 296 mutants with 0 mutants run. K1 is laundered.<br>Also: fabricated content inside the pinned commit counts; the rc in-gate controls miss 19 of 24 weakenings. |
| Seven negative controls | **7/7 held [M].** T: 31 OK, raw and sealing. Re-run independently on the real tree from a simulated GREEN state: all RED. #7: the patch touches no `V23_PINNED` file and `V23_PINS_HOLD` holds. `test_replay_v22` not run. | **7/7 held [M].** 18 toy-repo tests. Re-run independently on the real record against a live, pinned positive baseline: all RED. #7: the v2.2.0 harness gives 0 MEASURED. A control-5 variant (correct-digest audit row with no authority), pinned, becomes MEASURED. `test_replay_v22` not run. |
| Effort | Patch: +854/−12 in 4 files: `tests.yml`, new `MP` (293), `RQ` (+63/−11), new T (486).<br>Left to do: the L2m fix, its test and a re-attack; owner entry plus the `test_v23_seq14_ledger.py:46` amendment. ≈1–1.5 eng-days. **0 wh.** +70–90 s per sealing run on the tag. | Patch: +626/−6 in 4 files: `mutation.py` (+126/−2, COPY), `impact.py` (+36/−1), `ci_gate.py` (+7/−3), new T (457).<br>Left to do: redesign the pin binding, the record prefix at the pin and the supersedes chain; fix the `mutation.py:3018` I6 selection; 3 owner amendments; then a campaign of 10,007 to 27,958 mutants at one frozen tree. |
| Regression tests | 31 new; 48/48 weakenings turn them RED [M].<br>To add: a merge/backdate case for L2m; the owner's seq-15 pin; a Q0 known-bad fixture for `MP`; one real sealing `RQ --version 2.3.0` run on CI.<br>The 23 modules in DESIGN §7 must stay green (0 regressions measured). | 18 new; 20 of 21 weakenings turn them RED [M].<br>To add: replay, delete, uncommitted-pin and rebase cases; rc controls for audit acceptance and the clean tree; a re-pin of `test_mutation_targets.py:136-139` once the successors are MEASURED.<br>62 raw + 19 sealing modules: 0 regressions [M]. |
| Remaining release risk | Ships 756 targets / 19,753 mutants unmeasured in v2.3, and 122 targets (110 after the sprint) on owner authority. One sealing failure is masked, which needs a charter amendment. F5 0/995 and rc RED remain. Authority = commit rights. Valid for one version only. | Unpinned: no risk, but no release either. Pinned today: MEASURED can be forged, which is worse than having no gate. After repair:<br>• ordering trap: any COPY commit after the campaign re-opens every row, including pyproject, STATUS and the release ledger entry;<br>• one platform: every entry is darwin / 3.14.7;<br>• the campaign size;<br>• an unknown number of new survivors. |

## 2. What stays RED on a `v2.3.0` tag, and what clears it

Neither option touches these:

| red [M unless tagged] | what clears it | owner input |
|---|---|---|
| Sealing: 8 RoundV23 DAG methods (DAG 2/10 current). Root causes: CONFORMANCE-RULING (`process_effect.py` changed with no reason given), P5-PROPOSAL (does not re-derive), Q5 (`kernel_2_1` stale) | fix the 3 root records; the 5 downstream nodes follow | reason for the `process_effect.py` change |
| Sealing: 2 GATED destructive-authority tests. Unledgered sites: `test_pe8_deadline_integrity_kills.py:203`, `test_v23_calibration_round_version.py:51` | ledger or remove both sites | yes (destructive authority) |
| Sealing: `test_v23_sign.BackendPolicy`. The sealing job installs no `cryptography`, and `CI=true` turns the skip into a FAIL | add a one-line `pip install` to the `tests.yml` sealing job | – |
| Sealing: Q0RoundV23. `Q0-CHECKER-CALIBRATION-V23.json` is absent. Non-empty clean sets: `mutation` 125, `currency_dag` 8, `destructive_authority` 2, `b1_bindings` | create and calibrate the round Q0 record. `mutation` needs `check()==[]` (below) | yes |
| Unit (×6) and sealing: `test_v23_seq14_ledger.py:46` ("strictly 1..14") fails on **any** 2.3.0 ledger entry: A's seq 15, or the PRODUCTION_PUBLISH entry that v2-gate needs | in the same commit, amend the pin to accept the new entry by digest | yes |
| v2-gate, 6 lines | frozen 2.3.0 RC; pyproject 2.3.0; `V2.3.0-STATUS.json`; 2.3.0 PRODUCTION_PUBLISH entry | yes |
| governance | a required reviewer on the `pypi` environment (GitHub setting) | yes |
| unit ×6, wheel, staging | unknown: never run at `04706084` | – |

The mutation leg:

| red | Option A | Option B |
|---|---|---|
| `check()` 125 lines. They feed Q0's `mutation` checker and the guard sets. | Not cleared: owned as EXCEPTION or successor rows. | Not cleared: only the 3 successor lines clear, and only under a pin. |
| sealing `test_MUTATION_historical`: 324 I6 rows + 4 "no result" rows | Explained by the owner policy on the exact tag. 0 compute. The raw verdict stays RED. | 324 targets / 10,007 mutants plus the successors (171), all measured at the frozen tree. Also needs the `:3018` fix and the `symbol_of` ruling. No seconds recorded; ≈148–304 wh [I]. |
| mutation-incr rc, 995/995. Not in `publish.needs`, but A3 requires exit 0. | Stays RED; needs an A3 amendment. | 27,958 mutants at one tree: ≥357.6 wh recorded for 670 targets, plus ≈148–304 wh [I] for 324, ≈506–662 wh in total [I]. Then audits: the 38 remaining survivors, the 40 that come back, and any new ones. |

To clear `check()` under either option:
- (a) 21 targets: 110 unaudited survivors. After the sprint, 38 remain: 36 WEAK_ASSERT, plus 2 on `bundle_cli.py::_group` L313, which is on HOLD.
- (b) 36 targets: re-measure 1,873 mutants. Last recorded cost 103.4 wh.
- (c) 64 targets: first round measurement of 2,337 mutants. No seconds were recorded; ≈35–71 wh [I].
- (d) 4 `transitions.py` targets: the cut-over ruling, a `symbol_of` ruling and an edit of `test_mutation_targets.py:136-139`. 0 compute: their 194 mutants are already measured.

**While the `_group` HOLD stands, `check()` cannot reach `[]`. Q0RoundV23 then stays RED under A and B alike, unless the owner rules.**

[I] rates: 53.3 s/mutant (legacy I4: 644,067 s / 12,083) to 109.5 s/mutant (round: 643,275 s / 5,875).

## 3. Recommended architecture: an ordered combination, with A repaired first and B deferred

The order:
1. The non-mutation fixes.
2. Real measurement of the `check()` leg: (b) + (c), and the audits.
3. A, with **L2m repaired and re-attacked**, signed last at the frozen RC.
4. B stays off the 2.3.0 path. `optB.patch` is not applied.

Why:
- **Correctness.** No measurement can clear the F5 leg at any HEAD without an engine change: `impact.py` emits no MEASURED and never reads the round record (FACTS Q1). B is that change, but today its MEASURED can be forged with 0 mutants run (REBASE, REPLAY). A false "measured" is the one failure a mutation gate must not have.
  - A labels the 756 targets "NOT measured in v2.3" and claims nothing more.
  - After the L2m repair, A's remaining false-MEASURED paths (F4fs, F5b) need a forgery committed *before* signing. The owner's review of the record diff closes them, and so does re-measuring the 118 (2,293 mutants, 17.0 wh recorded).
  - Measuring (b) + (c) first spends compute where the risk is. Those 100 targets' **code** changed since they were last measured. For the 756, only the kill tests or the platform evidence moved.
- **Authenticity.** A's ruling entry, history prefix and git-object pins already turn B's REPLAY/DELETE class RED after signing: F7, F7b, F8 and F11 are RED [M]. A's one open blocker is local to `MP:211-220` and has a stated fix. B's two MAJORs need new design, and that design would re-implement A's ledger and history machinery.
- **Time to a defensible release.**
  - A: engineering days, plus ≈138–175 wh for (b) + (c) (103.4 recorded + 35–71 inferred), plus an optional 17.0 wh.
  - B: ≥506 wh [I], all at one frozen tree. That campaign must come after every other COPY commit, including the release ledger entry, which B's own currency rule re-opens. The owner must rule on that ordering before B can be green at all.
- **Blunt cost.** This path releases 2.3.0 with 756 targets / 19,753 mutants unmeasured in v2.3, on the owner's written authority. If the owner will not sign that, the only defensible path is B, repaired, plus the full campaign, and 2.3.0 waits for it. No third path is both fast and fully measured.

## 4. Minimum diff and validation plan

Order of changes (each a separate commit; no product code under `aisef/` or `aisef2/`):
0. **First**, because each moves COPY or bound bytes (entries bind 180 paths, including `validation/v2/destructive_authority.py`):
   - add `cryptography` to the sealing job;
   - the 2 DA sites;
   - the 3 DAG root records;
   - the version bump, STATUS and the frozen RC.
1. **Open defect to fix before anything else lands: L2m.** This is a new delta on top of `optA.patch` v5; it does not exist yet.
   - Check `REG.ledger_problems(R, HEAD)` for **every** revision R that holds `LEDGER_ID`, independent of order.
   - Fix the re-sign rule as "sign once at the frozen RC, no re-sign", or define a superseding entry.
   - Add a merge/backdated-commit case to T.
   - An independent re-attack must then PASS: L2m, L2, F7, F7b, F8, F11, L0–L5 and controls 1–7.
   - Only then apply `optA/optA.patch` (v5) + the delta.
2. **Measurement**, by the orchestrator alone, at the frozen tree:
   - (b) 36 targets and (c) 64 targets. Name the targets explicitly, because `--run-affected` drops I6 at `mutation.py:3018`.
   - Optionally the 118 MEASURED_V23 targets, to retire F4fs.
   - Audits for every survivor that comes back or is new.
3. **Signing.** Run `MP --derive`. The owner reviews every EXCEPTION row **and** every round-record and audit row added since `04706084` (this closes F5b). The owner's commit holds the seq-15 ruling entry and the `test_v23_seq14_ledger.py:46` amendment.

Validation:
- **Targeted, one module per run, raw and `AISEF_SEALING=1`:**
  - T: 31 tests + the L2m case;
  - seq14;
  - `test_v23_rounds`, all but the replay;
  - `test_sealing_gate`, `p2/test_mutation_targets`, `markers_meta`, `testenv`;
  - `test_v23_sign`, with `CI=true`, with and without `cryptography`;
  - `q0_round`;
  - the DA Checker and MutationAuthority tests;
  - `released_evidence_guard`, `release_governance`, `release_gate`, `meta`, `closure`, `ci_gate`, `mutation_round`, `version_bump`, `no_dual_authority`, `freeze_manifest`, `v21_candidate_evidence`;
  - `ruff check .`.
- **After step 2:** `mutation.py --check` should show only the lines owned by `_group`, `symbol_of` and the 3 successors (unless those are ruled). `MP --check` exits 0 only after the owner's commit.
- **One final full suite** on the main tree, after the last commit: raw, then sealing, run with nohup. Afterwards, check `git status closure-evidence/` and restore it.
- **CI:**
  - On master, `tests.yml`: unit ×6 (Linux 3.11–3.14, Windows 3.11, macOS 3.12), sealing, lint, wheel.
  - One real sealing run of `RQ --version 2.3.0` before the tag. It needs a trigger that does not publish; the patch has none.
  - Then the tag. Expected even then: raw `test_MUTATION_historical` RED (printed), and mutation-incr rc RED.

## 5. Owner approvals needed

1. **The choice of path, in writing.** Either accept that 2.3.0 ships 756 targets / 19,753 mutants on the v2.2 rule, not measured in v2.3 (496 with moved kill tests, 260 with unproven platform), together with every EXCEPTION row; or reject that, which selects B and the full campaign.
2. **Amendments for 2.3.0 only:** RELEASE-CHARTER §2/F2 ("a sealing verdict is never masked") and W1-DESIGN A3 (rc tier exits 0).
3. **The seq-15 ruling entry** `AISEF_V2_3_0_MUTATION_QUALIFICATION_POLICY`: `human:owner`; VERSION, POLICY_SHA256 and CLASS_COUNTS; an authority that quotes its digest. In the same commit, the `test_v23_seq14_ledger.py:46` amendment. The same again for the 2.3.0 PRODUCTION_PUBLISH entry.
4. **The successors:** PROPOSAL-V23-SUCCESSOR-CUTOVER-001 (STORY, WITHIN, RUN), and a separate ruling on `transitions.py::symbol_of`, which is not in `V23_RETIRED`.
5. **Q0RoundV23:** a decision on the `_group` L313 HOLD, or a 2.3.0 ruling on Q0's `mutation` checker. Also the round Q0 record. The HOLD stays until the owner speaks; this judgement does not lift it.
6. **Compute:** the (b) + (c) campaign, ≈138–175 wh, optionally plus 17.0 wh.
7. **Residuals accepted in writing:** L0 (no owner key; authority = commit rights), and F4fs if the 118 are not re-measured.
8. **Non-mutation items:**
   - the 2 DA ledger entries;
   - a reason for the `process_effect.py` change;
   - a reviewer on the `pypi` environment;
   - the frozen 2.3.0 RC and the PRODUCTION_PUBLISH entry.
9. **Deferring B.** If B is adopted later, it needs: a W1-DESIGN §2.3 rule 5 amendment; a CI-TWO-TIER.md:18-19 amendment; and a ruling on the order of the final campaign relative to the release ledger, pyproject and STATUS commits.
