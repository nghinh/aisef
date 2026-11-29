#!/usr/bin/env python3
"""Attribution phase D (owner mandatory gate, point 5): for each P-A target, run every killer MODULE on
(a) a tree whose only change is the generator's UNMUTATED canonical render (null_mutant) — a module that
fails here is killed by the rewrite itself (byte/digest pin), so it cannot attribute a kill to the mutation;
(b) the mutant tree in isolation — a module that passes on (a) and fails on (b) attributes the kill to the
single-constant mutation and nothing else. Cheap targeted runs, NOT a full suite. Own clone; never touches
the running pilot trees."""
import hashlib, importlib.util, json, os, pathlib, re, shutil, subprocess, tempfile, time
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"; BASE = "2682d1ba"
MAIN = "/Users/nghinh/Downloads/projects/ai-sdlc"
W = FS/"attrwt"
GP = (SC/"guarded_path.txt").read_text().strip()
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
GITID = ["-c", "user.name=f5-attr", "-c", "user.email=f5@attr.local"]

def sh(*a, **kw): return subprocess.run(a, capture_output=True, encoding="utf-8", **kw)

def run_modules(mods, tag):
    out = []
    for mod in mods:
        base = pathlib.Path(mod).name
        dupes = [str(p.relative_to(W/"tests")) for p in (W/"tests").rglob(base)]
        run = tempfile.mkdtemp(prefix="env.", dir=str(FS))
        for d in ("home", "tmp"): os.makedirs(f"{run}/{d}", exist_ok=True)
        env = {"PATH": f"{FS}/venv/bin:{GP}", "LANG": "en_US.UTF-8",
               "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", ""),
               "HOME": f"{run}/home", "TMPDIR": f"{run}/tmp",
               **{k: f"{run}/tmp" for k in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}}
        t0 = time.monotonic()
        r = subprocess.run(["python", "-P", "validation/v2/owned_run.py", "--",
                            "python", "-m", "unittest", "discover", "-s", "tests", "-p", base, "-q"],
                           cwd=str(W), env=env, capture_output=True, encoding="utf-8", timeout=2400)
        shutil.rmtree(run, ignore_errors=True)
        txt = r.stdout + r.stderr
        ran = re.search(r"^Ran (\d+) tests?", txt, re.M)
        fails = re.findall(r"^(?:FAIL|ERROR): (\S+) \(([^)]+)\)", txt, re.M)
        out.append({"module": mod, "pattern_dupes": dupes, "rc": r.returncode,
                    "ran": int(ran.group(1)) if ran else None, "n_fail": len(fails),
                    "fail_ids": [f"{c}.{t}" for t, c in fails][:6],
                    "wall_s": round(time.monotonic() - t0, 1)})
        print(f"  {tag} {mod}: rc={r.returncode} ran={out[-1]['ran']} fails={len(fails)}", flush=True)
    return out

def set_state(rel, content, label):
    sh("git", "-C", str(W), "checkout", "-qf", BASE)
    sh("git", "-C", str(W), "clean", "-qfd")
    (W/rel).write_text(content, encoding="utf-8")
    r = sh("git", "-C", str(W), *GITID, "commit", "-aqm", f"ATTRIBUTION EXPERIMENT (throwaway, never push): {label}")
    assert r.returncode == 0, r.stderr
    return {"head": sh("git", "-C", str(W), "rev-parse", "HEAD").stdout.strip(),
            "file_sha256": hashlib.sha256(content.encode()).hexdigest()}

if W.exists(): shutil.rmtree(W)
subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", MAIN, str(W)], check=True)
subprocess.run(["git", "-C", str(W), "checkout", "-q", BASE], check=True)

attr = json.loads((FS/"attr_struct.json").read_text())["audits"]
report = []
for a in attr:
    rel, func = a["target"].split("::")
    desc, mods = a["desc"], a["killer_modules"]
    src = sh("git", "-C", str(IW), "show", f"{BASE}:{rel}").stdout
    gen = {d: s for d, s in mu.mutants(src, func, mu._enum_members(src, IW))}
    null, mut = mu.null_mutant(src, func), gen[desc]
    rec = {"target": a["target"], "desc": desc}
    rec["null_state"] = set_state(rel, null, f"{a['target']} NULL canonical render")
    rec["null_runs"] = run_modules(mods, f"NULL {func}")
    rec["mutant_state"] = set_state(rel, mut, f"{a['target']} mutant | {desc}")
    rec["mutant_runs"] = run_modules(mods, f"MUT {func}")
    nf = {r["module"]: r["n_fail"] for r in rec["null_runs"]}
    mf = {r["module"]: r["n_fail"] for r in rec["mutant_runs"]}
    rec["classification"] = {
        m: ("REWRITE_CONFOUNDED (fails on null render alone)" if nf[m] else
            "MUTATION_ATTRIBUTED (green on null, red on mutant)" if mf[m] else
            "NOT_REPRODUCED_IN_ISOLATION") for m in nf}
    report.append(rec)
    (FS/"attr_null_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")

sh("git", "-C", str(W), "checkout", "-qf", BASE)
print(json.dumps([{**{"target": r["target"]}, "classification": r["classification"]} for r in report], indent=1))
print("ATTR_NULL_DONE")
