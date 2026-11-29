#!/usr/bin/env python3
"""Empirical --affected blast-radius experiment (owner ruling §6 / review #3 §5): per CHANGE CLASS, the
exact set the engine invalidates. Read-only classification (mutation.py --affected returns before any
measurement machinery — verified). Each class = one synthetic commit on detached BASE in a throwaway
shared clone, clearly labeled EXPERIMENT, never pushed; tree reset to BASE between classes."""
import json, pathlib, re, subprocess, sys, time, os
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"; BASE = "2682d1ba"
MAIN = "/Users/nghinh/Downloads/projects/ai-sdlc"
W = FS/"expwt"
GP = (SC/"guarded_path.txt").read_text().strip()
GITID = ["-c", "user.name=f5-exp", "-c", "user.email=f5@exp.local"]

def sh(*a, **kw): return subprocess.run(a, capture_output=True, encoding="utf-8", **kw)

def reset():
    sh("git", "-C", str(W), "checkout", "-q", "--force", BASE)
    sh("git", "-C", str(W), "clean", "-qfd")

def affected(tag):
    t0 = time.monotonic()
    env = {"PATH": f"{FS}/venv/bin:{GP}", "HOME": "/tmp", "LANG": "en_US.UTF-8",
           "PYTHONPATH": str(W), "TMPDIR": "/tmp"}
    r = subprocess.run(["python3", "-P", "validation/v2/mutation.py", "--affected"],
                       cwd=str(W), env=env, capture_output=True, encoding="utf-8", timeout=3600)
    wall = time.monotonic() - t0
    out = r.stdout + r.stderr
    (FS/f"exp_{tag}.txt").write_text(out)
    targets = sorted(set(re.findall(r"^AFFECTED \S+\s+(?:\S+\s+)?(\S+?):", out, re.M)) |
                     set(re.findall(r"^AFFECTED NEW\s+(\S+?):", out, re.M)))
    m = re.search(r"^(\d+) affected target\(s\)", out, re.M)
    head = sh("git", "-C", str(W), "rev-parse", "--short", "HEAD").stdout.strip()
    return {"tag": tag, "head": head, "rc": r.returncode, "count": int(m.group(1)) if m else None,
            "targets": targets, "wall_s": round(wall, 1)}

def commit(msg):
    sh("git", "-C", str(W), "add", "-A")
    r = sh("git", "-C", str(W), *GITID, "commit", "-qm", f"EXPERIMENT (throwaway, never push): {msg}")
    assert r.returncode == 0, r.stderr

def insert_kill_append(lines_to_add):
    p = W/"validation/v2/mutation.py"
    src = p.read_text(encoding="utf-8")
    anchor = '    "aisef2/orchestrate/story_runner.py::_attempt": ["tests/v2/test_v23_story_lifecycle.py"],\n'
    assert anchor in src
    p.write_text(src.replace(anchor, anchor + "".join(lines_to_add)), encoding="utf-8")

results = []
if not W.exists():
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", MAIN, str(W)], check=True)
reset()

# E0 — control: plain BASE
results.append(affected("E0_control")); print(json.dumps(results[-1])[:300], flush=True)

# E1 — survivor-audit records as DATA (append an EXPERIMENT-marked entry to the v2.3 audits file)
reset()
ap = W/"closure-evidence/v2/v2.3/SURVIVOR-AUDITS.json"
doc = json.loads(ap.read_text(encoding="utf-8"))
key = "entries" if "entries" in doc else next(k for k, v in doc.items() if isinstance(v, list))
doc[key] = list(doc[key]) + [{"target": "EXPERIMENT/none.py::none", "index": 0, "mutant": "EXPERIMENT marker",
                              "class": "AUDITED", "source_sha256": "0"*64, "group": "EXPERIMENT",
                              "grounds": "throwaway --affected sensitivity experiment, never merged",
                              "consumers_checked": [], "exceptions_checked": []}]
ap.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
commit("audit-record data append")
results.append(affected("E1_audit_data")); print(json.dumps(results[-1])[:300], flush=True)

# E2 — comment-only mutation.py edit (pure runner-sha isolation)
reset()
p = W/"validation/v2/mutation.py"
p.write_text(p.read_text(encoding="utf-8") + "\n# EXPERIMENT: comment-only edit for runner-sha blast-radius isolation\n",
             encoding="utf-8")
commit("comment-only runner edit")
results.append(affected("E2_runner_sha_only")); print(json.dumps(results[-1])[:300], flush=True)

# E3 — RELEASES closure correction (V23_KILL_APPEND)
reset()
insert_kill_append(['    "aisef2/app/bundle_cli.py::RELEASES": ["tests/v2/test_pe8_cr8_compat.py"],\n'])
commit("RELEASES closure fix (V23_KILL_APPEND)")
results.append(affected("E3_releases_fix")); print(json.dumps(results[-1])[:300], flush=True)

# E4 — deadline-test registration (new kill file + V23_KILL_APPEND for _watch targets)
reset()
tf = IW/"tests/v2/test_pe8_deadline_integrity_kills.py"
(W/"tests/v2/test_pe8_deadline_integrity_kills.py").write_text(tf.read_text(encoding="utf-8"), encoding="utf-8")
insert_kill_append(['    "aisef2/probe/process_effect.py::_watch": ["tests/v2/test_pe8_deadline_integrity_kills.py"],\n'])
commit("deadline kill-test registration")
results.append(affected("E4_deadline_reg")); print(json.dumps(results[-1])[:300], flush=True)

reset()
# deltas vs control
base = set(results[0]["targets"])
report = {"base_count": results[0]["count"], "classes": []}
for r in results[1:]:
    extra = sorted(set(r["targets"]) - base); gone = sorted(base - set(r["targets"]))
    report["classes"].append({"tag": r["tag"], "count": r["count"], "delta_added": len(extra),
                              "delta_removed": len(gone), "added_sample": extra[:12], "wall_s": r["wall_s"]})
(FS/"exp_affected_report.json").write_text(json.dumps({"runs": results, "report": report}, indent=1) + "\n")
print("EXP_AFFECTED_DONE")
print(json.dumps(report, indent=1))
