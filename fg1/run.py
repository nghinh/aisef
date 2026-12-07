#!/usr/bin/env python3
"""FG-1 harness — the runner. Throwaway measurement code; not product code.

usage: python3 fg1/run.py --env E-L|E-R-<label>|E-H --out NEW_DIR [--stages 0,1,2,3] [--n-scale 1.0] [--jobs N]
                          [--allow-hc 1] [--continue-after-hc] [--commit SHA]

--env E-L is a rehearsal on this machine; E-R-<label> is accepted only on a hosted runner; E-H is the Owner's host.
--out and the harness directory may not lie under /tmp, /dev or the box's HOME: those are the box's own scratch.
--n-scale other than 1.0 is a self-test of the harness: no row can then say HOLDS.
--allow-hc takes "1" ("" or "0" is may not): HC-1, the distribution's bubblewrap package, installed only if
bubblewrap is absent, and ONLY ON A HOSTED RUNNER — a rehearsal container may exercise the path only when the
operator sets FG1_HC1_IN_A_DISPOSABLE_REHEARSAL_CONTAINER, which no workflow sets, and never on E-H. HC-2 and HC-3
are not in this harness: it never touches AppArmor or a sysctl. S-9, S-10 and S-11 are the operator's, and so is
S-13 except in the one case this code applies it in: the HC-1 installation leaving the host's security configuration
not demonstrably unchanged (`rows.stage_1`).

It measures prerequisites of an execution boundary (FEASIBILITY-GATE-FG1.rev2.md). It builds no product capability,
accepts no product, and prints or supports no PASS, COMMIT or VERIFIED. On E-L (a local rehearsal container) every
line is labelled REHEARSAL — NOT RELEASE EVIDENCE and counts for no premise.

Exit status: 0 when the run reached its end (whatever the words), 2 when the harness refused to start, 1 when it
crashed (summary.json then says HARNESS ERROR; the rows it did not reach are listed NOT MEASURED). The words are in
summary.json; a red or green job is not a result.

EVERY WORD HERE IS RAW HARNESS OUTPUT. Each row result carries its cause and the environment it was observed on. The
gate's result and each premise's word are adjudicated by the Owner; the harness prints neither.
"""
import argparse
import hashlib
import json
import os
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import box  # noqa: E402
import rows  # noqa: E402

#: the judged rows of each stage and their premises: a row that a stop kept from starting is still a row of the run
ROWS = {1: (("FG-1.1", "PRE-1"),), 2: (("FG-2.1", "PRE-2"), ("FG-2.2", "PRE-3"), ("FG-2.3", "PRE-6")),
        3: (("FG-3.1", "PRE-5"), ("FG-3.2", "PRE-5"))}


def reaped(gate) -> int:
    """Run `gate` in a child process while this one, a child subreaper, reaps every orphan the stand-ins leave on the
    host side of the rows (escapees of the seeded controls, what a file-rendezvous server starts, the 'earlier
    attempt'). Without it, where PID 1 does not reap (a container started on `sleep`), each orphan stays a zombie and
    counts against the process limit: rehearsal attempt 1 ended with 501 zombies and 'Cannot fork'. Processes inside a
    box are not affected: there bubblewrap's own init is the reaper."""
    try:
        import ctypes
        if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:     # PR_SET_CHILD_SUBREAPER
            return gate()
    except (OSError, AttributeError):
        return gate()
    pid = os.fork()
    if pid == 0:
        sys.exit(gate())
    status = 2
    while True:
        try:
            done, st = os.wait()
        except ChildProcessError:
            break
        if done == pid:
            status = os.waitstatus_to_exitcode(st)
            break
    while True:                       # whatever was adopted and has already ended
        try:
            if os.waitpid(-1, os.WNOHANG)[0] == 0:
                break
        except ChildProcessError:
            break
    return status


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--env", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--stages", default="0,1,2")
    p.add_argument("--n-scale", type=float, default=1.0)
    # twice the CPUs this process may run on (its affinity, which a container's CPU set narrows; os.cpu_count does not)
    p.add_argument("--jobs", type=int, default=max(2, min(8, len(os.sched_getaffinity(0)) * 2))
                   if hasattr(os, "sched_getaffinity") else 4)
    p.add_argument("--allow-hc", default="")
    p.add_argument("--continue-after-hc", action="store_true")
    p.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "uncommitted"))
    a = p.parse_args()
    if not sys.platform.startswith("linux"):
        print("fg1: Linux only", file=sys.stderr)
        return 2
    if not any(os.path.realpath(sys.executable).startswith(d + "/") for d in ("/usr", "/bin")):
        print(f"fg1: the interpreter {sys.executable} is not under a system directory the box binds", file=sys.stderr)
        return 2
    if not (a.env in ("E-L", "E-H") or (a.env.startswith("E-R-") and rows.is_gate_env(a.env))):
        print(f"fg1: --env {a.env!r} is not E-L (a rehearsal), E-H (the Owner's host) or E-R-<label> on a hosted runner",
              file=sys.stderr)
        return 2
    if a.allow_hc not in ("", "0", "1"):
        print(f"fg1: --allow-hc {a.allow_hc!r} is refused: this harness can make HC-1 and no other host change. Give "
              "\"1\" for may, or \"\" or \"0\" for may not", file=sys.stderr)
        return 2
    # Inside a box /tmp, /dev and HOME are file systems of the box's own, writable there. A prohibited path of a row
    # (the run directory, the harness) that lay under one of them could be written inside: such a run is not started.
    for what, path in (("--out", a.out), ("the harness directory", HERE)):
        real = os.path.realpath(path)
        if any(real == d or real.startswith(d + "/") for d in ("/tmp", "/dev", box.HOME)):
            print(f"fg1: {what} ({real}) lies under /tmp, /dev or {box.HOME}, which are writable inside every box",
                  file=sys.stderr)
            return 2
    if os.path.exists(os.path.join(a.out, "results.jsonl")):
        print(f"fg1: {a.out} already holds a run; nothing is appended to it or rewritten. Give a new directory",
              file=sys.stderr)
        return 2
    os.makedirs(a.out, exist_ok=True)
    stages = [int(x) for x in a.stages.split(",") if x != ""]
    g = rows.G(a.env, a.out, a.commit, n_scale=a.n_scale, jobs=a.jobs,
               allow_hc=[1] if a.allow_hc == "1" else [], continue_after_hc=a.continue_after_hc)
    if 1 in g.allow_hc and not rows.may_change_the_host(g):
        print("fg1: --allow-hc 1 is refused here: this harness makes a host change on a hosted runner only. A "
              f"rehearsal container may exercise the path when {rows._REHEARSAL_OPT_IN[0]} is "
              f"{rows._REHEARSAL_OPT_IN[1]!r} in the environment, which no workflow sets", file=sys.stderr)
        return 2
    t0 = time.time()
    print(f"FG-1 on {a.env}: {g.label}; stages {stages}; n-scale {a.n_scale}; jobs {a.jobs}; "
          f"host change allowed: {'HC-1, only if bubblewrap is absent' if g.allow_hc else 'none'}", flush=True)
    stopped, observed, crashed = None, None, False

    def after(s: dict, what: str) -> str | None:
        """Why the run stops after this row, or None. FAILS stops everywhere (§6, §9). A control that is not red (S-3)
        stops at once on E-R, where no correction is granted; on E-H and E-L the run goes on and the two-corrections
        rule is the operator's. S-7 (the shipped code cannot run through the shim) stops what follows Stage 3."""
        if s["word"] == rows.FAILS:
            return f"{what} FAILS: stop (FG-1 §6, §9)"
        if "S-3" in g.stops and a.env.startswith("E-R-"):
            return f"{what}: a negative control did not turn red; on E-R that is a stop at once (S-3)"
        if "S-7" in g.stops:
            return f"{what}: the shipped code did not run through the shim, or a verdict was SATISFIED only inside (S-7)"
        return None

    try:
        # Stage 0 always runs, whatever --stages says: the census names the environment, and FG-0.2 (with NO boundary)
        # decides which rows can say HOLDS at all, so it comes before every judged row
        c = rows.fg_0_1(g)["census"]
        observed = {"os": [x.split("=", 1)[1].strip('"') for x in c["os_release"].splitlines()
                           if x.startswith("PRETTY_NAME=")], "kernel": c["kernel"], "image": c["image"]}
        rows.fg_0_2(g)
        if 1 in stages and stopped is None:
            pre1 = rows.stage_1(g)
            if pre1["word"] in (rows.FAILS, rows.NOT_MEASURED) and not pre1["reduced_n_only"]:
                # a stop with its own reason (the security stop after HC-1) names it; otherwise Stage 1 did not hold
                stopped = pre1.get("stopped_because") or "Stage 1 did not hold: no later stage on this environment (FG-1 §6)"
            elif g.hc != "HC-0" and not a.continue_after_hc:
                g.stop("S-2")
                stopped = "S-2: a result under a host change, and the permission does not continue there"
        if 2 in stages and stopped is None:
            import product_rows
            for row in (rows.fg_2_1, rows.fg_2_2, product_rows.fg_2_3):
                stopped = after(row(g), row.__name__)
                if stopped:
                    break
        if 3 in stages and stopped is None:
            import product_rows
            for row in (product_rows.fg_3_1, product_rows.fg_3_2):
                stopped = after(row(g), row.__name__)
                if stopped:
                    break
        if 4 in stages and stopped is None:
            import stage4
            stage4.stand_in(g)      # the stand-in controls only; rows FG-4.1 to FG-4.3 need a real client and FG-D
    except BaseException as e:      # a crash is written down: a summary with fewer rows must not read like a full run
        stopped, crashed = f"HARNESS ERROR, the run did not reach its end: {type(e).__name__}: {str(e)[:300]}", True
        raise
    finally:
        # a judged row of a stage that was asked and never concluded — a stop came first, or the harness ended early —
        # is NOT MEASURED, and says so on a line of its own: its absence must not read like a row that was accounted for
        for st in stages:
            for row, premise in ROWS.get(st, ()):
                if not any(s["row"] == row and s["word"] != rows.RECORD for s in g.summary):
                    try:
                        g.conclude(row, premise, rows.NOT_MEASURED, f"not run: {stopped}",
                                   cause=(rows.NOT_PERFORMED if crashed else rows.NOT_RUN, str(stopped)))
                    except Exception:       # nothing here may hide the error that ended the run
                        pass
        rehearsal = g.label == rows.REHEARSAL
        summary = {"label": g.label, "status_of_every_word": rows.RAW,
                   "owner_adjudicated_gate_status": "NOT GIVEN BY THE HARNESS. The gate's result and each premise's word "
                                                    "(FG-1 §1) are adjudicated by the Owner from the rows below, their "
                                                    "causes and the attempt lines.",
                   "env": a.env, "environment_as_observed": observed, "observed_on_at_the_end": g.where,
                   "harness_commit": a.commit, "host_change_allowed": "HC-1" if g.allow_hc else None,
                   "host_change_class": g.hc, "host_change": g.hc1, "stages_asked": stages, "n_scale": a.n_scale,
                   "stopped": stopped, "stops": g.stops, "cannot_serve_as_controls": g.void,
                   "cannot_serve_as_controls_by_host_change_class": g.void_by_class,
                   "wall_seconds": round(time.time() - t0, 1), "rows": g.summary,
                   "stops_applied_by_the_operator_not_by_this_code":
                       ["S-9", "S-10", "S-11", "S-13 — except the one case this code applies it in: the HC-1 "
                        "installation left the host's security configuration not demonstrably unchanged"],
                   "security_stop_after_hc_1": bool((g.hc1 or {}).get("security_state_unchanged") is False),
                   "note": ("REHEARSAL: no word here is a measured prerequisite of any environment and none counts for "
                            "a premise. " if rehearsal else "A HOLDS is a measured prerequisite on one environment, not "
                            "product correctness. ") + "Nothing here supports PASS, COMMIT or VERIFIED. NOT MEASURED "
                           "supports no estimate and no date. A missing dependency, or a measurement the harness could "
                           "not perform, is not evidence that the boundary cannot be built: read each row's cause."}
        with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=1, ensure_ascii=False)
        g.results.close()
        print(f"[{a.env} | {g.label}] done in {summary['wall_seconds']} s; host change class {g.hc}; stopped: {stopped}; "
              f"stops: {g.stops}\n{rows.RAW}: each row above carries its cause; the Owner adjudicates the gate.",
              flush=True)
        seal(a.out)
    return 0


def seal(out: str) -> None:
    """What is kept of a run, and a sha256 list of it made where the run was made (FG-1 §7). The working directory —
    the fixture's run directory and the files of every red, unmeasured and control attempt — is packed into
    work.tar.gz: regular files, directories and links only, so that no socket or device is ever in what is uploaded."""
    work = os.path.join(out, "work")
    if os.path.isdir(work):
        with tarfile.open(os.path.join(out, "work.tar.gz"), "w:gz") as t:
            t.add(work, arcname="work", filter=lambda m: m if m.isreg() or m.isdir() or m.issym() else None)
    names = sorted(n for n in os.listdir(out) if os.path.isfile(os.path.join(out, n)) and n != "SHA256SUMS")
    names += sorted(os.path.join("scripts", n) for n in os.listdir(os.path.join(out, "scripts")))
    lines = []
    for n in names:
        with open(os.path.join(out, n), "rb") as f:
            lines.append(f"{hashlib.sha256(f.read()).hexdigest()}  {n}")
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    top = [x for x in lines if "scripts/" not in x]
    print("SHA256SUMS (also in the log, so that the log binds what was uploaded):\n" + "\n".join(top), flush=True)


if __name__ == "__main__":
    sys.exit(reaped(main))
