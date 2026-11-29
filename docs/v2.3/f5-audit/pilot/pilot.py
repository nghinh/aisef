#!/usr/bin/env python3
"""Full-suite re-check pilot (owner ruling 2026-11-29 §1/§6). Per mutant: a fresh shared-object git clone
checked out at BASE, the generator's exact mutated source written AND COMMITTED (live == HEAD, so
cleanliness/record-currency legs judge a self-consistent tree instead of manufacturing dirtiness kills),
the CI-exact hermetic suite (owned_run wrapper, `-s tests -q`, cryptography venv), verdict = failure-set
diff vs the validated baseline3. Killers preserved verbatim for behavioral-vs-byte-pin classification."""
import importlib.util, json, pathlib, re, shutil, subprocess, sys, tempfile, time, os
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"; BASE = "2682d1ba"
MAIN = "/Users/nghinh/Downloads/projects/ai-sdlc"
WORKER = sys.argv[1]
QUEUE = json.loads((FS/f"pilot_queue_{WORKER}.json").read_text())
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
GP = (FS.parent/"guarded_path.txt").read_text().strip()
FAILPAT = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)")

def red_set(log):
    out = set()
    for ln in pathlib.Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
        m = FAILPAT.match(ln)
        if m: out.add(f"{m.group(3)}.{m.group(2)}")
    return out

BASELINE_RED = red_set(FS/"baseline3.log")

def run_suite(tree, log):
    run = tempfile.mkdtemp(prefix="env.", dir=str(FS))
    for d in ("home", "tmp"): os.makedirs(f"{run}/{d}", exist_ok=True)
    env = {"PATH": f"{FS}/venv/bin:{GP}", "LANG": os.environ.get("LANG", "en_US.UTF-8"),
           "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", ""),
           "HOME": f"{run}/home", "TMPDIR": f"{run}/tmp",
           **{k: f"{run}/tmp" for k in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}}
    t0 = time.monotonic()
    with open(log, "w") as f:
        rc = subprocess.run(["python", "-P", "validation/v2/owned_run.py", "--",
                             "python", "-m", "unittest", "discover", "-s", "tests", "-q"],
                            cwd=str(tree), env=env, stdout=f, stderr=subprocess.STDOUT, timeout=10800).returncode
    shutil.rmtree(run, ignore_errors=True)
    return rc, time.monotonic() - t0

def avail_g():
    s = os.statvfs("/"); return s.f_bavail * s.f_frsize / 2**30

def fresh_tree(tree):
    if tree.exists(): shutil.rmtree(tree)
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", MAIN, str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "checkout", "-q", BASE], check=True)

results = []
def save():
    (FS/f"pilot_results_{WORKER}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n")

for n, item in enumerate(QUEUE):
    t, desc = item["target"], item["desc"]
    if avail_g() < 18:
        results.append({**item, "verdict": "NOT_RUN", "why": "disk floor (18G)"}); save(); continue
    rel, func = t.split("::")
    src = subprocess.run(["git", "-C", str(IW), "show", f"{BASE}:{rel}"], capture_output=True, encoding="utf-8").stdout
    gen = {d: s for d, s in mu.mutants(src, func, mu._enum_members(src, IW))}
    if desc not in gen:
        results.append({**item, "verdict": "INVALID", "why": "generator no longer yields this mutant"}); save(); continue
    tree = FS/f"ptree_{WORKER}"
    fresh_tree(tree)
    (tree/rel).write_text(gen[desc], encoding="utf-8")
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=f5-recheck", "-c", "user.email=f5@recheck.local",
                    "commit", "-aqm", f"pilot mutant: {t} | {desc}"], check=True)
    # --- synthetic-commit integrity safeguards (owner review 2026-11-29 §2) ---
    import hashlib
    base_full = subprocess.run(["git", "-C", str(tree), "rev-parse", f"{BASE}^{{commit}}"],
                               capture_output=True, encoding="utf-8").stdout.strip()
    mut_commit = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"],
                                capture_output=True, encoding="utf-8").stdout.strip()
    changed = subprocess.run(["git", "-C", str(tree), "diff", "--name-only", "HEAD~1..HEAD"],
                             capture_output=True, encoding="utf-8").stdout.split()
    dirty = subprocess.run(["git", "-C", str(tree), "status", "--porcelain"],
                           capture_output=True, encoding="utf-8").stdout.strip()
    parent_ok = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD~1"],
                               capture_output=True, encoding="utf-8").stdout.strip() == base_full
    patch = subprocess.run(["git", "-C", str(tree), "show", "--format=format:", "HEAD"],
                           capture_output=True, encoding="utf-8").stdout
    pdir = SC/"f5_audit/pilot_patches"; pdir.mkdir(exist_ok=True)
    pfile = pdir/f"{WORKER}_{n}.patch"; pfile.write_text(patch, encoding="utf-8")
    integrity = {"base_commit": base_full, "mutant_commit": mut_commit, "changed_files": changed,
                 "parent_is_base": parent_ok, "worktree_clean": dirty == "",
                 "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
                 "mutated_source_sha256": hashlib.sha256(gen[desc].encode()).hexdigest()}
    if changed != [rel] or not parent_ok or dirty:
        results.append({**item, "verdict": "INVALID", "why": "synthetic-commit integrity violation",
                        "integrity": integrity})
        save(); shutil.rmtree(tree, ignore_errors=True); continue
    log = FS/f"pilot_{WORKER}_{n}.log"
    try:
        rc, wall = run_suite(tree, log)
    except subprocess.TimeoutExpired:
        results.append({**item, "verdict": "INVALID", "why": "suite timeout 3h", "log": str(log)})
        save(); shutil.rmtree(tree, ignore_errors=True); continue
    red = red_set(log)
    new = sorted(red - BASELINE_RED)
    missing = sorted(BASELINE_RED - red)   # baseline-red tests that did not fail here (env flakiness indicator)
    tail = pathlib.Path(log).read_text(encoding="utf-8", errors="replace").splitlines()[-2:]
    if new:
        v = {"verdict": "KILLED_BY_SUITE", "killers": new[:15], "n_new_failures": len(new)}
    elif rc == 0 or red <= BASELINE_RED:
        v = {"verdict": "SURVIVED_FULL_SUITE", "n_failures": len(red)}
    else:
        v = {"verdict": "INVALID", "why": f"rc={rc} with no classified failure delta"}
    results.append({**item, **v, "integrity": integrity, "baseline_red_not_reproduced": missing[:8],
                    "wall_s": round(wall, 1), "suite_tail": tail, "log": str(log)})
    save()
    shutil.rmtree(tree, ignore_errors=True)
save()
print(f"PILOT_WORKER_{WORKER}_DONE {len(results)} mutants")
