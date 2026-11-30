#!/usr/bin/env python3
"""Verify the RELEASES remeasurement entry the runner appended (owner authorization 2026-11-30 §4/§5).
Read-only on the integ worktree; writes verify_report.json beside this script."""
import importlib.util, json, pathlib, subprocess, sys
from collections import Counter
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"
T = "aisef2/app/bundle_cli.py::RELEASES"
NEWFILE = "tests/v2/test_pe8_cr8_compat.py"
spec = importlib.util.spec_from_file_location("mu_verify", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)
git = lambda *a: subprocess.run(["git", "-C", str(IW), *a], capture_output=True, encoding="utf-8").stdout.strip()

ents = json.loads((IW/mu.V23_REL).read_text(encoding="utf-8"))["entries"]
mine = [e for e in ents if e.get("target") == T]
old, new = mine[-2], mine[-1]
committed = json.loads(git("show", f"HEAD:{mu.V23_REL}"))["entries"]
gates, ok = {}, True
def gate(name, cond, detail=None):
    global ok
    gates[name] = {"pass": bool(cond), **({"detail": detail} if detail is not None else {})}
    ok = ok and bool(cond)

gate("record is the committed prefix plus exactly one entry",
     len(ents) == len(committed) + 1 and [mu.entry_sha256(e) for e in ents[:len(committed)]] == [mu.entry_sha256(e) for e in committed],
     {"committed": len(committed), "working": len(ents)})
gate("runner-2 entry, no error, not stopped", new.get("runner") == 2 and not new.get("error") and not new.get("stopped"), new.get("error"))
ident = new.get("identity") or {}
gate("identity.dirty is False", ident.get("dirty") is False)
gate("measured_on is the registry commit", ident.get("measured_on") == git("rev-parse", "HEAD"), ident.get("measured_on"))
kills = mu._v23_kills(T)
gate("kill_tests is the resolved 7-file set", new.get("kill_tests") == kills and len(kills) == 7 and kills[-1] == NEWFILE, new.get("kill_tests"))
t0 = new.get("t0") or []
gate("T0 (null mutant): one PASS per kill file, no residue/leak",
     [r["file"] for r in t0] == kills and all(r["outcome"] == "PASS" and not r.get("residue") and not r.get("leaked") for r in t0),
     [(r["file"].split("/")[-1], r["outcome"], round(r.get("seconds", 0), 1)) for r in t0])
res = new.get("results") or []
gate("92 mutants, every one listed", new.get("mutants") == 92 and len(res) == 92)
gate("same mutants, same order as the campaign entry", [r["mutant"] for r in res] == [r["mutant"] for r in old["results"]])
dig = json.load(open(FS/"impl/mutant_digests.json"))
gate("mutant list equals the generator-exact digests taken before the run (BASE-identical)",
     [r["mutant"] for r in res] == [m["desc"] for m in dig["mutants"]])
gate("source_sha256 and closure bytes equal the campaign entry's (frozen BASE identity)",
     new.get("source_sha256") == old.get("source_sha256") and ident.get("closure") == old["identity"].get("closure")
     and ident.get("enum_modules") == old["identity"].get("enum_modules"))
okf = old["identity"]["kill_files"]; nkf = ident.get("kill_files") or {}
gate("kill-file bytes: the six unchanged + the new file recorded",
     all(nkf.get(k) == v for k, v in okf.items()) and set(nkf) == set(okf) | {NEWFILE}, sorted(set(nkf) - set(okf)))
classes = Counter(r["class"] for r in res)
gate("every verdict is KILLED or SURVIVED (no TIMEOUT / INFRA / NOT_RUN)", set(classes) <= {"KILLED", "SURVIVED"}, dict(classes))
gate("every KILLED carries a confirmed bracket (null PASS x2, rerun FAIL, same signature)",
     all(mu._confirmed(r) for r in res if r["class"] == "KILLED"))
gate("every SURVIVED has one PASS on each of the 7 kill files",
     all([x["file"] for x in r["files"] if "role" not in x and x["outcome"] == "PASS"] == kills for r in res if r["class"] == "SURVIVED"))
sup = new.get("supersedes")
gate("supersedes names the campaign entry", isinstance(sup, dict) and mu.entry_sha256(old) in json.dumps(sup), sup)

oldc = {r["mutant"]: r for r in old["results"]}
trans = Counter(); flips = []
for r in res:
    o = oldc[r["mutant"]]
    trans[(o["class"], r["class"])] += 1
    if o["class"] != r["class"]:
        flips.append({"mutant": r["mutant"], "from": o["class"], "to": r["class"],
                      "killed_by": (r.get("killed_by") or {}).get("file"),
                      "killed_by_test": str((r.get("killed_by") or {}).get("first"))[:200]})
killers = Counter((r.get("killed_by") or {}).get("file", "-") for r in res if r["class"] == "KILLED")
same_killer = sum(1 for r in res if r["class"] == "KILLED" and oldc[r["mutant"]]["class"] == "KILLED"
                  and (r.get("killed_by") or {}).get("file") == (oldc[r["mutant"]].get("killed_by") or {}).get("file"))
confirmed = {}
for w, i in (("a0", 0), ("a0", 1)):
    p = json.load(open(FS/f"pilot_results_{w}.json"))[i]
    r = next(x for x in res if x["mutant"] == p["desc"])
    confirmed[p["desc"]] = {"class": r["class"], "killed_by": (r.get("killed_by") or {}).get("file"),
                            "first_failure": str((r.get("killed_by") or {}).get("first"))[:240],
                            "bracket": [(x.get("role"), x["file"].split("/")[-1], x["outcome"]) for x in r["files"]][-5:]}
gate("both confirmed closure-gap mutants are KILLED by the newly registered file",
     all(v["class"] == "KILLED" and v["killed_by"] == NEWFILE for v in confirmed.values()), confirmed)
gate("no previously KILLED mutant regressed to SURVIVED", trans.get(("KILLED", "SURVIVED"), 0) == 0)

adm = mu.v23_admissible(new, IW)
non_surv = [a for a in adm if "unaudited survivor" not in a]
gate("v23_admissible: nothing but unaudited-survivor findings", not non_surv, non_surv[:5])
secs = sum(x.get("seconds", 0) + x.get("overhead_s", 0) for r in res for x in r["files"]) + sum(x.get("seconds", 0) + x.get("overhead_s", 0) for x in t0)
report = {"target": T, "all_gates_pass": ok, "gates": gates,
          "entry_sha256": mu.entry_sha256(new), "superseded_entry_sha256": mu.entry_sha256(old),
          "measured_on": ident.get("measured_on"), "runner_sha256": (ident.get("env") or {}).get("runner_sha256"),
          "tree_sha256": new.get("tree_sha256"),
          "classes": dict(classes), "old_classes": dict(Counter(r["class"] for r in old["results"])),
          "transitions": {f"{a}->{b}": n for (a, b), n in sorted(trans.items())},
          "flips": flips, "killed_by_file": dict(killers), "killed_same_file_as_campaign": same_killer,
          "confirmed_mutants": confirmed, "survivors": new.get("survivors"),
          "measured_seconds_rows": round(secs, 1), "remaining_unaudited_survivor_findings": len(adm) - len(non_surv)}
(FS/"impl/verify_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
print(json.dumps({k: v for k, v in report.items() if k not in ("gates", "survivors", "flips", "confirmed_mutants")}, indent=1))
for name, g in gates.items():
    print(("PASS " if g["pass"] else "FAIL ") + name + ("" if g["pass"] else f" :: {json.dumps(g.get('detail'))[:300]}"))
print("flips:"); [print("  ", json.dumps(f)[:260]) for f in flips]
sys.exit(0 if ok else 1)
