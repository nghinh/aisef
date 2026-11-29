#!/usr/bin/env python3
"""Owner ruling 2026-11-30 §1: machine-readable adjudication matrix for all 51 survivor-disposition
proposals. Every mutant is REGENERATED from the frozen generator at BASE to verify the proposal maps
to an exact generator output; digests computed fresh. Joins: proposals + adversarial reviews + the 12
pilot verdicts + null-render attribution. Read-only; writes the matrix JSON only."""
import hashlib, importlib.util, json, pathlib, subprocess
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"
BASE_FULL = "2682d1ba4c585a99723e9e8821f05b33ffaa31c2"; BASE = "2682d1ba"
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)

def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def show(rel): return subprocess.run(["git", "-C", str(IW), "show", f"{BASE}:{rel}"],
                                     capture_output=True, encoding="utf-8").stdout

def category(desc):
    d = desc.lower()
    if "emptied" in d: return "constant emptied (string/digest -> '')"
    if "returns none" in d: return "return value -> None"
    if "dropped" in d: return "element/entry dropped"
    if "tuple() -> list()" in d or "tuple()->list()" in d: return "constructor swap tuple->list"
    if "observationkind" in d: return "enum member swap"
    if "->" in d: return "value/identifier swap"
    return "other"

proposals = json.load(open(IW/"docs/v2.3/f5-audit/eq_proposals_reviewed.json"))
# pilot + attribution joins, keyed (target, desc)
pilots, attr = {}, {}
for w in ("a0", "a1", "b0", "b1"):
    for rec in json.load(open(FS/f"pilot_results_{w}.json")):
        pilots[(rec["target"], rec["desc"])] = rec
for f in ("attr_null_report.json", "attr2_report.json", "attr3_report.json"):
    for e in json.load(open(FS/f)):
        attr[(e["target"], e["desc"])] = e["classification"]

rows, gens, srcs = [], {}, {}
for tgt in sorted(proposals):
    rel, func = tgt.split("::")
    if rel not in srcs:
        srcs[rel] = show(rel)
    if (rel, func) not in gens:
        gens[(rel, func)] = {d: s for d, s in mu.mutants(srcs[rel], func, mu._enum_members(srcs[rel], IW))}
    gen = gens[(rel, func)]
    for e in proposals[tgt]:
        desc, idx = e["desc"], e["index"]
        msrc = gen.get(desc)
        verdict = e["review"].get("verdict")
        pk, ak = pilots.get((tgt, desc)), attr.get((tgt, desc))
        behavioral_cex = []
        if verdict == "COUNTEREXAMPLE":
            behavioral_cex.append("adversarial review: " + e["review"].get("note", "")[:400])
        if ak:
            beh = [m for m, v in ak.items() if v.startswith("MUTATION_ATTRIBUTED")]
            if beh:
                behavioral_cex.append(f"pilot attribution: behavioral killers {beh}")
        # recommendation rule (owner §1: no EQ assumed from full-suite silence; no blanket acceptance)
        if verdict == "COUNTEREXAMPLE":
            rec_ = "REJECT (proposal as written; counterexample stands — kill-test track or corrected AUDITED, owner's call)"
        elif msrc is None:
            rec_ = "HOLD (generator identity UNRESOLVED — desc not found in regenerated output)"
        elif e.get("confidence") != "high":
            rec_ = "HOLD (medium-confidence argument; owner attention)"
        else:
            rec_ = "ACCEPT (as audit-record write — data only, no registry action)"
        unresolved = []
        if msrc is None:
            unresolved.append("desc does not match any regenerated mutant of this target")
        if e.get("confidence") != "high" and verdict == "UPHELD":
            unresolved.append(f"confidence={e.get('confidence')}")
        rows.append({
            "n": len(rows) + 1,
            "target": tgt,
            "generator_identity": {"module": "validation/v2/mutation.py@" + BASE_FULL,
                                   "function": func, "desc": desc, "proposal_index": idx,
                                   "regenerated": msrc is not None},
            "frozen_base": BASE_FULL,
            "target_file_sha256_at_base": sha(srcs[rel]),
            "mutant_source_sha256": sha(msrc) if msrc else None,
            "mutation_category": category(desc),
            "campaign_result": "SURVIVED (F5 bounded run, 129-target record)",
            "pilot_result": ({"verdict": pk["verdict"], "n_new_failures": pk["n_new_failures"],
                              "wall_s": pk["wall_s"],
                              "pilot_mutant_sha_matches_regen": pk["integrity"]["mutated_source_sha256"] == (sha(msrc) if msrc else None)}
                             if pk else None),
            "null_render_attribution": ak,
            "equivalence_evidence": {"proposed_class": e["proposed_class"], "confidence": e.get("confidence"),
                                     "argument_head": e["equivalence_argument"][:300],
                                     "consumers_checked": bool(e.get("consumers_checked")),
                                     "exception_paths_checked": bool(e.get("exception_paths_checked")),
                                     "boundaries_checked": bool(e.get("boundaries_checked"))},
            "behavioral_counterexamples": behavioral_cex or None,
            "review_verdict": verdict,
            "proposed_disposition": e["proposed_class"],
            "registry_action": "NONE (audit record is data; zero blast radius measured E1)" if verdict == "UPHELD"
                               else "DEFERRED (kill-test registration is HELD per owner §3)",
            "regression_risk": "none (no code or registry change)" if verdict == "UPHELD"
                               else "open until kill-test/corrected-AUDITED decision",
            "recommendation": rec_,
            "evidence_refs": [f"docs/v2.3/f5-audit/eq_proposals_reviewed.json [{tgt}][index={idx}]"]
                             + ([f"docs/v2.3/f5-audit/pilot/pilot_results_*.json ({tgt})"] if pk else [])
                             + ([f"docs/v2.3/f5-audit/pilot/attr*_report.json ({tgt})"] if ak else []),
            "unresolved": unresolved or None,
        })

from collections import Counter
recon = Counter((r["proposed_disposition"], r["review_verdict"]) for r in rows)
summary = {
    "total": len(rows),
    "reconciliation": {f"{k[0]}/{k[1]}": v for k, v in sorted(recon.items())},
    "piloted": sum(1 for r in rows if r["pilot_result"]),
    "pilot_sha_matches": sum(1 for r in rows if r["pilot_result"] and r["pilot_result"]["pilot_mutant_sha_matches_regen"]),
    "regenerated_ok": sum(1 for r in rows if r["generator_identity"]["regenerated"]),
    "recommendations": dict(Counter(r["recommendation"].split(" ")[0] for r in rows)),
}
out = {"frozen_base": BASE_FULL, "built_from_commit": "d17a901f", "summary": summary, "rows": rows}
p = IW/"docs/v2.3/f5-audit/adjudication_matrix.json"
p.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=1))
print("rows with unresolved:", [(r["n"], r["target"], r["unresolved"]) for r in rows if r["unresolved"]])
print("MATRIX_DONE", p)
