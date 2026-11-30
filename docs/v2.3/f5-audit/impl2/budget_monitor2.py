#!/usr/bin/env python3
"""Worker-hour budget enforcement for registry batch 2 (owner ruling 2026-11-30: at most 4.5 AGGREGATE worker-hours
for the ::RELEASES and ::_watch re-measurement, diagnostics included).

    budget_monitor2.py RUNNER_PID START_EPOCH SPENT_BEFORE_S NEWFILE_S_RELEASES NEWFILE_S_WATCH [TARGET,...] [MW]

Samples every 30 s from launch. worker-seconds = SPENT_BEFORE_S + integral of (runners on the host) dt. The runner is
stopped BEFORE the ceiling when the cumulative worker time reaches CAP - 120 s, or when, with at least 3 mutants
done, the projection exceeds CAP - 180 s. The projection is anchored at the last checkpoint (worker time then, plus
the estimated cost of every mutant not yet done), so an in-progress mutant does not inflate it; only the time by
which the current mutant overruns its own estimate is added. Reads the runner's log; never touches the worktree."""
import json, os, pathlib, signal, subprocess, sys, time
SC = pathlib.Path(__file__).resolve().parents[2]
IW, D = SC / "fsreck/measwt", pathlib.Path(__file__).resolve().parent   # the measurement clone (HEAD df4fde2c)
_TAG = __import__("os").environ.get("TAG", "remeasure2")
LOG, STATUS, SAMPLES, MANIFEST = (D / f"{_TAG}.log", D / f"{_TAG}.status.json", D / f"{_TAG}.samples.jsonl",
                                  D / f"{_TAG}.manifest.json")
RUNNER, START, SPENT, NEW_REL, NEW_WATCH = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
CAP_S, PRE_S, TAIL_S = 4.5 * 3600, 600.0, 120.0
TARGETS = {"aisef2/app/bundle_cli.py::RELEASES": NEW_REL, "aisef2/probe/process_effect.py::_watch": NEW_WATCH}
if len(sys.argv) > 6 and sys.argv[6]:   # this run measures only these targets
    TARGETS = {t: s for t, s in TARGETS.items() if t in sys.argv[6].split(",")}
if len(sys.argv) > 7:   # the measurement clone of this run
    IW = pathlib.Path(sys.argv[7])
sh = lambda *a: subprocess.run(a, capture_output=True, encoding="utf-8").stdout
row_s = lambda x: (x.get("seconds") or 0) + (x.get("overhead_s") or 0)
prior, newest = {}, {}
for e in json.loads(sh("git", "-C", str(IW), "show", "HEAD:closure-evidence/v2/v2.3/MUTATION.json"))["entries"]:
    if e.get("target") in TARGETS:
        newest[e["target"]] = e
ORDER_REL = __import__("os").environ.get("ORDER", "")
orders = json.loads((IW / ORDER_REL).read_text())["orders"] if ORDER_REL else {}
for t, e in newest.items():
    if t not in orders:   # declared order: the recorded rows are the estimate
        prior[t] = [(sum(row_s(x) for x in r["files"]), r["class"]) for r in e["results"]]   # in run order
        continue
    # an execution-order run: each mutant runs the ordered files up to its recorded killer: every file before it
    # PASSes (that file's mean recorded PASS row), the killer FAILs and is bracketed (control, control, rerun: its mean
    # FAIL / control rows); a recorded survivor PASSes every file (conservative). A file never seen passing: its slowest
    # recorded row. Means are by outcome: a fast FAIL row must never stand in for a PASS of the whole file.
    by = {}
    for r in e["results"]:
        for x in r["files"]:
            key = "control" if x.get("role") == "control" else x["outcome"]
            by.setdefault((x["file"], key), []).append(row_s(x))
    seq = orders[t]["files"]
    worst = {f: max([v for (g, _), vs in by.items() if g == f for v in vs] or [TARGETS[t]]) for f in seq}
    mean = lambda f, key: (lambda v: sum(v) / len(v) if v else worst[f])(by.get((f, key), []))  # noqa: B023 (called in this iteration only)
    # recorded survivors that a null-controlled diagnostic of the new kill file already killed (EXPECT: its report)
    expect = {}
    if __import__("os").environ.get("EXPECT"):
        rep = json.loads(pathlib.Path(__import__("os").environ["EXPECT"]).read_text())
        expect = {r["mutant"]: next(iter(rep["tests"])) for r in rep["rows"] if r["verdict"] == "KILLED"}
    rows = []
    for r in e["results"]:
        k = (r.get("killed_by") or {}).get("file") if r["class"] == "KILLED" else expect.get(r["mutant"])
        c = 0.0
        for f in seq:
            if f == k:
                c += 2 * mean(f, "FAIL") + 2 * mean(f, "control")
                break
            c += mean(f, "PASS")
        rows.append((c, r["class"]))
    prior[t] = rows


def alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False


def parse():
    """(finished targets, {target: [(mutant, observed row seconds, class)]}) — MUTANT lines belong to the target whose
    summary line follows them."""
    finished, per, cur, order = [], {}, [], []
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MUTANT "):
                try:
                    r = json.loads(line[7:]); cur.append((r["mutant"], sum(row_s(x) for x in r.get("files", [])), r.get("class")))
                except ValueError:
                    pass
            else:
                for t in TARGETS:
                    if line.startswith("AFFECTED ") and f" {t}: " in line and t not in order:
                        order.append(t)   # the runner takes targets in the order it lists them
                    if line.startswith(t + ": "):
                        finished.append(t); per[t] = cur; cur = []
    return finished, per, cur, order + [t for t in TARGETS if t not in order]


def est(t, i, ratio):
    s, cls = prior[t][i]
    return s * ratio + 2.0 + (TARGETS[t] * 4 if cls == "SURVIVED" else 0.0)


def project(now, worker_s, anchor):
    finished, per, cur, order = parse()
    left = [t for t in order if t not in finished]
    remaining, done, total, current_est = 0.0, sum(len(v) for v in per.values()) + len(cur), sum(len(v) for v in prior.values()), 0.0
    for i, t in enumerate(left):
        mine = cur if i == 0 else []   # the runner takes a target's mutants in the recorded order
        k = min(len(mine), len(prior[t]))
        obs, was = sum(s for _, s, _ in mine[:k]), sum(s for s, _ in prior[t][:k])
        ratio = obs / was if was > 60 else 1.0
        todo = list(range(k, len(prior[t])))
        if i == 0 and todo:
            current_est = est(t, todo[0], ratio)
        remaining += sum(est(t, m, ratio) for m in todo) + (PRE_S if not mine else 0.0)
    overrun = max(0.0, (now - anchor["wall"]) - current_est - (PRE_S if done == anchor["done0"] else 0.0))
    return {"done": done, "of": total, "finished_targets": finished, "remaining_s": round(remaining, 1),
            "projected_total_worker_s": round(anchor["worker_s"] + remaining + overrun + TAIL_S, 1)}, per, cur


worker_s, last = SPENT + (time.time() - START), time.time()
anchor = {"wall": START, "worker_s": SPENT, "done": -1, "done0": 0}
max_runners, verdict = 1, {}
while True:
    now = time.time(); dt = now - last; last = now
    runners = sh("pgrep", "-f", r"^\S*[Pp]ython\S* -P validation/v2/mutation\.py --run-affected").split()   # a runner, not a command line that mentions one
    if alive(RUNNER):
        worker_s += max(1, len(runners)) * dt
    max_runners = max(max_runners, len(runners))
    proj, per, cur = project(now, worker_s, anchor)
    if proj["done"] != anchor["done"]:   # a new checkpoint: re-anchor here
        anchor = {"wall": now, "worker_s": worker_s, "done": proj["done"], "done0": anchor["done0"]}
        proj, per, cur = project(now, worker_s, anchor)
    state = "RUNNING" if alive(RUNNER) else "RUNNER_EXITED"
    if alive(RUNNER) and (worker_s >= CAP_S - 120 or (proj["done"] >= 3 and proj["projected_total_worker_s"] > CAP_S - 180)):
        why = "cumulative worker time at the ceiling" if worker_s >= CAP_S - 120 else "projection exceeds the ceiling"
        os.kill(RUNNER, signal.SIGTERM); time.sleep(20)
        if alive(RUNNER): os.kill(RUNNER, signal.SIGKILL)
        verdict = {"stopped_by_monitor": why,
                   "additional_worker_s_needed": max(0.0, round(proj["projected_total_worker_s"] - CAP_S, 1))}
        state = "STOPPED_BUDGET"
    status = {"state": state, "at": time.strftime("%F %T"), "cap_worker_s": CAP_S, "spent_before_run_s": SPENT,
              "cumulative_worker_s": round(worker_s, 1), "cumulative_worker_h": round(worker_s / 3600, 3),
              "runners_now": len(runners), "max_runners_seen": max_runners, **proj, **verdict,
              "headroom_s": round(CAP_S - proj["projected_total_worker_s"], 1)}
    STATUS.write_text(json.dumps(status, indent=1) + "\n")
    with open(SAMPLES, "a") as f:
        f.write(json.dumps({k: status[k] for k in ("at", "cumulative_worker_s", "runners_now", "done", "projected_total_worker_s")}) + "\n")
    MANIFEST.write_text(json.dumps({"state": state, "note": "partial evidence only: a round-v2.3 entry exists only when the runner "
                                    "finishes a target", "finished_targets": proj["finished_targets"],
                                    "in_progress": [{"mutant": m, "row_s": round(s, 1), "class": c} for m, s, c in cur]}, indent=1) + "\n")
    if state != "RUNNING":
        break
    time.sleep(30)
print("MONITOR_END", state)
