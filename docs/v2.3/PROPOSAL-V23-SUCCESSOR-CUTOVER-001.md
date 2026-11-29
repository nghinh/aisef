# PROPOSAL — canonical-gate cut-over for the four transition successors (owner ruling 2026-11-29 §5)

Status: **PROPOSAL ONLY — no code changed.** Any implementation edits `validation/v2/mutation.py`
and is therefore gated by the runner-sha blast-radius analysis (package item F) and belongs to the
ONE batched registry change.

## The gap, precisely

- The four successors (`transitions.py::STORY/WITHIN/RUN/symbol_of`) have **committed round-v2.3
  entries that pass `v23_admissible` ([] — verified)** in the consolidated record.
- The canonical gate still reports them RED via **`problems_of` (mutation.py:2846)** — the P3
  phase leg: `out = [f"{t} has no mutation result" for t in PHASE_TARGETS[phase] if t not in seen]`,
  where `seen` is built from the **historical phase record only**. `superseded()` retires the GONE
  symbols' demand under `V23_RETIRED_PHASE` but never lets a successor's round entry satisfy the
  phase obligation. (The round leg in `check()` (:2857-2861) validates only `V23_NEW_TARGETS`,
  which does not contain the successors.)
- This is the documented staged-cut-over state ("visible in check() as 'has no mutation result'",
  mutation.py:2778-2783). **Not evidence loss — but canonically RED**, as the Owner states.

## Narrow correction (design)

In `problems_of`, **only when `phase == V23_RETIRED_PHASE`** and **only for the successor set**
(`set(V23_RETIRED.values())` plus, if the Owner rules it in, `symbol_of`, the registered NEW
authority of the same migration): a successor `t` absent from the phase record's `seen` is
satisfied **iff ALL of**:

1. `v23_newest(root)` yields an entry for `t` with **no I7 error-stub** (committed; append-only
   prefix holds — both already fail-closed inside `v23_newest`);
2. `v23_admissible(entry, root) == []` (source/platform/generator/environment/kill-file bytes
   current, `identity.dirty is False`, T0 all PASS — the ONE admissibility rule, unchanged);
3. `target_problems(entry, root) == []` (every mutant KILLED with a confirmed bracket, or its
   survivor audited — so unaudited survivors keep the target RED);
4. `v23_retirement_problems(root) == []` (retired symbols provably absent, historical provenance
   present, successors registered — the existing fail-closed controls, unchanged).

Anything short of all four leaves the existing `"{t} has no mutation result"` error **verbatim** —
no diagnostic is suppressed, no exception list is introduced (the successor set is already the
first-class `V23_RETIRED` registry), and retirement alone still grants **nothing** (satisfaction
requires the successor's own admissible, fully-killed-or-audited measurement — condition 2+3).

## Negative controls (each must stay RED; tests written with the change)

| control | mechanism that keeps it RED |
|---|---|
| Missing successor entry | condition 1 fails (`t not in v23_newest`) → original error verbatim |
| Uncommitted successor entry | `v23_newest` I7 error-stub → condition 1 fails |
| Dirty entry (`identity.dirty` true/absent) | `v23_admissible` fails → condition 2 |
| Inadmissible/malformed provenance (missing `runner_sha256`/`tree_sha256`, stale closure/kill-file bytes, bad T0) | `v23_admissible` fails → condition 2 |
| Unaudited survivor on a successor | `target_problems` fails → condition 3 |
| Retired-symbol resurrection (symbol back in source) | `v23_retirement_problems` fails → condition 4 (and the retired symbol's own demand resumes, unchanged) |
| Historical v2.2 replay | untouched: the change is inside the `phase == V23_RETIRED_PHASE` branch only; `V21_RETIRED`, `SUPERSEDED`, other phases and all frozen records are never reinterpreted |

Red-before/green-after obligation for the implementation: each control exercised by a unit test
against a doctored record/tree fixture; plus the positive case (all four conditions hold → the
error clears and the successor reads as measured).

## Impact note

The edit touches `validation/v2/mutation.py` ⇒ changes `blob_sha(MUTATION_REL)` ⇒ every runner-2
observation fails `impact.admissible` "it was not run by head's runner" (impact.py:866) until
re-measured. **Therefore: implement only inside the ONE batched registry change** (together with
the deadline-file + closure-fix + WA-file registrations), after the empirical `--affected`
experiment reports the exact invalidation set (item F). No early implementation; no rebinding of
old records; no target silently exempted from remeasurement.
