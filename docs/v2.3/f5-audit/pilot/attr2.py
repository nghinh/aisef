#!/usr/bin/env python3
"""Attribution pass for the remaining P-A mutants (a0[1] RELEASES digest-emptied, a1[1] bundle.load L189):
same protocol as the mandatory RELEASES gate — regen-sha vs the pilot record, AST/unified diff vs the
generator's null render, then killer modules on null-only and mutant-only trees. Own clone (attrwt2);
never touches running pilot trees."""
import ast, difflib, hashlib, importlib.util, json, os, pathlib, re, shutil, subprocess, tempfile
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"; BASE = "2682d1ba"
MAIN = "/Users/nghinh/Downloads/projects/ai-sdlc"
W = FS/"attrwt2"
GP = (SC/"guarded_path.txt").read_text().strip()
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
GITID = ["-c", "user.name=f5-attr", "-c", "user.email=f5@attr.local"]
FAILPAT = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)")

def sh(*a, **kw): return subprocess.run(a, capture_output=True, encoding="utf-8", **kw)
def sha(s): return hashlib.sha256(s.encode()).hexdigest()

def ast_const_diff(a_src, b_src):
    na, nb = list(ast.walk(ast.parse(a_src))), list(ast.walk(ast.parse(b_src)))
    if len(na) != len(nb):
        return [{"shape": f"node-count {len(na)} vs {len(nb)} (structural mutation, see unified diff)"}]
    out = []
    for x, y in zip(na, nb, strict=False):
        if type(x) is not type(y):
            out.append({"type": f"{type(x).__name__} vs {type(y).__name__}", "line": getattr(x, "lineno", None)})
        elif isinstance(x, ast.Constant) and x.value != y.value:
            out.append({"const": [repr(x.value)[:90], repr(y.value)[:90]], "null_line": x.lineno})
    return out

def run_modules(mods, tag):
    out = []
    for mod in mods:
        base = pathlib.Path(mod).name
        run = tempfile.mkdtemp(prefix="env.", dir=str(FS))
        for d in ("home", "tmp"): os.makedirs(f"{run}/{d}", exist_ok=True)
        env = {"PATH": f"{FS}/venv/bin:{GP}", "LANG": "en_US.UTF-8",
               "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", ""),
               "HOME": f"{run}/home", "TMPDIR": f"{run}/tmp",
               **{k: f"{run}/tmp" for k in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}}
        r = subprocess.run(["python", "-P", "validation/v2/owned_run.py", "--",
                            "python", "-m", "unittest", "discover", "-s", "tests", "-p", base, "-q"],
                           cwd=str(W), env=env, capture_output=True, encoding="utf-8", timeout=2400)
        shutil.rmtree(run, ignore_errors=True)
        txt = r.stdout + r.stderr
        fails = re.findall(r"^(?:FAIL|ERROR): (\S+) \(([^)]+)\)", txt, re.M)
        ran = re.search(r"^Ran (\d+) tests?", txt, re.M)
        out.append({"module": mod, "rc": r.returncode, "ran": int(ran.group(1)) if ran else None,
                    "n_fail": len(fails), "fail_ids": sorted({f"{c}.{t}" for t, c in fails})[:8]})
        print(f"  {tag} {mod}: rc={r.returncode} ran={out[-1]['ran']} fails={len(fails)}", flush=True)
    return out

def set_state(rel, content, label):
    sh("git", "-C", str(W), "checkout", "-qf", BASE)
    sh("git", "-C", str(W), "clean", "-qfd")
    (W/rel).write_text(content, encoding="utf-8")
    r = sh("git", "-C", str(W), *GITID, "commit", "-aqm", f"ATTRIBUTION EXPERIMENT (throwaway, never push): {label}")
    assert r.returncode == 0, r.stderr

if W.exists(): shutil.rmtree(W)
subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", MAIN, str(W)], check=True)
subprocess.run(["git", "-C", str(W), "checkout", "-q", BASE], check=True)

ITEMS = [("a0", 1), ("a1", 1)]
report = []
for w, i in ITEMS:
    rec0 = json.loads((FS/f"pilot_results_{w}.json").read_text())[i]
    rel, func = rec0["target"].split("::")
    desc = rec0["desc"]
    src = sh("git", "-C", str(IW), "show", f"{BASE}:{rel}").stdout
    gen = {d: s for d, s in mu.mutants(src, func, mu._enum_members(src, IW))}
    mut, null = gen.get(desc), mu.null_mutant(src, func)
    red = sorted({f"{m.group(3)}.{m.group(2)}" for m in map(FAILPAT.match,
                  (FS/f"pilot_{w}_{i}.log").read_text(encoding="utf-8", errors="replace").splitlines()) if m})
    mods = set()
    for k in red:
        parts = k.split(".")
        for j in range(len(parts), 0, -1):
            if (IW/"tests"/("/".join(parts[:j]) + ".py")).exists():
                mods.add("/".join(parts[:j]) + ".py"); break
    ud = list(difflib.unified_diff(null.splitlines(), mut.splitlines(), "null", "mutant", lineterm="", n=1)) if mut else []
    rec = {"target": rec0["target"], "desc": desc,
           "regen_sha256": sha(mut) if mut else None,
           "recorded_sha256": rec0["integrity"]["mutated_source_sha256"],
           "generator_exact": bool(mut) and sha(mut) == rec0["integrity"]["mutated_source_sha256"],
           "base_vs_null_ast_identical": ast.dump(ast.parse(src)) == ast.dump(ast.parse(null)),
           "null_vs_mutant_ast_diff": ast_const_diff(null, mut) if mut else None,
           "null_vs_mutant_changed_lines": sum(1 for l in ud if l[:1] in "+-" and l[:3] not in ("+++", "---")),
           "null_vs_mutant_unified_diff_head": [l[:400] for l in ud[:8]],
           "full_killer_count": len(red), "full_killers": red, "killer_modules": sorted(mods)}
    set_state(rel, null, f"{rec0['target']} NULL canonical render")
    rec["null_runs"] = run_modules(sorted(mods), f"NULL {func}")
    set_state(rel, mut, f"{rec0['target']} mutant | {desc}")
    rec["mutant_runs"] = run_modules(sorted(mods), f"MUT {func}")
    nf = {r["module"]: r["n_fail"] for r in rec["null_runs"]}
    mf = {r["module"]: r["n_fail"] for r in rec["mutant_runs"]}
    rec["classification"] = {
        m: ("REWRITE_CONFOUNDED (fails on null render alone)" if nf[m] else
            "MUTATION_ATTRIBUTED (green on null, red on mutant)" if mf[m] else
            "NOT_REPRODUCED_IN_ISOLATION") for m in nf}
    report.append(rec)
    (FS/"attr2_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")

sh("git", "-C", str(W), "checkout", "-qf", BASE)
print(json.dumps([{"target": r["target"], "desc": r["desc"], "generator_exact": r["generator_exact"],
                   "ast_diff": r["null_vs_mutant_ast_diff"], "classification": r["classification"]}
                  for r in report], indent=1, ensure_ascii=False))
print("ATTR2_DONE")
