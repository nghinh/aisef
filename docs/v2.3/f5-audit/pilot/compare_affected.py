#!/usr/bin/env python3
"""Owner ruling #5 comparison: for each of the 12 piloted mutants, what the engine's own targeted
selection (_v23_kills) would run vs what the CI-parity full suite actually detected — detected kills,
missed kills, false exclusions, raw vs behavioral (attribution) layer. Pure offline computation; no
suite runs."""
import importlib.util, json, pathlib, re
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
FAILPAT = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)")

def killer_modules(log):
    red = sorted({f"{m.group(3)}.{m.group(2)}" for m in map(FAILPAT.match,
                  log.read_text(encoding="utf-8", errors="replace").splitlines()) if m})
    mods = set()
    for k in red:
        parts = k.split(".")
        for j in range(len(parts), 0, -1):
            if (IW/"tests"/("/".join(parts[:j]) + ".py")).exists():
                mods.add("tests/" + "/".join(parts[:j]) + ".py"); break
    return sorted(mods), len(red)

# attribution classifications keyed by (target, desc); module names normalized to tests/-relative
attr = {}
for f in ("attr_null_report.json", "attr2_report.json", "attr3_report.json"):
    for e in json.load(open(FS/f)):
        attr[(e["target"], e["desc"])] = {f"tests/{m}": v for m, v in e["classification"].items()}

PILOTED = [("a0", 0), ("a0", 1), ("a1", 0), ("a1", 1),
           ("b0", 0), ("b0", 1), ("b0", 2), ("b0", 3),
           ("b1", 0), ("b1", 1), ("b1", 2), ("b1", 3)]
rows = []
for w, i in PILOTED:
    rec0 = json.load(open(FS/f"pilot_results_{w}.json"))[i]
    tgt, desc = rec0["target"], rec0["desc"]
    selected = mu._v23_kills(tgt)
    kmods, n_red = killer_modules(FS/f"pilot_{w}_{i}.log")
    cls = attr.get((tgt, desc), {})
    behavioral = sorted(m for m, v in cls.items() if v.startswith("MUTATION_ATTRIBUTED"))
    sel = set(selected or [])
    detected_raw = sorted(sel & set(kmods))
    detected_behavioral = sorted(sel & set(behavioral))
    rows.append({
        "worker": w, "index": i, "target": tgt, "desc": desc, "why": rec0["why"],
        "full_suite_verdict": rec0["verdict"], "full_suite_wall_s": rec0["wall_s"],
        "n_new_failures": rec0["n_new_failures"],
        "selected_tests": selected, "n_selected": len(sel) if selected is not None else None,
        "killer_modules_full": kmods,
        "killer_modules_behavioral": behavioral,
        "detected_by_selection_raw": bool(detected_raw), "selection_hits_raw": detected_raw,
        "detected_by_selection_behavioral": bool(detected_behavioral),
        "selection_hits_behavioral": detected_behavioral,
        "missed_kill_raw": bool(kmods) and not detected_raw,
        "missed_kill_behavioral": bool(behavioral) and not detected_behavioral,
        "false_exclusions_raw": sorted(set(kmods) - sel),
        "false_exclusions_behavioral": sorted(set(behavioral) - sel),
    })

summary = {
    "n_piloted": len(rows),
    "full_suite_killed": sum(r["full_suite_verdict"] == "KILLED_BY_SUITE" for r in rows),
    "selection_would_detect_raw": sum(r["detected_by_selection_raw"] for r in rows),
    "selection_would_detect_behavioral": sum(r["detected_by_selection_behavioral"] for r in rows),
    "behavioral_kills_total": sum(bool(r["killer_modules_behavioral"]) for r in rows),
    "missed_kills_raw": sum(r["missed_kill_raw"] for r in rows),
    "missed_kills_behavioral": sum(r["missed_kill_behavioral"] for r in rows),
    "mean_full_suite_wall_s": round(sum(r["full_suite_wall_s"] for r in rows) / len(rows), 1),
}
out = {"rows": rows, "summary": summary}
(FS/"compare_affected_report.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
for r in rows:
    print(f"{r['target']} | {r['desc'][:50]}")
    print(f"  selected={r['n_selected']} raw: detected={r['detected_by_selection_raw']} "
          f"hits={[m.split('/')[-1] for m in r['selection_hits_raw']]} "
          f"false_excl={len(r['false_exclusions_raw'])}")
    print(f"  behavioral killers={[m.split('/')[-1] for m in r['killer_modules_behavioral']]} "
          f"detected_behavioral={r['detected_by_selection_behavioral']} "
          f"missed_behavioral={r['missed_kill_behavioral']}")
print(json.dumps(summary, indent=1))
print("COMPARE_DONE")
