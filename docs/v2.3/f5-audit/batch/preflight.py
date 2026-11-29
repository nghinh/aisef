#!/usr/bin/env python3
"""Owner ruling 2026-11-30 §2/§5/§6: registry-batch PREFLIGHT in a disposable worktree (prefwt).
Never merged, committed only inside the throwaway clone, never pushed.

Measures, before vs after the ONE-line V23_KILL_APPEND addition for bundle_cli.py::RELEASES:
  1. _v23_kills sweep over every registry target  -> expected delta: exactly RELEASES +pe8_cr8
  2. v23_admissible + target_problems sweep over all 180 committed round entries -> expected: identical
     (proves the edit invalidates no existing entry, preserves fail-closed, suppresses nothing)
  3. v23_newest before/after -> identical
  4. --affected at integ HEAD d17a901f (unsaturated control) before and after -> the §5 minimum
     controlled experiment
  5. Targeted regression probes on the edited tree: execution_order_rule2, no_dual_authority,
     pe8_cr8_compat, v21_migrate_semantics
"""
import difflib, hashlib, importlib.util, json, os, pathlib, re, shutil, subprocess, tempfile, time
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"
HEADC = "d17a901f"
W = FS/"prefwt"
GP = (SC/"guarded_path.txt").read_text().strip()
GITID = ["-c", "user.name=f5-preflight", "-c", "user.email=f5@preflight.local"]
NEWLINE = '    "aisef2/app/bundle_cli.py::RELEASES": ["tests/v2/test_pe8_cr8_compat.py"],\n'
ANCHOR = '    "aisef2/app/run.py::execute": ["tests/v2/test_v23_story_lifecycle.py"],\n'

def sh(*a, **kw): return subprocess.run(a, capture_output=True, encoding="utf-8", **kw)

def load_mu(tag):
    spec = importlib.util.spec_from_file_location(tag, str(W/"validation/v2/mutation.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def sweeps(mu):
    kills = {t: mu._v23_kills(t) for t in sorted(set(mu.TARGETS) | set(mu.V23_NEW_TARGETS))}
    ents = json.loads((W/mu.V23_REL).read_text(encoding="utf-8"))["entries"]
    adm = {f"{e.get('target')}#{i}": mu.v23_admissible(e, W) for i, e in enumerate(ents)}
    probs = {f"{e.get('target')}#{i}": mu.target_problems(e, W) for i, e in enumerate(ents)}
    newest, pre = mu.v23_newest(W)
    return {"kills": kills, "adm": adm, "probs": probs,
            "newest_keys": sorted(k for k in newest if k),
            "newest_errors": sorted(f"{k}: {v['error']}" for k, v in newest.items() if isinstance(v, dict) and v.get("error")),
            "prefix_problems": pre, "n_entries": len(ents)}

def affected(tag):
    t0 = time.monotonic()
    env = {"PATH": f"{FS}/venv/bin:{GP}", "HOME": "/tmp", "LANG": "en_US.UTF-8", "TMPDIR": "/tmp"}
    r = subprocess.run(["python3", "-P", "validation/v2/mutation.py", "--affected"],
                       cwd=str(W), env=env, capture_output=True, encoding="utf-8", timeout=5400)
    out = r.stdout + r.stderr
    (FS/f"pref_{tag}.txt").write_text(out)
    m = re.search(r"^(\d+) affected target\(s\)", out, re.M)
    print(f"  --affected {tag}: rc={r.returncode} count={m.group(1) if m else None} wall={time.monotonic()-t0:.0f}s", flush=True)
    return {"tag": tag, "rc": r.returncode, "count": int(m.group(1)) if m else None,
            "wall_s": round(time.monotonic() - t0, 1)}

def run_module(mod):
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
    res = {"module": mod, "rc": r.returncode, "ran": int(ran.group(1)) if ran else None,
           "n_fail": len(fails), "fail_ids": sorted({f"{c}.{t}" for t, c in fails})[:10]}
    print(f"  probe {mod}: rc={res['rc']} ran={res['ran']} fails={res['n_fail']}", flush=True)
    return res

# ---- clone at integ HEAD
if W.exists(): shutil.rmtree(W)
subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", str(IW), str(W)], check=True)
subprocess.run(["git", "-C", str(W), "checkout", "-q", HEADC], check=True)
print("prefwt at", sh("git", "-C", str(W), "rev-parse", "--short", "HEAD").stdout.strip(), flush=True)

mu1 = load_mu("mu_before")
before = sweeps(mu1)
print(f"before: {before['n_entries']} entries; newest {len(before['newest_keys'])}; "
      f"adm problems on {sum(1 for v in before['adm'].values() if v)} entries; "
      f"target problems on {sum(1 for v in before['probs'].values() if v)} entries", flush=True)
aff_before = affected("before")

# ---- apply the ONE-line edit
p = W/"validation/v2/mutation.py"
src = p.read_text(encoding="utf-8")
assert ANCHOR in src and NEWLINE not in src, "anchor/line precondition failed"
new = src.replace(ANCHOR, ANCHOR + NEWLINE)
diff = "".join(difflib.unified_diff(src.splitlines(keepends=True), new.splitlines(keepends=True),
                                    "a/validation/v2/mutation.py", "b/validation/v2/mutation.py", n=3))
(FS/"batch_registry.diff").write_text(diff)
p.write_text(new, encoding="utf-8")
r = sh("git", "-C", str(W), *GITID, "commit", "-aqm",
       "PREFLIGHT EXPERIMENT (throwaway, never push): V23_KILL_APPEND += RELEASES: pe8_cr8_compat")
assert r.returncode == 0, r.stderr
print("edit committed in prefwt:", sh("git", "-C", str(W), "rev-parse", "--short", "HEAD").stdout.strip(), flush=True)

mu2 = load_mu("mu_after")
after = sweeps(mu2)
aff_after = affected("after")

# ---- compare
kd = {t: (before["kills"][t], after["kills"][t]) for t in before["kills"] if before["kills"][t] != after["kills"][t]}
adm_delta = {k: (before["adm"][k], after["adm"][k]) for k in before["adm"] if before["adm"][k] != after["adm"][k]}
probs_delta = {k: (before["probs"][k], after["probs"][k]) for k in before["probs"] if before["probs"][k] != after["probs"][k]}
aff_diff = list(difflib.unified_diff((FS/"pref_before.txt").read_text().splitlines(),
                                     (FS/"pref_after.txt").read_text().splitlines(), "before", "after", lineterm="", n=0))

probes = [run_module(m) for m in ("tests/v2/test_v23_execution_order_rule2.py",
                                  "tests/v2/test_no_dual_authority.py",
                                  "tests/v2/test_pe8_cr8_compat.py",
                                  "tests/v2/test_v21_migrate_semantics.py")]

report = {
    "worktree": str(W), "at_commit": HEADC, "diff_file": "batch_registry.diff",
    "proposed_line": NEWLINE.strip(),
    "kills_delta": {t: {"before": b, "after": a} for t, (b, a) in kd.items()},
    "kills_delta_is_exactly_releases": list(kd) == ["aisef2/app/bundle_cli.py::RELEASES"],
    "admissibility_delta_entries": len(adm_delta), "admissibility_delta": adm_delta or None,
    "target_problems_delta_entries": len(probs_delta), "target_problems_delta": probs_delta or None,
    "newest_identical": before["newest_keys"] == after["newest_keys"] and
                        before["newest_errors"] == after["newest_errors"] and
                        before["prefix_problems"] == after["prefix_problems"],
    "affected_before": aff_before, "affected_after": aff_after,
    "affected_output_changed_lines": len([l for l in aff_diff if l[:1] in "+-" and l[:3] not in ("+++", "---")]),
    "affected_diff_head": aff_diff[:20],
    "regression_probes": probes,
    "entries_with_admissibility_problems_before": sum(1 for v in before["adm"].values() if v),
    "entries_with_target_problems_before": sum(1 for v in before["probs"].values() if v),
}
(FS/"preflight_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
print(json.dumps({k: v for k, v in report.items() if k not in ("affected_diff_head", "kills_delta",
                                                               "admissibility_delta", "target_problems_delta",
                                                               "regression_probes")}, indent=1))
print("kills_delta:", json.dumps(report["kills_delta"], indent=1)[:600])
print("PREFLIGHT_DONE")
