#!/usr/bin/env python3
"""Waiver diagnostic (NOT a round-v2.3 observation, never written to the record): do the two waived readers of
`bundle_cli.RELEASES` (A03, T03b — declared for ::migrate) kill any of the 26 campaign survivors of ::RELEASES?
Own shared clone of the measurement commit; null-render control around every failure (null PASS, mutant FAIL,
null PASS, mutant FAIL) so a rewrite-sensitive failure is never counted. Its wall time is charged to the 4 wh cap."""
import hashlib, importlib.util, json, os, pathlib, re, shutil, subprocess, tempfile, time
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW, FS = SC/"wt/integ-pe8-batch1", SC/"fsreck"
W, D = FS/"diagwt", FS/"impl"
REL, FUNC = "aisef2/app/bundle_cli.py", "RELEASES"
FILES = ["tests/v2/test_v21_kills3_A03.py", "tests/v2/test_v21_kills3_T03b.py"]
GP = (SC/"guarded_path.txt").read_text().strip()
FAILPAT = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)", re.M)
t_start = time.time()
sh = lambda *a, **k: subprocess.run(a, capture_output=True, encoding="utf-8", **k)
head = sh("git", "-C", str(IW), "rev-parse", "HEAD").stdout.strip()
if W.exists(): shutil.rmtree(W)
assert sh("git", "clone", "-q", "--shared", str(IW), str(W)).returncode == 0
assert sh("git", "-C", str(W), "rev-parse", "HEAD").stdout.strip() == head
spec = importlib.util.spec_from_file_location("mu_diag", str(W/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
orig = (W/REL).read_text(encoding="utf-8")
found = dict(mu.mutants(orig, FUNC, mu._enum_members(orig, W)))
null = mu.null_mutant(orig, FUNC)
dig = {m["desc"]: m["sha256"] for m in json.load(open(D/"mutant_digests.json"))["mutants"]}
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
assert all(sha(found[d]) == dig[d] for d in dig) and len(found) == len(dig) == 92, "mutants differ from the measured identities"
ents = json.loads((IW/mu.V23_REL).read_text(encoding="utf-8"))["entries"]
mine = [e for e in ents if e.get("target") == f"{REL}::{FUNC}"]
old, new = mine[-2], mine[-1]
newc = {r["mutant"]: r["class"] for r in new["results"]}
subjects = [r["mutant"] for r in old["results"] if r["class"] == "SURVIVED"]   # the 26 campaign survivors

def run(src, f):
    (W/REL).write_text(src, encoding="utf-8")
    r = pathlib.Path(tempfile.mkdtemp(prefix="env.", dir=FS)); (r/"home").mkdir(); (r/"tmp").mkdir()
    env = {"PATH": f"{FS}/venv/bin:{GP}", "LANG": "en_US.UTF-8", "USER": os.environ["USER"], "LOGNAME": os.environ["USER"],
           "HOME": str(r/"home"), "TMPDIR": str(r/"tmp"), "PYTHONDONTWRITEBYTECODE": "1",
           **{k: str(r/"tmp") for k in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}}
    t = time.time()
    p = sh("python", "-P", "validation/v2/owned_run.py", "--", "python", "-m", "unittest", "discover", "-s", "tests",
           "-p", pathlib.Path(f).name, "-v", cwd=str(W), env=env)
    shutil.rmtree(r, ignore_errors=True)
    out = p.stdout + p.stderr
    ran = re.search(r"^Ran (\d+) tests?", out, re.M)
    return {"rc": p.returncode, "outcome": "PASS" if p.returncode == 0 else "FAIL", "ran": int(ran.group(1)) if ran else None,
            "first": (lambda m: f"{m.group(1)}: {m.group(2)} ({m.group(3)})" if m else None)(FAILPAT.search(out)),
            "seconds": round(time.time() - t, 2)}

t0 = {f: run(null, f) for f in FILES}
assert all(v["outcome"] == "PASS" and v["ran"] for v in t0.values()), f"null render is not green: {t0}"
rows = []
for d in subjects:
    row = {"mutant": d, "sha256": dig[d], "class_in_new_entry": newc[d], "files": {}}
    for f in FILES:
        a = run(found[d], f)
        if a["outcome"] == "FAIL":
            c1, c2, b = run(null, f), run(null, f), run(found[d], f)
            a["bracket"] = [c1["outcome"], c2["outcome"], b["outcome"]]
            a["verdict"] = ("MUTATION_ATTRIBUTED_KILL" if a["bracket"] == ["PASS", "PASS", "FAIL"] and b["first"] == a["first"]
                            else "NOT_ATTRIBUTED")
        else:
            a["verdict"] = "SURVIVES"
        row["files"][f] = a
    rows.append(row)
    print(d[:60], {f.split("_")[-1]: v["verdict"] for f, v in row["files"].items()}, flush=True)
(W/REL).write_text(orig, encoding="utf-8")
assert sh("git", "-C", str(W), "status", "--porcelain").stdout.strip() == "", "diagnostic clone left dirty"
kills = lambda f, cls: [r["mutant"] for r in rows if r["class_in_new_entry"] == cls and r["files"][f]["verdict"] == "MUTATION_ATTRIBUTED_KILL"]
rep = {"what": "diagnostic only — not record evidence, no registry change", "head": head, "files": FILES, "t0_null": t0,
       "subjects": len(rows),
       "kills_among_18_still_surviving": {f: kills(f, "SURVIVED") for f in FILES},
       "kills_among_8_now_killed_by_pe8_cr8": {f: kills(f, "KILLED") for f in FILES},
       "not_attributed": [r["mutant"] for r in rows if any(v["verdict"] == "NOT_ATTRIBUTED" for v in r["files"].values())],
       "wall_s": round(time.time() - t_start, 1), "rows": rows}
(D/"waiver_diag_report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
shutil.rmtree(W)
print(json.dumps({k: v for k, v in rep.items() if k != "rows"}, indent=1, ensure_ascii=False))
