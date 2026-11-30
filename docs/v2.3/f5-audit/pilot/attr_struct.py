#!/usr/bin/env python3
"""RELEASES/large-patch causal-attribution audit, structural phase (owner ruling 2026-11-29, mandatory gate).
Compares each P-A mutant against the GENERATOR'S OWN unmutated canonical render (mutation.null_mutant), not BASE:
1) regenerate generator output, verify SHA-256 vs the pilot's recorded integrity digest;
2) AST-identity of BASE source vs null render (incidental changes are semantics-preserving);
3) AST node diff null vs mutant (exactly the intended mutation, nothing else);
4) unified diff null vs mutant (byte-level view of the intended change);
5) exact accounting of every '2.2.0' line in the patch (comment drops vs the mutation);
6) killer-module extraction from the full pilot logs for the empirical null-rewrite run (phase D).
Read-only everywhere; touches no running pilot tree."""
import ast, difflib, hashlib, importlib.util, json, pathlib, re, subprocess
SC = pathlib.Path("/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad")
IW = SC/"wt/integ-pe8-batch1"; FS = SC/"fsreck"; BASE = "2682d1ba"
spec = importlib.util.spec_from_file_location("mu", str(IW/"validation/v2/mutation.py"))
mu = importlib.util.module_from_spec(spec); spec.loader.exec_module(mu)

def sh(*a): return subprocess.run(a, capture_output=True, encoding="utf-8").stdout

def sha(s): return hashlib.sha256(s.encode()).hexdigest()

# aisef2/ must be byte-identical IW HEAD vs BASE (enums root equivalence)
aisef2_diff = sh("git", "-C", str(IW), "diff", "--name-only", f"{BASE}..HEAD", "--", "aisef2/").strip()

def ast_const_diff(a_src, b_src):
    """Walk both trees in parallel; return every node-level mismatch (expect: one Constant value change)."""
    na, nb = list(ast.walk(ast.parse(a_src))), list(ast.walk(ast.parse(b_src)))
    if len(na) != len(nb):
        return [{"shape": f"node-count {len(na)} vs {len(nb)}"}]
    out = []
    for x, y in zip(na, nb, strict=False):
        if type(x) is not type(y):
            out.append({"type": f"{type(x).__name__} vs {type(y).__name__}", "line": getattr(x, "lineno", None)})
        elif isinstance(x, ast.Constant) and x.value != y.value:
            out.append({"const": [repr(x.value)[:90], repr(y.value)[:90]], "null_line": x.lineno})
    return out

def audit(rel, func, desc, recorded_sha, logfile):
    src = sh("git", "-C", str(IW), "show", f"{BASE}:{rel}")
    gen = {d: s for d, s in mu.mutants(src, func, mu._enum_members(src, IW))}
    mut = gen.get(desc)
    null = mu.null_mutant(src, func)
    r = {"target": f"{rel}::{func}", "desc": desc,
         "regen_sha256": sha(mut) if mut else None, "recorded_sha256": recorded_sha,
         "generator_exact": bool(mut) and sha(mut) == recorded_sha,
         "null_sha256": sha(null),
         "base_vs_null_ast_identical": ast.dump(ast.parse(src)) == ast.dump(ast.parse(null))}
    if mut:
        r["null_vs_mutant_ast_diff"] = ast_const_diff(null, mut)
        ud = list(difflib.unified_diff(null.splitlines(), mut.splitlines(),
                                       "null_canonical", "mutant", lineterm="", n=1))
        r["null_vs_mutant_unified_diff"] = ud[:40]
        r["null_vs_mutant_changed_lines"] = sum(1 for l in ud if l[:1] in "+-" and l[:3] not in ("+++", "---"))
    # occurrence accounting for the needle named in the desc (e.g. 2.2.0 / RESULT)
    m = re.search(r"string '([^']*)'", desc)
    if m:
        needle = m.group(1)
        def acct(text):
            lines = [l for l in text.splitlines() if needle in l]
            return {"total": len(lines), "comment": sum(1 for l in lines if l.lstrip().startswith("#")),
                    "code": sum(1 for l in lines if not l.lstrip().startswith("#"))}
        r["needle"] = needle
        r["occurrences"] = {"base": acct(src), "null": acct(null), "mutant": acct(mut) if mut else None}
    # full killer set from the pilot log (the saved record truncates at 15)
    FAILPAT = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)")
    red = sorted({f"{m.group(3)}.{m.group(2)}" for m in map(FAILPAT.match,
                  pathlib.Path(logfile).read_text(encoding="utf-8", errors="replace").splitlines()) if m})
    r["full_killer_count"] = len(red)
    # map each killer to its test module FILE (longest dotted prefix that is a file under tests/)
    mods = set()
    for k in red:
        parts = k.split(".")
        for i in range(len(parts), 0, -1):
            p = IW/"tests"/("/".join(parts[:i]) + ".py")
            if p.exists():
                mods.add("/".join(parts[:i]) + ".py"); break
    r["killer_modules"] = sorted(mods)
    r["full_killers"] = red
    return r

results = {"aisef2_src_identical_IW_vs_BASE": aisef2_diff == "" or aisef2_diff,
           "audits": [
    audit("aisef2/app/bundle_cli.py", "RELEASES", "L132 string '2.2.0' emptied",
          "dd2da75ec6cb07338d79480280ec5c4253a98dad69c12c4ac2078ce3ef186330", FS/"pilot_a0_0.log"),
    audit("aisef2/probe/process_effect.py", "_watch", "L978 string 'RESULT' emptied",
          "d74cf42b7bc784d4c675db4a8f5b20c127d90ab5e66735eb87fd522c5f8a0933", FS/"pilot_a1_0.log"),
]}
(FS/"attr_struct.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n")
print(json.dumps(results, indent=1, ensure_ascii=False)[:6000])
print("ATTR_STRUCT_DONE")
