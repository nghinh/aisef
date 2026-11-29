# F5 Qualification Disposition — 118 survivors (Report B)

Status: **FIRST-PASS DISPOSITION PREPARED.** No survivor is declared EQUIVALENT or
QUALIFIED. EQUIVALENT_CANDIDATE is a *proposal* only — each requires reproduction +
independent review (owner-reserved) before it is final. Affected qualification remains
**RED**.

Method: one classifier agent per target read the frozen BASE source (`2682d1ba`) + the
per-target kill-test set statically (no execution); every REAL_GAP / PRODUCT_DEFECT proposal
was then adversarially re-checked by a second independent agent. Claims where the auditor
found covering evidence were downgraded. Full data: `scratchpad/f5_audit/disposition.json`;
agent transcripts: `wf_801ed2cd-cc9/journal.jsonl`.

## Disposition tally (118)

| category | count | meaning |
|---|--:|---|
| **PRODUCT_DEFECT** | **0** | no survivor exposed a genuine product bug |
| **REAL_GAP** (audit-confirmed) | **5** | behavior changes, **no** test exercises the path — real coverage gap |
| **CLOSURE_GAP** | **2** | killed by an existing suite test the per-target kill-set closure omitted |
| **WEAK_ASSERT** | **60** | behavior changes, a test runs the line but asserts too weakly |
| **EQUIVALENT_CANDIDATE** (proposed) | **51** | no observable behavior change — proposed equivalent, needs reproduction + review |

The absence of any PRODUCT_DEFECT is the central result: 3,481/3,599 mutants killed, and of
the 118 survivors none indicates incorrect production behavior.

## A. REAL_GAP — 5 confirmed coverage gaps (ACTIONABLE)

All five are on `aisef2/probe/process_effect.py::_watch`, on the deadline-integrity guard
at BASE L991–995 (the `INV-MUTATION-AUTHORITY` / §9.3 signal-ledger comment is in-source
there). None is a product bug — the code is correct; the **tests do not exercise a present
RESULT that overran its window / surfaced on the read-to-end**. Every stamped RESULT in the
suite is in-window (`units._stamped` emits 0.0/0.1), so `_overran` is always `None` at L995
and these guard distinctions are never driven.

1. `L978 "RESULT" emptied` — guard `if "RESULT" not in seen` becomes always-true; a RESULT
   surfacing only on the L977 read-to-end while `run.members()` is truthy is misreported.
   Uncovered: `FakeRange` writes the marker file in one shot (never drives the re-read race;
   T19b's own docstring concedes this).
2–5. `L995 OBSERVED → {HARNESS_FAILED, UNSUPPORTED, SUBJECT_DEADLINE, NON_CONTROLLER_SIGNAL}`
   — the guard that gates `_overran`. Divergence appears only for a present OBSERVED RESULT
   with `_overran` non-None, which no kill-test supplies. Case #5 is the most consequential:
   it could mask a §9.3 signal-ledger event behind SUBJECT_DEADLINE — exactly what the
   in-code `INV-MUTATION-AUTHORITY` comment forbids.

**Disposition:** add kill-tests that drive a present RESULT which overran the controller
window (out-of-window / out-of-order stamps) through L995, and the L978 re-read race.
Relates to `FINDING-PE8-DEADLINE-INTEGRITY-001`. This is **test** work, not a product fix.

## B. CLOSURE_GAP — 2 (kill-set under-selection; see FINDING-F5-CLOSURE-UNDERSELECT-001)

`aisef2/app/bundle_cli.py::RELEASES` L132 `'2.2.0'` emptied, and its `compiler_digest`
emptied. The classifier proposed REAL_GAP; the auditor **refuted** it: `test_pe8_cr8_compat.py`
(present at BASE, ancestor `e9817341`) indexes `RELEASES["2.2.0"]` and calls
`load_for_release(data,"2.2.0")`, so both mutants **raise and fail that test** — they are
killed by the existing suite. They survived only because that file was **not in RELEASES'
6-file kill-set closure**. This is a runner closure/selection gap, not a product or
assertion weakness. It also means the raw survivor count is an **upper bound** relative to
the closure-selected kill-sets (see caveat).

## C. WEAK_ASSERT — 60 (test-strength gaps)

Behavior changes but assertions are too weak to notice. Largest clusters: `RELEASES` 24
(the 2.2.0 compatibility-matrix row — enum swaps / dropped dict entries / emptied probe-id
strings checked only by a label-only iterator), `_authentic` 15, `_ground`/`_journal`/
`migrate` 5 each, plus `shape_problems`, `exposure_of`, `_closed`, `seal`. Disposition:
strengthen the named assertions (contents, order, exact message) — test work, no product fix.

## D. EQUIVALENT_CANDIDATE — 51 (PROPOSED, owner-reserved)

Proposed semantically equivalent: emptied help/description strings never asserted and not
affecting control flow; set reorderings; dict entries never read; an unreachable defensive
`except` arm (`bundle.py::load` L189 — KeyError unreachable in that try). **Not declared
equivalent.** Each needs reproduction + independent review before it may be marked
EQUIVALENT and excluded from the kill obligation. Largest: `main` 17, `HARNESS/main` 6,
`seal` 6, `migrate` 5, `_group` 4.

## Caveat on survivor-count completeness

A survivor is defined relative to its target's **closure-selected** kill-set. The RELEASES
CLOSURE_GAP shows the closure can omit a covering suite test, so running the **full** suite
against these mutants could kill some that are counted here as survivors. The 118 figure is
therefore an upper bound on true (full-suite) survivors; a full-suite re-check of the 51
EQUIVALENT_CANDIDATEs and 60 WEAK_ASSERTs is the recommended next verification before any
EQUIVALENT determination is finalized.

## Bottom line

- **0 product defects** across 3,599 mutants.
- **5 real coverage gaps** (all deadline-integrity; test work) + **60 weak assertions** →
  test-suite strengthening backlog; none blocks on a product change.
- **2 closure gaps** → a runner test-selection fix (`FINDING-F5-CLOSURE-UNDERSELECT-001`).
- **51 equivalent-candidates** → await owner-reserved reproduction + independent review.
- Affected qualification stays **RED**; no global F5 PASS.
