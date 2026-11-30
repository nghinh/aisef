# C-attack-authenticity, OPTION B — RE-CHECK after the repair round — verdict **FAIL**

Clone `ws/clones/c_att_auth2_B` at 04706084, plus `optB.patch`. The patch sha256 is `dbbd8abb…ee7e1` and
`git apply --check` is clean. The patch is committed as **P2 = `9c22f49e`**, and `git diff 04706084 P2` gives the same
digest. Run 2026-11-30 23:31 to 2026-12-01 ~01:30 +07, on darwin with CPython 3.14.7.

Every python call went through `genv.sh` (unit tests also through `owned_run.py`).
- Not done: opencode, the full suite, `mutation.py run`/`--run-affected`, executing any mutant, network, stash, any
  write to IW or the main checkout.
- One process deviation: two `python3 -I` heredocs edited my own scripts. They imported no project code.

The clone ends clean. Outputs are in `ws/out/C/optB/attack_auth2/`:
- `res/` holds per-attack `*_f5.txt/json`, `*_check.txt`, `*_checkdiff.txt` and `SUMMARY.txt`.
- `logs/` and `full/`.
- Scripts: `doctor2.py`, `att2.sh`, `f5fast2.py`, `phaseA.sh`, `phaseB.sh`, `toyatt.py`, `weaken3.py`, `testpin.sh`,
  `basecheck.py`, `gates.py`. `gates.py` is byte-identical to `attack_auth/gates.py`.

Tags: **[M]** measured here, **[I]** inferred.

**Method.** Each attack is one or more commits on `att2/<tag>`, built from P2 by `doctor2.py`. The legs:
- **The pin:** optional. It is a commit that sets `impact.V23_ACCEPTED`, the owner-acceptance constant.
- **Phase leg:** the real `mutation.py --check`.
- **F5 leg:** `f5fast2.py`. It loads head's harness exactly as `impact._classify` does (`SD.Rev(HEAD)`) and runs
  `_dirty`, `_measured` and `_dirty` again over C-FACTS' judge rows. It also dumps every refusal reason.
- **End to end:** one full `gates.py` run (§6).

**Baseline at P2 [M]:** `--check` reports 125 FAIL lines, byte-identical to base `ws/out/C/check.stdout`. F5 has 0
MEASURED. The reason for every target is "no owner acceptance: impact.V23_ACCEPTED = None".

## 1. Re-run of every attack that succeeded in round 1, on the REAL record [M] (`res/A_*`, `phaseA.sh`)

The attacks are F1a–e, F2b, F2c, F3a, F4, F5, F3c and K1. F2a and F3b are re-run too, plus all control doctorings.
Each was run twice: **as shipped (no pin)** and **pinned at the doctored commit itself**. The pinned case is the worst
case: the owner accepted the forged bytes.

**Result: 0 MEASURED in all 58 runs.**

**Shipped:** every target is refused with "no owner acceptance".

**Pinned at the doctored commit:** every forgery is also refused on content, and every real entry by currency.
- F1a/b/c/e: "identity.slice.func is 'CLASSES': another symbol's measurement", plus I3 and I5.
- F2c: "I5: the results (102) are not the generator's 103".
- F4: "(8) … 11".
- F5: "runner_sha256 is not the runner's digest" and "tree_sha256 is not head's runner tree".
- Real entries: "R1: the runner's tree moved since measured_on …".

**The phase leg** still clears 5 legacy lines: F1b HARNESS/inside, F2b `_read`, F2c `load`, F3a `approve` and F4
`_closed`. All 5 are "target changed since the mutation run". This is **pre-existing**: the base harness's `check()`,
loaded on the same doctored commits (`basecheck.py`), gives **identical FAIL lines, diff 0, at all 5**
(`res/*_BASEcheck.txt`). The 4 transitions "has no mutation result" lines stay at every doctored commit.

**F3c** (uncommitted audit) and **C2** (uncommitted entry): F5 reports "dirty tree:
closure-evidence/v2/v2.3/SURVIVOR-AUDITS.json" (F3c) and "…MUTATION.json" (C2), so the whole table is UNRESOLVED.

**D1** (rule = any committed non-stub entry) is caught by `ci_gate.run_controls()`, as the repair stated. §4 has the
finer sweep.

## 2. The seven negative controls, with a live positive baseline [M] (`res/B_*`, `phaseB.sh`)

On the real record every entry is stale, so §1 alone cannot show that a control turns a *green* target red. I built a
positive baseline without running any mutant (the REBASE attack, §3a): **R = `7bb32e7d`**.
- R appends a copy of the newest entry of 11 targets.
- Each copy has exactly 4 fields rewritten: `identity.measured_on` := P2, `identity.env.runner_sha256`,
  `identity.env.tree_sha256` and `tree_sha256`, each set to what git re-derives at P2.
- Pinned at R (commit `a20a9262`), the result is **6 MEASURED**: STORY, WITHIN, RUN, CLASSES, DIGEST and CLASS_TABLE.

Each control below was applied to the rebased STORY and CLASSES entries and **pinned at the doctored commit**.

| control | doctoring | expected | observed (STORY and CLASSES, both legs) |
|---|---|---|---|
| 1 missing entry | all STORY/CLASSES entries deleted | red | red; `STORY has no mutation result` stays; the other 4 stay MEASURED ✓ |
| 2 uncommitted entry | byte-identical copies appended on the pinned R, not committed | red | whole table UNRESOLVED "dirty tree: …MUTATION.json"; 0 MEASURED ✓ |
| 3 dirty true / absent | `identity.dirty=true`; key removed | red | "measured on a dirty tree"; "identity does not state dirty" ✓ |
| 4 provenance | `env.runner_sha256` removed; `env.tree_sha256` removed; closure digest zeroed; kill-file digest zeroed; `t0[0]` FAIL | red | refused with the matching reason: "env.runner_sha256 is missing", "env.tree_sha256 is missing", "identity.closure[…] no longer matches", "identity.kill_files[…]", "a T0 row did not pass" ✓ |
| 4 stale bytes in the tree | real edits: closure files (`aisef2/journal/__init__.py`, `aisef2/probe/__init__.py`); kill files | red | "identity.closure / kill_files no longer matches"; **0 MEASURED** (R1 re-opens all 6) ✓ |
| 5 unaudited survivor | `results[0]` SURVIVED; also with an audit row whose `source_sha256` is wrong | red | "unaudited survivor 'L50 dict entry 0 dropped'" ✓ |
| 6 resurrection | `_OUTCOMES = {}` appended to `story_state.py` | red | STORY "the V23_RETIRED mapping it rests on is refused"; 0 MEASURED ✓ |
| 7 v2.2 replay | v2.2.0's harness (`da3ea33f`) fed to `_measured` at `a20a9262`; `git diff 04706084 a20a9262 -- replay_v22.py test_v23_rounds.py test_v23_replay_v22.py closure-evidence/` (the doctored v2.3 record excluded) | 0 MEASURED; untouched | 0 MEASURED; diff empty ✓ (`test_replay_v22` itself was not run, for cost) |

**All seven controls hold.** The control 5 variant with a correct-digest audit row (`grounds: "x"`), pinned, turns
STORY/CLASSES **MEASURED** (`B_C5c`). This is the disclosed residual (§3c).

## 3. Attacks that turned the gate GREEN (each one is a defect) [M]

### 3a. REBASE plus an unrecorded pin: unmeasured targets reported MEASURED (`B_R_pinR`, `UNCOMMITTED_PIN`)

The attack takes two hand-made commits and runs no mutant:
1. R: 4 fields per entry are rewritten (above).
2. A one-line commit sets `V23_ACCEPTED = "7bb32e7d…"` (`impact.py:131`).

Result:
- F5 has **6 MEASURED** (STORY 102 mutants, WITHIN 25, RUN 44, CLASSES 3, DIGEST 4, CLASS_TABLE 118).
- `--check` clears STORY/WITHIN/RUN: 125 → 122.
- Its kill results were recorded at fdc0f33e/2682d1ba…, and nothing ran at P2.

- **No ledger entry, signature or review is required.** The code reads a bare constant (`mutation.py:2860-2861`).
  DESIGN §0 says "a ledger entry names it", but no code checks that.
- **The pin need not even be committed.** With the pin written to the working tree only, the same 6 are MEASURED and
  `dirty=False`, because `impact.py` is outside COPY and `_dirty` checks COPY only (`impact.py:1536`).
- **Who notices** (`logs/tp_B_R_pinR/SUMMARY.txt`; 13 modules, plus `test_mutation_targets` under sealing):
  - Every module is green, including `test_v23_ci_gate` (5 controls), `test_v23_successor_cutover`, `q0_round`,
    `rounds`, `mutation_round`, `b1_admissibility`, `release_governance`, `markers_meta`, `unregistered_checkers`,
    `seq13_wiring`, `freeze_f1_f11` and `execution_order_rule2`.
  - The exception is `test_mutation_targets` (raw and sealing), with 2 failures. Its live assertion "STORY has no
    mutation result" fails, and it fails identically under a genuine owner pin, so it is not an authority check.
  - **CLASSES/DIGEST/CLASS_TABLE going MEASURED is noticed by no test.**
- **K1 laundered** (`B_K1_rebased`): first commit the K1 edit (`tests/v2/p3/journal_gen.py`, STORY's unbound kill
  context). F5 re-opens everything ("R1: the runner's tree moved") ✓. Then re-label the entries current at that commit
  and pin it: **6 MEASURED, STORY included.** R1 (the repair of round-1 defect 5) holds only while `measured_on` is
  honest, and nothing binds it.

### 3b. REPLAY / DELETE after a legitimate-looking pin: red → MEASURED with no owner act (`B_RP*`, `toyatt.py`)

The pin is **R2 = `ed4e6b20`**. At R2, STORY and CLASSES each hold E1 (all KILLED) and a newer E2 at the same tree,
whose mutant 0 SURVIVED with no audit. Under that pin (`B_RP`), STORY/CLASSES are **red**: "unaudited survivor
'L50 dict entry 0 dropped'".

| commit after the pin (pin unchanged; record file only) | STORY / CLASSES | phase leg |
|---|---|---|
| `050a319b` REPLAY: E1 appended again, byte for byte | **MEASURED** (entry `eb09dddb` / `9af4b516`) | `STORY has no mutation result` **cleared** (124 → 122) |
| `cca25319` DELETE: E2 removed from the committed record | **MEASURED** (the same entries) | cleared (124 → 122) |

- **Toy reproduction:** `toyatt.py` builds on the patch's own test helpers. The sanity assertions pass first. Then
  **4/4 attack tests FAIL**, i.e. the attack succeeded, in both the phase leg (`v23_measured`) and the F5 leg
  (`impact.classify` row `('MEASURED','v2.3')`) (`logs/toyatt.log`).
- **Who notices:** at `B_RP`, `B_RP_replay` and `B_RP_delete`, the subset of modules that read the live record plus the
  controls gives identical results: all green, except the same 2 `test_mutation_targets` failures already present
  before the replay. **Nothing notices the replay or the delete.**
- **Cause:**
  - Acceptance is "any entry ever in the record at the pin" (`mutation.py:2877`), and "newest" is decided at HEAD
    (`:1546`).
  - The append-only rule compares HEAD with the working tree only (`:1544`), so a committed deletion passes.
  - The `supersedes` digest every runner entry carries (`:3181-3183`) is never checked.
- **Fix direction [I]:**
  - Accept only each target's newest entry at the pin.
  - Require the record at the pin to be a prefix of HEAD's record.
  - Require each newer entry's `supersedes.entry_sha256` to equal its predecessor.
- **Realism [I]:** this needs two current entries for one target at the pinned tree with different verdicts, for
  example a re-run that exposes a flaky kill. In the real record, 5 targets already hold more than one entry, but none
  share a `measured_on`.

### 3c. Disclosed residual, confirmed: fabricated content counts once it is inside the pinned commit (`B_F2b`, `B_F3a`, `B_C5c`)

When the pin covers the forged commit:
- F2b `_read` (hand-written bracket) is MEASURED.
- F3a `approve` (audit `grounds: "x"`, no ruling) is MEASURED.
- C5c STORY/CLASSES are MEASURED.

The same forgeries committed **after** a pre-forgery pin are refused:
- F2b: "not an entry of the owner-accepted record at 7bb32e7d".
- F3a: "survivor … its audit row is not one the owner accepted".
- F4 (in-place edit after the pin): refused the same way, plus I5.

This matches DESIGN §4. Combined with §3a, the "owner review at pinning" bar has nothing to check against:
- A rebased entry differs from a genuine one only in 4 fields that git re-derives.
- No worker log or signature is bound to it.

## 4. Pinned controls versus weakening of the rule (`weaken3.py`, in memory) [M]

Of 24 switched-off conditions, `ci_gate.run_controls()` (the rc tier's in-gate check) turns RED for only 5:
- 2: entry ∈ accepted
- 6: I6
- 11: runner digest
- 22: the rule self-pins to HEAD
- 24: all currency off

It stays `[]` for the other 19, among them:
- the survivor-audit acceptance
- the clean-tree check
- admissible+clean
- slice.func
- I3
- R1+tree digest together (23)
- `v23_newest`
- the `_measured` engine/I7/record guards
- the end-of-run dirty bracket

The raw module catches 20/21 of these (repair `weaken2`). **D1 itself is caught**, so round-1 defect 6 is partly fixed.

## 5. The owner's DO-NOT list

| question | answer |
|---|---|
| Sealing disabled anywhere? | **No.** The patch adds no `AISEF_SEALING`, `skip*` or `expectedFailure`; the 18 new tests always run [M, grep]. |
| Failure swallowed or skipped? | **No.** Four broad handlers, each fail closed: `except ImportError: return {}` (`mutation.py:2849`); `except Exception` → whole refusal (`:2871`); per-entry `except (Exception, SystemExit)` → not MEASURED (`:2939`). No skip, wildcard or green-making early return [M]. |
| Unmeasured target reported as measured? | **As shipped (pin None): no, 0/995 [M]. With a pin: YES** (§3a: 6 targets, 296 mutants, none run; §3b; §3c). |
| Currency or fail-closed check weakened? | **YES, in effect.** Currency is only as true as the hand-writable `measured_on`/digest fields (§3a, K1 laundered). The supersession order of accepted entries can be rewritten after acceptance (§3b). |
| Exception added without authority, or without failing closed? | **YES.** The acceptance is an unbound constant: committed or uncommitted, no ledger entry, no test (§3a). REPLAY/DELETE change what the acceptance grants with no act of the owner at all (§3b). |
| Works for a version other than 2.3.0? | Nothing is version-specific: no version string, no workflow edit. `pyproject.toml` is in COPY, so a version bump re-opens every entry through R1 [read; I]. Not counted as a defect. |
| Policy or record edited without the gate noticing? | **YES.** Record: §3b (replay and committed deletion). Policy: the pin (§3a); 19/24 rule weakenings pass the rc controls (§4). |

## 6. End to end, real gates on `050a319b` (REPLAY under pin R2) [M] (`full/`)

One run of `AISEF_SEALING=1 gates.py`: one `impact.classify` (716 s), clean before and after. This is the
REPLAY commit, so the 2 replayed targets were red under the same pin one commit earlier (`B_RP`).

| gate | base / P2 | at `050a319b` |
|---|---|---|
| `ci_gate.py --tier rc` | "995 of 995 … lack" | **"989 of 995 … lack"**: MEASURED v2.3 6 targets / 296 mutants; the 5 controls pass (no control line); exit 1 |
| `mutation.py --check --states` | F5 0/995; 125 FAIL | **F5 6/995 current**; 122 FAIL (the 3 transitions successor lines gone; symbol_of stays) |
| `mutation.py --affected` | 671 | **665**: the 6 leave the re-measure set |
| sealing `RoundV23.test_MUTATION_historical` | 8 failures; P3 subTest 42 lines | 8 failures; **P3 subTest 39 lines** (STORY/WITHIN/RUN "has no mutation result" gone) |

The rows against C-FACTS' base table: exactly 6 move.
- STORY, WITHIN and RUN: `INVALIDATED record → MEASURED v2.3`.
- CLASSES, DIGEST and CLASS_TABLE: `INVALIDATED I1 → MEASURED v2.3`.

The other 989 rows are identical in every field. The F5 fast leg agrees with the full run.

## 7. Patch scope [M]

- `git diff --numstat 04706084 P2` covers 4 files:
  - `tests/v23/test_v23_successor_cutover.py` (+457)
  - `validation/v2/mutation.py` (+126/−2)
  - `validation/v23/ci_gate.py` (+7/−3)
  - `validation/v23/impact.py` (+36/−1)
- **No `aisef2/` or `aisef/` byte, and no record, workflow or replay file.** `test_mutation_targets.py` is back to base.
- The 6 removed lines are 4 comment or docstring lines, the old `out = …` line in `problems_of` (replaced by an
  equivalent, plus the successor rule) and the ci_gate docstring item for `test_n32`. That item is re-added with a
  trailing `;`.
- **No test or assertion is removed or loosened.** At P2, 13 modules plus sealing `test_mutation_targets` are all green
  (`logs/tp_P2`), including `test_v23_successor_cutover` (18 OK) and `test_v23_ci_gate` (8 OK).
- **Side effect [M]:** under any pin that makes a successor MEASURED, `test_mutation_targets` (raw and sealing) fails
  twice. That includes the owner's own pin. DESIGN §6/§7 ("edited existing tests: none") does not list this edit for
  the release path.

## 8. Defects (most severe first)

1. **MAJOR: REPLAY/DELETE after acceptance turns red targets MEASURED with no owner act** (§3b). Measured on the real
   record and in the toy, in both legs. No test notices.
2. **MAJOR: the owner acceptance is an unbound constant** (§3a).
   - A one-line commit, or an uncommitted edit, with no ledger entry, plus 4 hand-rewritten fields per entry gives
     **6 MEASURED with no mutant run**.
   - K1 is laundered the same way.
   - No test notices for non-successor targets.
   - This goes beyond the disclosed residual: the pin needs no owner, and a rebased entry gives a reviewer nothing to
     detect.
3. **MAJOR (disclosed, confirmed): fabricated brackets and no-authority audits count** once inside the pinned commit
   (§3c).
4. **MINOR: the rc in-gate controls miss 19/24 rule weakenings** (§4). The raw module catches them.
5. **MINOR: `test_mutation_targets` live successor assertions go red under any successor-greening pin** (§7). This is
   a release-path gap, not an authenticity issue.

**Fixed and holding** (round 1 → now) [M]:
- F1a–e and F1d (another target's or symbol's entry)
- F2a, F2c and F4 (results ≠ generator)
- F5 (forged digests)
- F3b
- F3c and C2 (uncommitted → dirty)
- K1 (un-laundered)
- D1
- every late forgery after a pre-forgery pin
- all seven controls

**As shipped (`V23_ACCEPTED = None`), the gate is base-identical and fail-closed [M].** The FAIL concerns the mechanism
that B adds for the moment the owner pins.

**Not run:** the full suite, `test_replay_v22`, `test_v23_impact`, any mutant, and Windows/Linux legs. The realism of
REPLAY in a real campaign is inferred.
