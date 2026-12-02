# FINDING-F5-FIRSTLAUNCH-INCIDENT-001 — F5 parallel first-launch empty-target incident

Status: **DISPOSED** (owner review 2026-11-28). Campaign continued, not restarted.
BASE: `2682d1ba` (frozen). Platform: Darwin 25.5.0 arm64, Python 3.14.7, 8 cores, git 2.53.0.

## Disposition (owner wording, 2026-11-28)

> **NO UNAUTHORIZED EXECUTION OBSERVED — COMPLETE HISTORICAL VERIFICATION UNAVAILABLE.**

No claim of absolute proof that no unauthorized target executed is made.

## What happened

The first parallel launch used a worker wrapper that read its target list with `mapfile`,
which is absent on this host's bash 3.2. Each worker's target array was therefore empty, and
`mutation.py --run-affected` **with no named targets measures the entire affected set** — which
includes the 100 unauthorized unrelated stale targets. The launch was aborted and all processes
killed within ~20 minutes of start.

## Preserved observations (support the disposition)

- Workers were observed in `impact.classify` (the static classification phase; it executes no
  mutants and spawns no kill tests).
- **No mutation entries were written** (every worker record showed 0 measured at inspection).
- **No kill-test (pytest) subprocesses were observed** at inspection — only the 4 `mutation.py`
  classify processes.
- The opencode-stripped `PATH` was in force, so no provider was reachable regardless.
- **No unauthorized evidence was committed or merged.** The main round record stayed at BASE
  `2682d1ba`, 51 entries, byte-prefix sha256 `0ef95de460e26099f4782181e52a8051f9883924ffc05518b206b2fbe0f05771`.

Execution vs. evidence-acceptance: no unauthorized *execution* was observed, and no evidence
(authorized or not) was *accepted* (written / committed / merged).

## Log-retention failure (recorded separately)

The raw first-launch `f5_worker_w*.log` files were **overwritten by the relaunch cleanup**
(`rm -f f5_worker_w*.log`) before this review was requested, so complete historical verification
of the aborted launch is **unavailable**. The surviving evidence is secondary (task-output
snapshots of the "0 measured / classify running" checks and the one worker-log line inspected
live, which showed "0 targets"). This is a process defect in the orchestration scripts: cleanup
deleted forensic logs.

**Control adopted:** all current-run worker logs, target partitions, per-worker record hashes,
the BASE prefix hash, platform identity and the guarded PATH are preserved under
`scratchpad/f5_audit/` and will be committed with the consolidated evidence. Future orchestration
must archive (never delete) worker logs before any relaunch.

## Immediate operational controls (accepted)

- bash-3.2-compatible target reading (`while read` loop, not `mapfile`).
- **Hard guard:** a worker refuses to run on an empty target list (exit 4), so an empty
  `--run-affected` can never be issued from the wrapper.

A separate CLI-level fail-closed contract (empty-target command must refuse; full-affected-set
must require an explicit distinct opt-in) is to be proposed **after** the campaign, as its own
change with its own impact assessment — not a mid-campaign runner modification.
