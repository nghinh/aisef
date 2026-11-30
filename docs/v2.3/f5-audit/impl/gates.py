#!/usr/bin/env python3
"""Cheap validation gates for the authorized registry batch (owner authorization 2026-11-30).
  gates.py snapshot OUT.json   -> registry kill-set sweep + admissibility/target_problems of every round entry
  gates.py compare A.json B.json -> the exact deltas
Reads the integ worktree as it is; writes only OUT.json."""
import hashlib, importlib.util, json, pathlib, subprocess, sys
IW = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/wt/integ-pe8-batch1")

def snapshot(out):
    spec = importlib.util.spec_from_file_location("mu_gate", str(IW/"validation/v2/mutation.py"))
    mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
    ents = json.loads((IW/mu.V23_REL).read_text(encoding="utf-8"))["entries"]
    newest, pre = mu.v23_newest(IW)
    snap = {
        "head": subprocess.run(["git", "-C", str(IW), "rev-parse", "HEAD"], capture_output=True, encoding="utf-8").stdout.strip(),
        "mutation_py_sha256": hashlib.sha256((IW/"validation/v2/mutation.py").read_bytes()).hexdigest(),
        "kills": {t: mu._v23_kills(t) for t in sorted(set(mu.TARGETS) | set(mu.V23_NEW_TARGETS))},
        "n_entries": len(ents),
        "adm": {f"{e.get('target')}#{i}": mu.v23_admissible(e, IW) for i, e in enumerate(ents)},
        "probs": {f"{e.get('target')}#{i}": mu.target_problems(e, IW) for i, e in enumerate(ents)},
        "newest_keys": sorted(k for k in newest if k),
        "newest_errors": sorted(f"{k}: {v['error']}" for k, v in newest.items() if isinstance(v, dict) and v.get("error")),
        "prefix_problems": pre,
    }
    pathlib.Path(out).write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
    print(f"snapshot {out}: head {snap['head'][:10]} mutation.py {snap['mutation_py_sha256'][:12]} "
          f"targets {len(snap['kills'])} entries {snap['n_entries']}")

def compare(a, b):
    A, B = json.load(open(a)), json.load(open(b))
    kd = {t: (A["kills"].get(t), B["kills"].get(t)) for t in sorted(set(A["kills"]) | set(B["kills"]))
          if A["kills"].get(t) != B["kills"].get(t)}
    common = sorted(set(A["adm"]) & set(B["adm"]))
    adm = [k for k in common if A["adm"][k] != B["adm"][k]]
    probs = [k for k in common if A["probs"][k] != B["probs"][k]]
    rep = {
        "a": {"head": A["head"], "mutation_py_sha256": A["mutation_py_sha256"], "targets": len(A["kills"]), "entries": A["n_entries"]},
        "b": {"head": B["head"], "mutation_py_sha256": B["mutation_py_sha256"], "targets": len(B["kills"]), "entries": B["n_entries"]},
        "targets_swept": len(set(A["kills"]) | set(B["kills"])),
        "kill_set_changed_targets": list(kd),
        "kill_set_delta": {t: {"before": x, "after": y, "added": [f for f in (y or []) if f not in (x or [])],
                               "removed": [f for f in (x or []) if f not in (y or [])]} for t, (x, y) in kd.items()},
        "entries_compared": len(common),
        "admissibility_changed": adm, "target_problems_changed": probs,
        "entries_only_in_b": sorted(set(B["adm"]) - set(A["adm"])),
        "newest_identical": A["newest_keys"] == B["newest_keys"] and A["newest_errors"] == B["newest_errors"]
                            and A["prefix_problems"] == B["prefix_problems"],
    }
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    return rep

if __name__ == "__main__":
    if sys.argv[1] == "snapshot": snapshot(sys.argv[2])
    else:
        rep = compare(sys.argv[2], sys.argv[3])
        if len(sys.argv) > 4: pathlib.Path(sys.argv[4]).write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
