# B5 — `aisef grade`: contract of the first executable slice (DRAFT)

Status: **DRAFT, lane `lane/v2.3-slice-grade`, not merged.** Authority: Owner ruling "PRODUCT DELIVERY GATE 1"
(2026-12-03) §2 — a minimal, isolated change to `story_runner.py` that exposes the grade-diff execution seam, and the
smallest end-to-end slice on top of it. This document is the contract of that slice only. It does not tick B5, C8 or
E8 in `MASTER-CHECKLIST.md`, and it changes no frozen text (`ARCHITECTURE.md` §8 row B5 stays the target).

## 1. What it is

    aisef grade --project BUNDLE --repo REPO --head REF --out DIR

Grades a candidate that **already exists** — the diff `bundle baseline .. REF` in `REPO` — against an approved bundle,
with the kernel's own story path minus DEVELOP and minus the review: ADMIT at the baseline → PROVE at the candidate
(two parties, two checkouts) → QUALITY (the story's tests: execution, vacuity, relevance, regressions) → SCAN (the
local scanner, informational) → MERGE into the run's own clone → POST_MERGE re-proof → DECIDE.

It makes no provider request and starts no client: nothing of `app/client.py` or `app/preflight.py` is called (both
are imported, through `app/run.py`, whose helpers `grade` reuses). Nothing in `REPO` is written.

## 2. Inputs

| Input | What it is | Rule |
|---|---|---|
| `--project` | a project bundle, `aisef-v2-project/1` | loaded by `bundle.read`, the function `aisef run` loads it with: every seal re-checked, every contract approved by a `human:<name>`, every spec compiled under this release's probes |
| `--repo` | the project's git repository | cloned (`--no-hardlinks`) into `DIR/repo`; the source is never written; every git runs under the kernel's isolated configuration (B4) |
| `--head` | the candidate: a branch, a tag, or a commit SHA (7–40 hex) of `REPO` | resolved in the grade's own clone, in this order: branch (`origin/<REF>`), tag, SHA (a commit the clone holds; a clone of a local repository copies its object store, so a commit no ref reaches still resolves by SHA). No revision expression (`a..b`, `x^{tree}`, `refs/...`) is accepted |
| `--out` | the grade directory | must not exist; never reused, never removed |

`grade` approves nothing. There is no flag that approves, skips a check, or names a different baseline: the baseline
is the bundle's (`plan.baseline`).

## 3. What is refused, and why (exit 2)

Refused before anything is written (no `DIR`):

1. the bundle does not load — unreadable, not a bundle, a seal that does not bind, **a contract without a binding
   human approval** (`bundle.BundleError`, the text `aisef run` prints);
2. the plan holds more than one story (this slice grades exactly one);
3. the story names no tests (the kernel's quality stage judges the candidate's tests, and its `DeveloperTests`
   refuses an empty set: with none there is nothing to judge);
4. `DIR` exists;
5. git is older than 2.31 (B4).

Refused after `DIR` was created (the directory stays as the record of the refusal, `GRADE.json` says
`delivery_verdict: NOT_REACHED` with the refusal under `failure`; nothing of the candidate was executed):

6. the repository cannot be cloned, does not hold the plan's baseline, or its requirements document at the baseline is
   not the bundle's (`run.check_repository`) — **baseline identity**;
7. the serve-surface tripwire finds sealed stimulus/observable content or the bundle in the tree at the baseline
   (`tripwire.scan_repo`, as a run);
8. **the plan is not admitted** — the nine static checks of RFC §12 with this release's calibrations (`run.admit`); this
   is what `aisef bundle lint` reports as NOT_READY;
9. `--head` names no branch, tag or commit of the repository;
10. the baseline is not an ancestor of the candidate (the diff would not be the candidate's own change);
11. the candidate is the baseline, or its tree does not differ from the baseline's (an empty diff is not a candidate);
12. **scope**: the diff touches a path outside the bundle's `product_roots` (up to ten paths are named).

Rule 12 is new in `grade`. A normal run tells its developer session to work inside `product_roots` but does not
enforce it on the commit; `grade` receives a diff nobody constrained, so it enforces the only scope a bundle
declares. The requirements document is outside `product_roots` in every shipped example, so a candidate that edits
it is refused by the same rule.

Everything else a normal run applies to a developer's change is applied by the same kernel code, unchanged: story
admission at the parent (a developer artefact never runs there, invariant IX), the two-party proof of every obligation
at the candidate, engineering quality (the story's declared tests must exist, run, be non-vacuous against the diff and
relevant to it; regressions), the scanner, the merge, the post-merge re-proof. A failure there is a FAIL (exit 1), not
a refusal.

## 4. Journal

A grade run writes one journal, format 3, at `DIR/run/journals/aisef-grade.jsonl`, through the kernel's `RunScope`
and its six control projections (the writer refuses anything they refuse). Event types it may hold:

    run/begin  capability/resolved  run/spec-resolved  plan/frozen
    story/begin  story/resource-acquired  story/resource-released  probe/evaluated  story/admitted  story/plan-drift
    gate/check  proof/verified  tests/adequacy  tool/invoked  tool/result
    gate/decision  story/commit | failure/observed + story/rollback  story/dispose  story/end
    run/dispose-begin  run/end        (run/interrupted when the run is interrupted)

It holds **zero** `provider/request` and zero `provider/result` events, and no review row (`gate/check` `…:review`).
No developer stand-in and no synthetic provider event is written. There is no retry: the candidate is fixed, so a
failure is a rollback (`story/retry` never appears).

The RunSpec the journal chains binds: the kernel, the interpreter, the test interpreter, git, each active probe, the
scanner — and **no model capability** — with the settings layers `mode = grade`, the candidate's full SHA, the bundle
digest, the plan hash, the requirements digest and the timeouts. The RunSpec revision is the baseline.

## 5. The record: `DIR/GRADE.json` (`aisef-v2-grade-record/1`)

Written once, atomically (a sibling file renamed into place), in a `finally`: whatever happens after `DIR` exists, the
directory ends with a record. A directory without `GRADE.json` is not a grade result. The record says:

| Field | Content |
|---|---|
| `mode` | `"grade"` |
| `baseline`, `head`, `candidate`, `diff` | the bundle's baseline, the ref as given, the full SHA graded, the paths the diff touches |
| `delivery_verdict` | `PASS`, `FAIL` or `NOT_REACHED`, re-derived from the journal by `run.delivery`; never `PASS` when the run raised, when it did not end in a normal shutdown (closing raised, or the shutdown was refused and the run interrupted), or when the journal holds a provider request |
| `failing` | on FAIL: each `gate/check` row that did not pass — the obligation (`S1:proof:C-ADD`, `S1:quality`, `S1:post-merge:C-ADD`, …) and its detail |
| `productproof`, `story_outcomes`, `admission`, `journal`, `runspec_hash`, `invariants`, `stimulus_tripwire`, `scanner`, `diagnostics` | as a run record |
| `provider_requests` | counted from the journal; `0` |
| `review` | `{"ran": false, …}`: no review ran in grade mode |
| `authenticity` | "consistent, not authenticated": no signature, no evidence anchor |
| `confinement` | the candidate's code ran unconfined, under the invoking user's privileges |
| `verify` | not supported in this release |
| `failure` | `null`, or the type, detail and stage of what stopped the run |

A grade directory holds **no `RUN.json`, no `RUN.started.json` and no `EVIDENCE.json`**: it is not a run directory,
and every reader of one (`aisef run --verify`, `aisef run --parent`, `aisef bundle continue`) finds no run record there.

## 6. Exit status and output

| Exit | Meaning |
|---|---|
| 0 | `delivery_verdict` PASS |
| 1 | FAIL (the failing obligation is printed under `failing`) |
| 2 | refused (§3), or any error: an unexpected exception is printed as `aisef grade: error: …`, exit 2, and the record — if `DIR` was created — is never PASS. A kernel `InvariantError` is a `BaseException` that nothing inside `aisef2` may hold (RFC §4): `grade` does not catch it; the `aisef` dispatcher (`aisef/cli/parser.py`) lets the process end with its traceback and status 2 — never the status 1 an uncaught exception would exit with, which is FAIL's. An interruption (Ctrl-C) is not mapped: the record is written, never PASS, and the process ends as Python ends it |

stdout: one JSON object (`project`, `mode`, `baseline`, `candidate`, `delivery_verdict`, `delivery_blocked_by`,
`failing`, `story_outcomes`, `provider_requests`, `review`, `authenticity`, `confinement`, `record`). Refusals and
errors go to stderr.

## 7. Cleanup

The same machinery as a run: each checkout and the scratch directory are `StoryScope` resources released at the
story's disposal (`git worktree remove`, the `TemporaryDirectory` handle); the candidate's tests, the probes and the
scanner run in owned process ranges released before their stage returns; the `RunScope` is shut down (or interrupted)
in the `finally`. After PASS, FAIL and refusal `DIR/work/ws` and `DIR/work/merge` are empty and the clone lists one
worktree. `DIR` itself stays: it is the record.

## 8. `aisef run --verify` on a grade directory

Not supported in this slice. `aisef run --verify --out DIR` on a directory that holds `GRADE.json` is **refused**
(exit 2, `aisef run: refused: … holds a grade record …`), before any verification runs; it never prints `VERIFIED`.
`verify()` called directly finds no `RUN.json` and answers `REFUTED` (unchanged code).

## 9. What this slice does NOT provide

- **No signature and no evidence anchor.** The record is consistent with its journal; nothing authenticates either.
  Anyone who can write `DIR` can rewrite both.
- **No confinement of the candidate beyond what a normal run gives its tests and probes** (owned process ranges, a
  scrubbed environment, a test interpreter of its own). The candidate's tests and the code the probes exercise run as
  the invoking user with that user's file and network access. Do not grade a diff you would not run.
- **One story only.** A bundle whose plan holds more than one story is refused.
- **No `--verify` support** (§8), no `--parent`/continuation, no `--diff FILE`, no `--base`.
- **No review.** Nothing replaces the reviewer; the record says so.
- **No retry and no feedback** to whoever produced the candidate.
- No path rule finer than `product_roots`; no rule about symlinks or submodules a diff adds; no Windows claim.
- The E1 verdict fold, the E7 record writer and the A2 signature of the frozen design are not used: the record is this
  slice's own format.

## 10. Kernel seam (the only change to `aisef2/orchestrate/story_runner.py`)

`StoryInputs.candidate: str | None = None`. When it is a full SHA, `_attempt` takes it as the candidate: the DEVELOP
stage (and its `provider/request`) is skipped, QUALITY always runs (a given candidate is always a change to judge),
and the review is skipped while the scan still runs. `None` — every existing caller — is the path as it was; the
v2.2.0 golden journal test (`tests/v23/test_v23_story_golden.py`) and the E5 lifecycle tests stay green unchanged.
