# FINDING-F5-CLOSURE-UNDERSELECT-001 — per-target kill-set closure omitted a covering test

Status: **OPEN (runner/closure finding; no product defect).** BASE `2682d1ba`.

## What

Two surviving mutants on `aisef2/app/bundle_cli.py::RELEASES`
(`L132 '2.2.0' emptied`, `L132 compiler_digest emptied`) are in fact **killed by an existing
suite test** — `tests/v2/test_pe8_cr8_compat.py` — which the F5 run's **per-target kill-set
closure did not select** for this target.

Verified at BASE:
- `test_pe8_cr8_compat.py` exists at `2682d1ba` (ancestor `e9817341`), no skips.
- It indexes `bundle_cli.RELEASES["2.2.0"]` (lines 79, 85, 95, 123, 126) and calls
  `bundle_cli.load_for_release(data, "2.2.0")` (lines 97, 129).
- Emptying the `'2.2.0'` key → `KeyError`; emptying `compiler_digest` → `load_for_release`
  fails its `rel["compiler_digest"] != COMPILER_DIGEST` guard → `MigrationError`. Either way
  the test fails, i.e. kills the mutant.
- RELEASES' recorded kill-set was 6 files: `test_v21_bundle_tools`, `_identity`, `_review`,
  `_continue_usage`, `_continue_integrity`, `_migrate_semantics` — **`test_pe8_cr8_compat.py`
  is absent.**

## Why it matters

A survivor is only meaningful relative to the kill-set the closure selected. If the closure
(`impact.classify` / `s2.closure`) can omit a test that provably exercises the target, then:
- the raw survivor count (118) is an **upper bound**, not an exact count of full-suite survivors;
- EQUIVALENT determinations must not be finalized from the selected kill-set alone — a
  full-suite re-check is needed first.

## Scope of the check done

Only the 7 REAL_GAP/PRODUCT_DEFECT-flagged survivors were adversarially audited against the
broader suite; this closure gap surfaced there. The 60 WEAK_ASSERT and 51
EQUIVALENT_CANDIDATE survivors were classified against their **selected** kill-sets only, so
more closure omissions may exist among them.

## Proposed remediation (NOT done — awaiting owner)

1. Diagnose why the RELEASES closure omitted `test_pe8_cr8_compat.py` (test→source mapping
   for the `RELEASES` constant / cross-release attribution path).
2. Re-run the 118 survivors against the **full** v2.3 suite to get the true full-suite
   survivor set before any EQUIVALENT determination.
3. Treat (1) as its own change with its own impact assessment — not a mid-disposition runner edit.

This is a measurement-selection finding; the product code is correct and the test suite
already covers these two mutants.
