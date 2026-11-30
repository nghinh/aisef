#!/usr/bin/env python3
"""Worker-hour budget enforcement for the RELEASES remeasurement (owner directive 2026-11-30: the ceiling is 4
AGGREGATE worker-hours, not wall-clock). Every 30 s: counts the mutation runners on the host and the live processes
under this runner, integrates worker-seconds (runners x elapsed), projects the remaining worker time from the
throughput measured so far, and persists the partial results as a manifest. If the projection says the run cannot
finish inside the ceiling, or the cumulative worker time reaches it, the runner is stopped BEFORE the ceiling and
the additional budget needed is written down. Reads the runner's log only; never touches the worktree."""
import json, os, pathlib, signal, subprocess, time
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; D = SC/"fsreck/impl"
LOG, STATUS, MANIFEST, SAMPLES = D/"remeasure.log", D/"budget_status.json", D/"partial_manifest.json", D/"budget_samples.jsonl"
T = "aisef2/app/bundle_cli.py::RELEASES"
START, RUNNER, CAP_S = 1795997511, 62549, 4 * 3600
STOP_MARGIN_S, TAIL_S, NEWFILE = 180, 240, "tests/v2/test_pe8_cr8_compat.py"
CONFIRMED = ("L132 string '2.2.0' emptied",
             "L132 string 'f31a4602a61d412d834890f46dcc9ca4d0ce240a106a4772dc9a1e8e7fb8ea76' emptied")

def sh(*a): return subprocess.run(a, capture_output=True, encoding="utf-8").stdout
def alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False

camp = [e for e in json.loads(sh("git", "-C", str(IW), "show", "HEAD:closure-evidence/v2/v2.3/MUTATION.json"))["entries"]
        if e.get("target") == T][-1]
digests = {m["desc"]: m["sha256"] for m in json.load(open(D/"mutant_digests.json"))["mutants"]}
order = [r["mutant"] for r in camp["results"]]
row_s = lambda x: (x.get("seconds") or 0) + (x.get("overhead_s") or 0)
camp_rows = {r["mutant"]: r for r in camp["results"]}
camp_mean = {}
for r in camp["results"]:
    for x in r["files"]:
        camp_mean.setdefault(x["file"], []).append(x.get("seconds") or 0)
camp_mean = {f: sum(v) / len(v) for f, v in camp_mean.items()}

def tree(pid):
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        for c in sh("pgrep", "-P", str(p)).split():
            out.append(int(c)); todo.append(int(c))
    return out

def checkpoints():
    done = []
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MUTANT "):
                try: done.append(json.loads(line[7:]))
                except ValueError: pass
    return done

def project(done, elapsed, first_cp_wall):
    obs = {}
    for r in done:
        for x in r.get("files", []):
            obs.setdefault(x["file"], []).append(x.get("seconds") or 0)
    ratio = {f: (sum(v) / len(v)) / camp_mean[f] for f, v in obs.items() if camp_mean.get(f)}
    new_s = (sum(obs[NEWFILE]) / len(obs[NEWFILE])) if obs.get(NEWFILE) else 5.0
    k = len(done)
    measured = sum(row_s(x) for r in done for x in r.get("files", []))
    gap = max(0.0, ((time.time() - first_cp_wall) - sum(row_s(x) for r in done[1:] for x in r.get("files", []))) / max(1, k - 1)) \
        if first_cp_wall and k > 1 else 2.0
    remaining = 0.0
    for d in order[k:]:
        c = camp_rows[d]
        remaining += sum((x.get("seconds") or 0) * ratio.get(x["file"], 1.0) + (x.get("overhead_s") or 0) for x in c["files"]) + gap
        if c["class"] == "SURVIVED":
            remaining += new_s * (4 if d in CONFIRMED else 1)   # the 7th file; a kill there adds its bracket
    return {"done": k, "of": len(order), "measured_row_s": round(measured, 1), "per_mutant_gap_s": round(gap, 2),
            "file_ratio_vs_campaign": {f.split("/")[-1]: round(v, 3) for f, v in sorted(ratio.items())},
            "files_not_yet_observed": sorted(f.split("/")[-1] for f in camp_mean if f not in ratio),
            "remaining_s": round(remaining, 1), "tail_s": TAIL_S,
            "projected_total_worker_s": round(elapsed + remaining + TAIL_S, 1)}

def manifest(done, state):
    doc = {"target": T, "state": state, "head": sh("git", "-C", str(IW), "rev-parse", "HEAD").strip(),
           "note": "partial evidence only: a round-v2.3 entry exists only when the runner finishes the target; the "
                   "engine cannot resume inside a target, so completing it needs one full target run",
           "completed": [{"index": i, "mutant": r["mutant"], "sha256": digests.get(r["mutant"]), "class": r.get("class"),
                          "killed_by": (r.get("killed_by") or {}).get("file"),
                          "rows": [[x.get("role"), x["file"], x["outcome"], x.get("seconds")] for x in r.get("files", [])]}
                         for i, r in enumerate(done)],
           "not_measured": [{"index": i, "mutant": d, "sha256": digests.get(d)} for i, d in enumerate(order) if i >= len(done)]}
    MANIFEST.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")

def stop(reason, proj):
    try: os.kill(RUNNER, signal.SIGTERM)
    except OSError: pass
    time.sleep(20)
    try: os.kill(RUNNER, signal.SIGKILL)
    except OSError: pass
    for p in sh("pgrep", "-f", "aisef-mut-").split():
        try: os.kill(int(p), signal.SIGTERM)
        except OSError: pass
    return {"stopped_by_monitor": reason,
            "additional_worker_s_needed_to_finish_this_run": max(0.0, round(proj["projected_total_worker_s"] - CAP_S, 1))}

worker_s = float(time.time() - START)   # one runner verified for the whole interval before this monitor started
extra_s = 0.0
last, first_cp_wall, max_runners, max_procs, cpu_s, verdict = time.time(), None, 1, 0, 0.0, {}
while True:
    now = time.time(); dt = now - last; last = now
    runners = [p for p in sh("pgrep", "-f", "mutation.py --run-affected").split()]
    kids = tree(RUNNER) if alive(RUNNER) else []
    ps = sh("ps", "-o", "pid=,stat=,%cpu=", "-p", ",".join(map(str, [RUNNER, *kids]))) if alive(RUNNER) else ""
    live = [l.split() for l in ps.splitlines() if l.split() and "Z" not in l.split()[1]]
    cpu = sum(float(l[2]) for l in live)
    if alive(RUNNER):
        extra_s += max(0, len(runners) - 1) * dt   # a second runner would add its own worker time
        worker_s = float(now - START) + extra_s   # this runner's whole runtime (classification included) + any other's
    cpu_s += cpu / 100.0 * dt
    max_runners, max_procs = max(max_runners, len(runners)), max(max_procs, len(live))
    done = checkpoints()
    if done and first_cp_wall is None: first_cp_wall = now
    proj = project(done, worker_s, first_cp_wall)
    state = "RUNNING" if alive(RUNNER) else "RUNNER_EXITED"
    if alive(RUNNER) and (worker_s >= CAP_S - 90 or (proj["done"] >= 3 and proj["projected_total_worker_s"] > CAP_S - STOP_MARGIN_S)):
        verdict = stop("cumulative worker time at the ceiling" if worker_s >= CAP_S - 90
                       else "projection exceeds the ceiling", proj)
        state = "STOPPED_BUDGET"
    status = {"state": state, "at": time.strftime("%F %T"), "cap_worker_s": CAP_S,
              "cumulative_worker_s": round(worker_s, 1), "cumulative_worker_h": round(worker_s / 3600, 3),
              "runners_now": len(runners), "max_runners_seen": max_runners, "live_procs_in_tree_now": len(live),
              "max_live_procs_in_tree": max_procs, "tree_cpu_pct_now": round(cpu, 1),
              "integrated_tree_cpu_s_since_monitor_start": round(cpu_s, 1), **proj, **verdict,
              "projected_total_worker_h": round(proj["projected_total_worker_s"] / 3600, 3),
              "headroom_s": round(CAP_S - proj["projected_total_worker_s"], 1)}
    STATUS.write_text(json.dumps(status, indent=1) + "\n")
    with open(SAMPLES, "a") as f:
        f.write(json.dumps({k: status[k] for k in ("at", "cumulative_worker_s", "runners_now", "live_procs_in_tree_now",
                                                   "tree_cpu_pct_now", "done", "projected_total_worker_s")}) + "\n")
    manifest(done, state)
    if state != "RUNNING":
        break
    time.sleep(30)
print("MONITOR_END", state)
