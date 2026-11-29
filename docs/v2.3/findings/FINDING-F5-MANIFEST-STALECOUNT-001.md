# FINDING-F5-MANIFEST-STALECOUNT-001 — pre-run scope manifest undercounted 9 targets

Status: **RESOLVED (reference data corrected from BASE; measurement unaffected).**
BASE: `2682d1ba` (frozen). Platform: Darwin 25.5.0 arm64, Python 3.14.7, git 2.53.0.

## Summary

The bounded F5 run's **scope manifest** (`scratchpad/f5_audit/F5-MANIFEST-133.json`, a
campaign bookkeeping artifact — *not* committed evidence) stored a per-target mutant
count that was **stale for 9 of the 129 authorized targets**, undercounting them by a
combined **127 mutants**. The single-controlled integration gate (`f5_merge.py`)
correctly **rejected** those 9 targets on its manifest cross-check and refused to write
the consolidated record. Investigation showed the **measurement is correct and complete**;
only the stored reference number was stale.

## The 9 undercounted targets (stale → BASE-true)

| target | manifest (stale) | BASE-true | Δ |
|---|---|---|---|
| `aisef2/app/bundle_cli.py::RELEASES` | 60 | 92 | +32 |
| `aisef2/app/bundle_cli.py::continue_from` | 213 | 217 | +4 |
| `aisef2/probe/process_effect.py::ON_DEADLINE` | 3 | 9 | +6 |
| `aisef2/probe/process_effect.py::ProcessEffectProbe._observe_in` | 23 | 38 | +15 |
| `aisef2/probe/process_effect.py::ProcessEffectProbe.enforcement` | 1 | 3 | +2 |
| `aisef2/probe/process_effect.py::ProcessEffectProbe.observe` | 34 | 54 | +20 |
| `aisef2/probe/process_effect.py::_concluded` | 24 | 53 | +29 |
| `aisef2/probe/process_effect.py::_watch` | 41 | 56 | +15 |
| `aisef2/probe/process_effect.py::verdict_of` | 5 | 9 | +4 |

The other **120** authorized targets and the **4** frozen transition targets matched the
manifest exactly. Total scope reconciliation: **3,666 → 3,793 mutants** across the 133
targets (127 of which were the undercount; the 129 authorized = 3,599, the 4 transitions
= 194).

## Why the measurement is NOT in doubt

For each of the 9, the measured entry was verified against the **live generator run on the
frozen BASE source** — the immutable source of truth:

- **measured mutant count == live generator count** on BASE (92==92, 217==217, …) — an
  order-independent equality.
- **`identity.generator.mutated_slices_sha` (measured) == live recompute** (e.g. RELEASES
  `48526ef0f4a5c3e9…`), i.e. the measured mutant *set* is exactly the generator's output
  on BASE.
- `slice.null_sha256`, `closure`, `enum_modules`, `kill_files`, `kill_tests`,
  `measured_on==BASE`, `dirty==False` all verified live by the gate.
- The generator is deterministic (verified: in-process order-stable **and** set-stable
  across calls).

Every field the gate recomputes from BASE agreed. The **only** disagreement was with the
manifest's static stored number, which is a derived cross-check, not primary evidence.

## Root cause

The manifest was generated from an earlier generator/source snapshot (before the final
BASE source of these two files was frozen), so its stored counts for the 9 targets
predate the current generator's output on BASE. The generator legitimately produces more
mutants for these functions than the snapshot recorded.

## Remediation (taken)

- Preserved the stale manifest byte-for-byte as `F5-MANIFEST-133.stale.json` (audit trail).
- Recomputed **all 133** target counts from the current generator on BASE
  (`scratchpad/f5_regen_manifest.py`); exactly the 9 above changed, all upward; total 3,793.
- Re-ran the integration gate against the corrected manifest.
- The gate's logic was **not** weakened: its strongest check — measured
  `mutated_slices_sha` vs live BASE recompute — was already passing for all 9; correcting
  the manifest removed a false negative from a redundant, weaker static cross-check.

## Scope-authority note

No new targets were added. The authorized **target set** (133 functions) is unchanged and
the four partitions equal exactly the 129 authorized targets (no stray, no duplicate, no
missed). Measuring the true mutant population of the authorized functions (3,793, not the
stale 3,666) is a *more complete* measurement of the same authorized scope, not an
expansion of it. The earlier "3,666 mutants" figure reported to the Owner derived from the
stale manifest; the BASE-true figure is **3,793**.
