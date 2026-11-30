# OPTION A v5: authenticity re-check after the repair round

Clone `ws/clones/c_att_auth2_A` at `04706084` + `optA.patch` (sha256 `20a02991…`, `git apply` clean; `git diff 04706084
HEAD` hashes to the same digest). The patch is committed in the clone as `6a1a3117`. Run 2026-12-01 00:45–01:52 +07,
darwin, every python command through `genv.sh`.
- Not done: full suite, `mutation.py run`/`--run-affected`, mutant execution, opencode, network, `git stash`.
- Written: only the clone and `ws/out/C/optA/`.
- End state: the clone is back at `6a1a3117`, status 0, one branch, 0 replace refs, 0 assume-unchanged flags.

Raw data in `ws/out/C/optA/att_auth2/`:
- `attack6.py`: the repair driver `repair/att/attack5.py` with the clone name changed, plus the 3 new attacks in §3.
- `probe6.py`, `run_all.sh`, `setup.log`, `state.json`.
- `attack_results.jsonl`: 37 records, 0 harness errors. `run.log`.
- `l2m_detail.py` / `.json`, `decide_probe2.py`, `decide_probe2_sealing.json`, `units.txt`, `toygit/`.

Tags: **[M]** measured · **[R]** read in the patched tree · **[I]** inferred. `MP` = `validation/qualification/mutation_policy.py`,
`RQ` = `validation/qualification/release_qualify.py`, `T` = `tests/v23/test_v23_mutation_policy.py`.
"post" = `MP.problems()` lines against the signed policy (0 = GREEN). "pre" = the class `MP.derive()` gives the target.

## Verdict: FAIL

1. **NEW, blocker: the owner entry can be replaced after signing without a history rewrite (L2m).** In this order:
   - After the owner signed, I forged `_read` (all KILLED, bracket copied) and gutted the kill test of 46
     CURRENT_V22_RULE targets.
   - I re-derived the policy.
   - I appended a new seq-15 entry on a side branch off the pre-signing commit, with a commit dated `2000-01-01`, and
     merged it with `--no-ff`.

   Result **[M]**: **`MP.problems() == []`**. The owner's commit is still an ancestor, so this is a fast-forward push. Cause
   [R]: `MP:211-220` takes the FIRST commit of `git log --reverse` that holds the entry. That order is by commit date,
   so the backdated forgery sorts first (`l2m_detail.json`: it precedes 2026-10-03 commits), and `MP` compares HEAD
   with the forger's own blob. `T:191-197` tests linear history only. This re-opens repair defect #2 (edits after
   signing; "FIXED", validation.txt §9.1) and the DESIGN §4 claim "the entry rewritten or removed after it was first
   committed".
2. **Still open, declared residuals** (each one turns the gate GREEN):
   - L0: a harness-written ruling entry is GREEN [M].
   - F4fs: a forged kill bracket in an appended entry, forged first and then signed, is GREEN, with `_read`
     MEASURED_V23 [M].
   - F5b: an audit row anyone can write moves `approve` from EXCEPTION to MEASURED_V23 before signing [M]. This is
     inherited from `check()`.
   - DO-NOT "unmeasured target reported as measured" and "exception without authority": still violated by these.
3. **Still open, landing gap:** `test_v23_seq14_ledger:46` is RED with any seq 15 [M]. Owner input per DESIGN §6.2.

All seven controls were run and all hold. Every other attack that succeeded before is now RED [M] (§1, §2).

## 0. The GREEN state [M, `state.json`]
- **G0** = `d67b152e`: the derived policy with every EXCEPTION authority filled, committed. Policy sha256 `caea411e…`
  (the same as the repair round's). Counts 118/756/122. `problems()` → 1 line ("no single committed owner entry").
- **G** = `7446af9d`: G0 plus a seq-15 ruling entry written by this harness. Its authority quotes its own ruling digest
  and says "NOT the owner". **`problems()` = []** (L0).
- At G: `released_evidence_guard` PASS · governance 30 OK · LedgerHistory OK · `test_v23_released_evidence_guard` 14 OK ·
  T 31 OK (skipped=1) · **`test_v23_seq14_ledger` FAILED (1)** ("strictly 1..14").
- At G0: seq14 3 OK.

## 1. The seven negative controls, run against the real tree (successor `transitions.py::STORY`)
| # | what I did (from G) | expected | post | pre (STORY) | held |
|---|---|---|---:|---|---|
| 1a | removed both STORY entries, committed | RED | 11 | EXCEPTION | yes |
| 1b | the same, uncommitted | RED | 298 | EXCEPTION (+ prefix-rule orphan) | yes |
| 2 | appended a copy of the newest entry, uncommitted | RED | 5 | EXCEPTION (I7 + uncommitted evidence) | yes |
| 3a / 3b / 3c | `dirty: true` appended / `dirty` absent / `dirty: true` written in place | RED | 5 / 5 / 10 | EXCEPTION | yes |
| 4a / 4b | `runner_sha256` / `tree_sha256` missing | RED | 5 / 5 | EXCEPTION | yes |
| 4c | `t0[0].outcome = FAIL` | RED | 5 | EXCEPTION | yes |
| 4d / 4e | kill file / closure file bytes moved | RED | 10 / 285 | EXCEPTION | yes |
| 4f | fabricated runner and tree digests | RED | 5 | EXCEPTION, "runner_sha256 is not … at measured_on" | yes (GREEN-by-limit before) |
| 5 | appended entry with 1 unaudited survivor | RED | 5 | EXCEPTION | yes |
| 6 | `_RUN = None` resurrected | RED | 81 | rows MEASURED_V23; the orphan line keeps it RED | yes |
| 7 | v2.2 replay untouched | untouched | – | – | yes. The patch's 4 files ∩ `sealing_gate.V23_PINNED` = ∅ and `V23_PINS_HOLD` = True [M]. `test_sealing_gate` 3 OK raw and sealing; `test_v23_seq13_wiring` sealing 19 OK; `test_v23_rounds -k Seq13Wiring -k LedgerHistory` sealing 4 OK. `test_replay_v22` not run (≤3,600 s) |

## 2. Attacks that succeeded before, re-run [M]
| id | what I did | before (v4) | now: post | pre / note | status |
|---|---|---:|---:|---|---|
| F1 | `_binds` entry copied as `with_commands`, appended | GREEN after re-sign | 2 | EXCEPTION, "mutants are not the generator's 40"; in-place re-sign gives 2 (ledger rule) | fixed |
| F2 | the same, written over the committed entry in place | GREEN | 4 | EXCEPTION; history + generator | fixed |
| F4 | `_read` survivors relabelled KILLED, bracket copied, appended after signing | GREEN | 4 | **MEASURED_V23**; in-place re-sign gives 2 | RED post-sign; see F4fs and L2m |
| F4b | the same, written in place | – | 6 | MEASURED_V23; RED by history | held |
| F3 | relabelled KILLED with no bracket | RED | 2 | EXCEPTION | held |
| F6 | committed `_declared` entry edited in place (survivors dropped) | GREEN | 4 | EXCEPTION ("generator's 60") + history | fixed |
| F7 / F7b | older STORY entry rewritten / deleted after signing | GREEN | 7 / 7 | history + pin | fixed |
| F8 | content of a consumed audit row changed after signing | GREEN | 3 | history + pin | fixed |
| F5a | audit row with a zero `source_sha256`, after signing | GREEN (unnoticed) | 1 | pin moved | fixed |
| F9 | superseded P3 entry given `runner: 2` | guard only | 3 | guard inside `MP` + pin | fixed |
| F10 | V2.1 historical entry of `_binds` deleted | guard only | 7 | `_binds` → EXCEPTION, guard | fixed |
| F11 | kill test of 46 CURRENT_V22_RULE targets gutted after signing | GREEN | 1 | `tests/v2` pin moved | fixed (reopened by L2m) |
| L1 | an EXCEPTION row relabelled in the committed policy | RED | 2 | sha256 + row | held |
| L2 | F1, then re-derived and the seq-15 entry re-pinned **in place** | GREEN | 2 | "ledger append-only rule (HEAD vs 7446af9d…)" | fixed in place; **bypassed by L2m** |
| L3 | second `"entries"` key | guard only | 7 | strict JSON + guard | fixed |
| L4 | `git replace` + `assume-unchanged` | GREEN (local) | 1 | "git replace refs … (fail closed)" | fixed |
| L5 | authority text `"x"` | GREEN | 3 | "does not quote its ruling digest" + immutability | fixed |
| D1 | uncommitted audit edit with a corrupt index (`git status` rc 128) | GREEN | 2 | "uncommitted evidence …" + "guard could not run (fail closed)" | fixed |
| L0 | harness-written ruling entry (state G) | GREEN | **0** | well-formed entry = commit rights | **open** (declared, DESIGN §4) |
| seq14 | any seq 15 entry | RED | RED | `test_v23_seq14_ledger:46` | **open** (owner input, DESIGN §6.2) |

## 3. New attacks against the v5 mechanisms [M]
| id | what I did | expected | post | pre | result |
|---|---|---|---:|---|---|
| **L2m** | From G: F4 forgery appended. `tests/v2/test_c2_file_artifact.py` gutted. Policy re-derived (counts 119/756/121). New seq-15 entry appended in side-branch commit `fae93963` off G0, dated 2000-01-01, then `git merge --no-ff`. G remains an ancestor. HEAD's ledger ≠ G's. | RED | **0** | `_read` **MEASURED_V23** (forged); `file_artifact.py::DIGEST` CURRENT_V22_RULE (kill test gutted) | **DEFECT (blocker)** |
| F4fs | From the patch commit: F4 forged first, then derived and signed | declared residual | **0** | `_read` MEASURED_V23 | GREEN, declared (DESIGN §4) |
| F5b | audit row for `approve`'s survivor with the entry's digest; grounds "forged by the adversarial harness" | inherited | 4 post-sign | **MEASURED_V23** (EXCEPTION before) | if forged before signing, the row passes unreviewed (§6.3: the owner reviews EXCEPTION rows only) [I] |
| F11u | the same gutting, uncommitted | boundary | **0** | CURRENT_V22_RULE | `pins` reads HEAD object ids, not the working tree. Nothing uncommitted ships. CI checks out clean. No release impact [I] |

L2m details [M, `l2m_detail.json`; mechanism reproduced in `toygit/`]:
- `git log --reverse --full-history -- RELEASE-DECISIONS.json` lists `fae93963 2000-01-01 … ATTACK-SIM backdated` first.
- In the L2m state:
  - `released_evidence_guard` PASS (seq ≥ 13 is not protected).
  - LedgerHistory OK; governance 30 OK.
  - seq14 FAILED, with the same "strictly 1..14" message as at G.
- With the landing's amended `:46` pin (not in the patch) [I]: the amended test would be RED unless the same push also
  edits that pin. `tests/v23` is not in `MP`'s pins. So the witness rests on commit rights, as seq 13/14 do.

A related design gap [R/M], minor: v5 has no legitimate re-sign path.
- A second `LEDGER_ID` entry is refused ("no single", `T:174`).
- An in-place re-pin is refused (L2: 2 lines [M]).
- Yet DESIGN §2/§6.3 say: "every re-measure moves a pin: re-derive and re-sign (intended)".
- Today, re-signing works only through the L2m path or a history rewrite.
- A fix that checks every revision holding the entry, not only the first, closes L2m, but it then needs a defined
  superseding-entry rule. [I, not implemented]

## 4. The owner's DO-NOT list
| DO-NOT | finding |
|---|---|
| sealing disabled anywhere | **No** [R/M].<br>• The tag `v2.3.0` path runs `AISEF_SEALING=1 … RQ --version 2.3.0`; every other ref runs the removed command byte-identical in `else`.<br>• In sealing, `RQ.main` honours no marker. |
| a failure swallowed or skipped | **No new swallow found** [R].<br>• Every `except` in `MP` returns a RED line (`:106` → mismatch line, `:182`, `:198`, `:238`, `:258`).<br>• `:216` skips only an unparseable revision when it looks for the first holder.<br>• No wildcard. `T:468` `skipTest` is the stated ThisTree skip once a policy exists. |
| unmeasured target reported as measured | **Yes**: L2m (post-sign, re-signed by a non-owner), F4fs (declared), F5b (inherited). |
| currency / fail-closed check weakened | **Yes, via L2m**: a gutted kill test is re-pinned GREEN. Otherwise the pins close F11 post-signing. The I4 drift before signing is a declared limit. |
| exception added without authority / without failing closed | **Yes**: L0 (declared) and L2m (the owner's entry replaced). |
| works for a version other than 2.3.0 | **No** [M].<br>• `MP --check --version 2.3.1` exits 1.<br>• `decide` FAILs for 2.3.1 and 2.3.0rc1.<br>• The workflow matches the exact tag. |
| policy/record edited without the gate noticing | **Yes, via L2m**. F7/F7b/F8/F9/F10/L1/L3/L5/F5a/D1/L4 are all RED now. |

## 5. `RQ.decide` / `Result` binding [M, `decide_probe2_sealing.json`, AISEF_SEALING=1]
The first, non-sealing run skipped the RoundV23 cases (round gate), so those 3 rows were invalid and only the sealing
run is used.
- **PASS:** only when the 8 bound subTests fail and the policy holds.
- **FAIL:**
  - a policy problem;
  - version 2.3.1 or 2.3.0rc1;
  - `policy=None`;
  - the bare method fails;
  - a `[V2.1]` subTest;
  - another sealing failure.
- **Impostors**, all unbound → FAIL: an `id()` impostor; the same class and module name in another class; a subclass of
  the genuine class; the genuine method's subTest raising an error.
- **Declared in-process ceiling:** the genuine class with its method monkeypatched in process → PASS. It needs a
  malicious committed test. Minor.

## 6. Patch hygiene [M]
- `git diff 04706084 6a1a3117` touches 4 files: `tests.yml`, `T` (new), `MP` (new) and `RQ`. Nothing changes under
  `aisef/` or `aisef2/`. No existing test file changes.
- The 12 removed lines are all rewritten: `RQ`'s import, `decide` signature, docstrings, `run_suite` return and `main`
  calls, and the sealing command, moved byte-identical into `else`. No assertion is removed or loosened.
- At `6a1a3117`: T 31 OK raw and sealing; seq14 3 OK; `MP --check` exit 1 ("policy … missing (fail closed)").

## 7. Not done / to close [I]
- Not run: full suite, a real `RQ --version 2.3.0` sealing run, `test_replay_v22`, Q0RoundV23, Linux/Windows.
- The GREEN states are `MP.problems()` = [] only. On a real tag the sealing job stays RED for the other failing methods
  (DESIGN §1).
- **L2m:** run `REG.ledger_problems(R, HEAD)` for EVERY revision R that holds `LEDGER_ID`, independent of order.
  Specify a superseding-entry re-sign rule. Add a merge/backdate case to `T`.
- **L0 / F4fs / F5b:** need an owner key or re-execution (owner decision).
