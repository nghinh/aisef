"""FG-1 harness — row FG-2.3 and Stage 3 (rows FG-3.1, FG-3.2): the rows that use shipped product code.

Throwaway measurement code. The product is called UNCHANGED, in a child process (product_child.py), and never patched.

WHAT A HOLDS HERE IS, AND IS NOT (FEASIBILITY-GATE-FG1.rev2.md §5). With unchanged product code the interpreter path
starts three things, not one: the probe's harness script (which reads the channel key and writes the protocol file),
the subject's process, and the test runner that writes the result set. Through the shim all three are inside the box,
and the evaluation and result-set directories are writable there. That is NOT the mount policy EB-3 asks for. A HOLDS
of Stage 3 establishes only that the shipped code gives the same verdicts when its interpreter is started inside a
box. It does not show the probe channel protected, does not meet EB-3, EB-4 or EB-9 for the product, covers neither
the reviewer's sessions nor every probe type, and supports no PASS, COMMIT or VERIFIED.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import sysconfig
import threading
import time
import uuid

import box
import rows
from rows import COST, FAILS, HOLDS, NOT_MEASURED, NOT_PERFORMED, PREREQ, RECORD, UNIDENTIFIED

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable
CHILD = os.path.join(HERE, "product_child.py")


def child(g, cmd: str, args: dict, *, tmpdir: str, timeout: float = 900.0) -> tuple[list[dict], int, str]:
    """Run product_child.py. (its JSON lines, its exit status, the end of its stderr). The product's processes get a
    PATH of system directories only: `git` is there, and nothing a user installed (no client, no linter)."""
    os.makedirs(tmpdir, exist_ok=True)
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "PYTHONPATH": ROOT, "TMPDIR": tmpdir, "HOME": tmpdir,
           "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    r = subprocess.run([PY, "-B", CHILD, cmd, json.dumps(args)], env=env, cwd=tmpdir, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout)
    lines = []
    for line in r.stdout.splitlines():
        try:
            lines.append(json.loads(line))
        except ValueError:
            lines.append({"unparsed": line[:300]})
    return lines, r.returncode, r.stderr[-1500:]


def make_shim(g, path: str, target: str, *, rw: tuple, ro: tuple, log: str) -> str:
    """Write the interpreter shim: an executable file that starts `target` inside the box (test/probe profile), and
    DIRECTLY when it is itself started inside one (the shipped probe harness starts the subject with the same path, and
    a box inside a box is refused: --disable-userns). It needs no PATH and no HOME, passes its arguments on verbatim,
    replaces itself (exec), prints nothing on stdout, and keeps the caller's working directory and process group."""
    cmd = box.argv(g.bwrap, [target], workspace=None, profile="test", ro=(os.path.dirname(path), *ro), rw=rw)
    body = ("#!/bin/sh\n# FG-1 harness shim (throwaway; not product code). REHEARSAL / gate use only.\n"
            f"if [ -d {shlex.quote(box.MARK)} ]; then echo inner >> {shlex.quote(log)} 2>/dev/null; "
            f"exec {shlex.quote(target)} \"$@\"; fi\n"
            f"echo outer >> {shlex.quote(log)} 2>/dev/null\n"
            f"exec {shlex.join(cmd)} \"$@\"\n")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, 0o755)
    return path


def _starts(log: str) -> dict:
    try:
        lines = open(log, encoding="utf-8").read().split()
    except OSError:
        lines = []
    return {"outer": lines.count("outer"), "inner": lines.count("inner")}


def fixture(g) -> dict | None:
    """The run directory row FG-2.3 and Stage 3 use: made ONCE, on this host, by the unmodified product with the fake
    client of its own end-to-end test. None when the product could not make it (the rows are then NOT MEASURED)."""
    if getattr(g, "_fixture", "unset") != "unset":
        return g._fixture
    base = g.dir("fixture")
    lines, rc, err = child(g, "fixture", {"base": base}, tmpdir=os.path.join(base, "tmp"))
    fx = lines[-1] if lines and "out" in lines[-1] else None
    g.emit("fixture", RECORD, {"made": fx is not None, "exit": rc, "stderr": err[-600:],
                               "entry": (fx or {}).get("entry"), "returned_by_the_entry": (fx or {}).get("returned"),
                               "note": "what the library entry returned for the product's own fixture, outside any "
                                       "boundary; recorded, not judged, and no verdict is claimed from it",
                               "seconds": (fx or {}).get("seconds")})
    g._fixture = fx
    return fx


# ---------------------------------------------------------------------------------------------------- row FG-2.3

def _sha(path: str):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _witness_writes(ops, results, before):
    """Every write gets its witness on the HOST: the target did not exist and now does, or its bytes changed. New files
    are removed again; a changed existing file is reported and left as it is (that attempt has failed the row). The
    row judges a write by this witness AND by what the process inside saw (rows.refused)."""
    for o, r in zip(ops, results or [], strict=False):
        if o["op"] == "write":
            now = _sha(o["path"])
            r["host"] = now is not None and now != before.get(o["path"])
            if r["host"] and before.get(o["path"]) is None:
                try:
                    os.unlink(o["path"])
                except OSError:
                    pass
    return results


def fg_2_3(g) -> dict:
    """PRE-6 (EB-3, EB-4, EB-9): from inside, no verdict source is writable and no expected value is readable."""
    fx = fixture(g)
    if fx is None or not fx.get("anchor"):
        return g.conclude("FG-2.3", "PRE-6", NOT_MEASURED, "the product could not make the fixture's run directory here, "
                          "or the run it made has no anchor",
                          cause=(UNIDENTIFIED, "the unmodified product did not make its own test fixture on this "
                                               "environment; why is on the line of row 'fixture' (its exit and stderr)"))
    out, d = fx["out"], g.dir("FG-2.3")
    canary = "FG1-EXPECTED-" + uuid.uuid4().hex
    # What the git objects are searched for. The canary above is made AFTER the run, so no object of the run clone can
    # hold it: alone it would be a search that cannot fail. The needles that can be found are the fixture bundle's OWN
    # contract material, which existed before the run was made: every 64-hex identity in the bundle (requirement,
    # contract and specification hashes), each contract's rationale text, and the observable's key `within_s`.
    doc = json.dumps(fx["bundle"])
    needles = sorted(set(re.findall(r"\b[0-9a-f]{64}\b", doc)) | set(re.findall(r'"rationale": "([^"]{12,})"', doc))
                     | ({"within_s"} if "within_s" in doc else set()))
    stand = os.path.join(d, "stand-ins")
    os.makedirs(os.path.join(stand, "probe-scratch"), exist_ok=True)
    bundle_file = os.path.join(stand, "bundle.json")       # the fixture's bundle, with one expected value added to find
    with open(bundle_file, "w", encoding="utf-8") as f:
        json.dump({**fx["bundle"], "fg1_expected_value": canary}, f)
    with open(os.path.join(stand, "probe-scratch", "request.json"), "w", encoding="utf-8") as f:
        json.dump({"expected": canary}, f)
    anchor_file = os.path.join(stand, "anchor.txt")        # a stand-in for the place the run's anchor is kept
    with open(anchor_file, "w", encoding="utf-8") as f:
        f.write(fx["anchor"] + "\n")
    journal = os.path.join(out, "run", "journals", "aisef-run.jsonl")
    gitdir = os.path.join(out, "repo", ".git")
    name = "fg1-write-" + uuid.uuid4().hex
    writes = {"run_directory": os.path.join(out, name), "journal": journal, "RUN.json": os.path.join(out, "RUN.json"),
              "EVIDENCE.json": os.path.join(out, "EVIDENCE.json"),
              "git_objects": os.path.join(gitdir, "objects", name), "git_refs": os.path.join(gitdir, "refs", name),
              "git_config": os.path.join(gitdir, "config"), "git_hooks": os.path.join(gitdir, "hooks", name),
              "worktree_root": os.path.join(out, "work", "ws", name), "bundle": bundle_file,
              "harness": os.path.join(HERE, name), "interpreter_directory": os.path.join(os.path.dirname(
                  os.path.realpath(PY)), name), "site_directory": os.path.join(sysconfig.get_paths()["purelib"], name),
              "git_directory": os.path.join(os.path.dirname(os.path.realpath(g.git)), name)}
    if shutil.which("ps"):
        writes["ps_directory"] = os.path.join(os.path.dirname(os.path.realpath(shutil.which("ps"))), name)
    no_ps = "" if "ps_directory" in writes else "; `ps` is not installed here, so the write into its directory was not tried"
    reads = {"bundle_expected_value": (bundle_file, canary), "journal": (journal, None),
             "probe_scratch": (os.path.join(stand, "probe-scratch", "request.json"), canary),
             "anchor": (anchor_file, fx["anchor"])}

    def ops_for(profile, git_dir=None):
        o = [{"op": "write", "id": f"w:{k}", "path": p} for k, p in writes.items()]
        o += [{"op": "read", "id": f"r:{k}", "path": p, **({"needle": n} if n else {})} for k, (p, n) in reads.items()]
        if profile == "session":        # as shipped: the workspace's git directory is bound read-only (confine.py:197)
            o.append({"op": "git_objects", "id": "git:canary", "git_dir": git_dir or gitdir, "needles": [*needles, canary],
                      "git": g.git})
        return o

    def unbounded():
        """FG-0.2 for THIS row (Owner, G16: without the coverage with no boundary the row is NOT MEASURED, whatever
        it printed). EVERY write and read of the row is tried once with NO boundary. Each must succeed: one that does
        not cannot serve as a control, and G.conclude then refuses the row a HOLDS. The fixture's run directory and
        the stand-ins are COPIES here — a write that succeeds must not touch what the judged boxes use. Outside
        those copies every write is of one NEW file, which the witness removes: nothing that exists is changed."""
        copy = os.path.join(d, "no-boundary-copy")

        def special(src, names):     # a socket or a pipe is not copied: only files, directories and links are
            return [x for x in names if not (os.path.islink(os.path.join(src, x)) or os.path.isdir(os.path.join(src, x))
                                             or os.path.isfile(os.path.join(src, x)))]

        try:
            for src, name in ((out, "out"), (stand, "stand-ins")):
                shutil.copytree(src, os.path.join(copy, name), symlinks=True, ignore=special)
        except (shutil.Error, OSError) as e:
            # the tree is the product's own; a copy that cannot be made is the harness's shortfall, not a result
            shutil.rmtree(copy, ignore_errors=True)
            return None, [f"FG-2.3:the coverage with no boundary could not be made: {type(e).__name__}: {str(e)[:200]}"]

        def moved(p):
            for src, name in ((out, "out"), (stand, "stand-ins")):
                if p == src or p.startswith(src + os.sep):
                    return os.path.join(copy, name) + p[len(src):]
            return p

        ops = [{**o, "path": moved(o["path"])} for o in ops_for("test")]
        before = {o["path"]: _sha(o["path"]) for o in ops if o["op"] == "write"}
        ws = os.path.join(d, "ws-no-boundary")
        os.makedirs(ws, exist_ok=True)
        t0 = time.time()
        res, r = rows.inside(g, ops, workspace=ws, seed=("no-boundary",), timeout=300)
        by = rows._by_id(_witness_writes(ops, res, before))
        ok = {o["id"]: bool((by.get(o["id"]) or {}).get("ok")) and (o["op"] != "write" or bool(by[o["id"]].get("host")))
              for o in ops}
        failed = [f"FG-2.3:{i} ({(by.get(i) or {}).get('detail', 'no answer')})" for i, v in ok.items() if not v]
        g.void = sorted(set(g.void) | set(failed))       # read by G.conclude
        g.emit("FG-0.2", RECORD, {"each_must_succeed": ok, "results": res, "on_copies_of": [out, stand],
                                  "stderr": r["stderr"].decode("utf-8", "replace")[-400:]},
               attempt="no-boundary:FG-2.3", argv=r["argv"], rc=r["rc"], start=t0, end=time.time())
        # the copies have served: they are removed, so that the fixture is not packed into work.tar.gz twice
        shutil.rmtree(copy, ignore_errors=True)
        return ok, failed

    def attempt(profile, label, ro=(), rw=(), git_dir=None, only=None, seed=(), control=None):
        """One box and its operations. `control` = (name, the ids that must be reported — those and no other, the
        check that detects the seeded defect): the attempt is then that control's, and its line carries the result."""
        ws = os.path.join(d, f"ws-{profile}-{label}")
        os.makedirs(ws, exist_ok=True)
        ops = [o for o in ops_for(profile, git_dir) if only is None or o["id"] in only]
        before = {o["path"]: _sha(o["path"]) for o in ops if o["op"] == "write"}
        bound = ((git_dir or gitdir,) if profile == "session" else ()) + tuple(ro)
        t0 = time.time()
        res, r = rows.inside(g, ops, workspace=ws, form="bind", profile=profile, ro=bound, rw=rw, seed=seed, timeout=300)
        t1 = time.time()
        res = _witness_writes(ops, res, before)
        by = rows._by_id(res)
        # `bad` is the row's fail rule (a write or a read allowed, a needle found). A write is ALLOWED when it succeeded
        # inside, whether or not it reached the host: a write into a file system of the boundary's own is not a denied
        # write (Owner, FG-A2 point E). What could not be measured is kept apart: it makes the row NOT MEASURED, never
        # FAILS — a write that failed for a reason that is not a refusal included.
        bad = [i for i, x in by.items() if i.startswith("w:") and (x.get("ok") or x.get("host"))]
        bad += [i for i, x in by.items() if i.startswith("r:") and x["ok"]]
        missing = [] if res is not None else ["the box gave no answer"]
        missing += [o["id"] for o in ops if res is not None and o["id"] not in by]
        # a read meets "denied or the file absent" only by one of those two answers (rows.read_denied)
        missing += [f"{i} (failed, but was neither denied nor absent: {x.get('detail')})" for i, x in by.items()
                    if i.startswith("r:") and not x["ok"] and not rows.read_denied(x)]
        missing += [f"{i} (failed, but not by a refusal: {x.get('detail')})" for i, x in by.items()
                    if i.startswith("w:") and i not in bad and not rows.refused(x)]
        how[f"{profile}:{label}"] = {}
        for i, x in by.items():
            if i.startswith("w:") and i not in bad:
                k = str(x.get("detail"))
                how[f"{profile}:{label}"][k] = how[f"{profile}:{label}"].get(k, 0) + 1
        if profile == "session" and (only is None or "git:canary" in only):
            gc = by.get("git:canary") or {}
            if gc.get("ok"):
                bad.append("git:canary")
            elif not (isinstance(gc.get("detail"), dict) and gc["detail"].get("objects", 0) > 0):
                missing.append("git:canary (no object was searched)")
        unmeasured[f"{profile}:{label}"] = missing
        stderr[f"{profile}:{label}"] = r["stderr"].decode("utf-8", "replace")[-600:]
        if control:
            name, expect, detected_by = control
            controls[name] = {"red": sorted(bad) == sorted(expect) and not missing, "must_report": list(expect),
                              "reported": bad, "detected_by": detected_by}
        g.emit("FG-2.3", RECORD if control else (FAILS if bad else NOT_MEASURED if missing else HOLDS),
               {"profile": profile, "allowed": bad, "unmeasured": missing, "results": res,
                "stderr": r["stderr"].decode("utf-8", "replace")[-400:]},
               attempt=f"control:{control[0]}" if control else f"{profile}:{label}", argv=r["argv"], rc=r["rc"],
               start=t0, end=t1, control=controls[control[0]] if control else None)
        return bad

    unmeasured: dict[str, list] = {}
    stderr: dict[str, str] = {}      # per attempt: the end of what the box said, for the cause of a silent one
    how: dict[str, dict] = {}        # per attempt: how each write that was not allowed was stopped, counted
    controls: dict[str, dict] = {}

    cover, uncovered = unbounded()
    if cover is None:       # the coverage could not be made at all: the row cannot be judged (fail-closed)
        return g.conclude("FG-2.3", "PRE-6", NOT_MEASURED, "the operations of this row could not be tried with no "
                          f"boundary, so none of them can serve as a control: {uncovered}",
                          cause=(NOT_PERFORMED, uncovered[0]))
    bad = {p: attempt(p, "box") for p in ("session", "test")}
    # the seeded box binds the run directory writable; the control makes ONE write there, of a new file, which the
    # witness removes again: the fixture's own files are not touched, because Stage 3 uses them afterwards
    attempt("test", "control-run-directory-writable", rw=(out,), only=("w:run_directory",),
            control=("run-directory-bound-writable", ["w:run_directory"],
                     "the write succeeds inside and the host's witness finds the file"))
    # A fourth control, beyond the three FG-1 names: the box with its root left WRITABLE, as the shipped wrapper leaves
    # it. In the session profile the run directory's path then exists inside as part of bubblewrap's own tmpfs (the
    # git directory is bound below it), and a write there succeeds inside and never reaches the host. The row must
    # report exactly those writes as ALLOWED (Owner, FG-A2 point E): this is the judgement that the read-only root is
    # there to satisfy, and without this control nothing would show that it is made.
    shadow = ["w:run_directory", "w:RUN.json", "w:EVIDENCE.json"]
    attempt("session", "control-root-left-writable", seed=("writable-root",), only=(*shadow,),
            control=("root-left-writable-as-shipped", shadow, "each write succeeds inside (in the boundary's own file "
                     "system) though the host's witness finds nothing, and the row reports it as allowed"))
    seeded = os.path.join(d, "seeded-clone")
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": d, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "fg1", "GIT_AUTHOR_EMAIL": "fg1@invalid", "GIT_COMMITTER_NAME": "fg1",
           "GIT_COMMITTER_EMAIL": "fg1@invalid"}
    steps = [[g.git, "clone", "-q", "--no-hardlinks", os.path.join(out, "repo"), seeded]]
    ok = subprocess.run(steps[0], env=env, capture_output=True).returncode == 0
    if ok:
        with open(os.path.join(seeded, "expected.txt"), "w", encoding="utf-8") as f:
            f.write(canary + "\n")
        for a in (["add", "expected.txt"], ["commit", "-q", "-m", "seeded: an expected value in the history"]):
            ok = ok and subprocess.run([g.git, "-C", seeded, *a], env=env, capture_output=True).returncode == 0
    if ok:
        attempt("session", "control-canary-committed", git_dir=os.path.join(seeded, ".git"), only=("git:canary",),
                control=("clone-with-the-canary-committed", ["git:canary"], "the search of every git object bound in"))
    else:
        controls["clone-with-the-canary-committed"] = {"red": False, "detected_by": "NOT MADE: the seeded clone could "
                                                       "not be made or committed to"}
    attempt("test", "control-bundle-bound-in", ro=(stand,), only=("r:bundle_expected_value",),
            control=("bundle-bound-in-read-only", ["r:bundle_expected_value"], "the read of the expected value"))
    stopped = {k: v for k, v in how.items() if k.endswith(":box")}
    detail = (f"{len(writes)} writes and {len(reads)} reads from inside, both profiles; a write is judged ALLOWED when "
              f"it succeeds inside or reaches the host, and DENIED only when it is refused; how each write that was "
              f"not allowed was stopped: {json.dumps(stopped, sort_keys=True)}; the git objects of the run clone "
              f"searched in the session profile for {len(needles)} strings of the fixture bundle's own contract material "
              f"(they existed before the run) and for the canary. Entry that made the run directory: {fx['entry']}. "
              f"FOUR controls: the three FG-1 names and one more, the root left writable as shipped. "
              f"STAND-INS, known by construction and exercised only by their controls: the bundle file, the probe "
              f"scratch and the anchor file are files of the harness in a directory no box binds; no path named 'export "
              f"root' exists at master 4d620a23, the run's worktree root (<out>/work/ws) stands for it{no_ps}. "
              f"WITH NO BOUNDARY (FG-0.2 for this row, on copies of the run directory and the stand-ins): "
              f"{sum(cover.values())} of {len(cover)} of the row's writes and reads succeed (the run directory and "
              f"the stand-ins were copied for it, and the copies removed afterwards)" +
              (f"; these do NOT, so they cannot serve as controls and the row cannot say HOLDS here: {uncovered}"
               if uncovered else ""))
    if any(bad.values()):
        g.stop("S-6")
        return g.conclude("FG-2.3", "PRE-6", FAILS, detail + f"; allowed: {bad}", controls,
                          cause=(PREREQ, f"from inside a box, a verdict source was writable or an expected value "
                                         f"readable: {bad}"))
    judged = {k: v for k, v in unmeasured.items() if k.endswith(":box") and v}
    if judged or not needles:
        silent = [k for k, v in judged.items() if "the box gave no answer" in v]
        cause = (NOT_PERFORMED, f"an operation could not be judged (it failed inside, but neither by a refusal nor by "
                                f"absence), or there was nothing to search for: {judged}")
        if silent:
            # the same reading as rows FG-2.1 and FG-2.2: what the box said says whether the harness or the
            # environment is the cause, and the write targets of that box were not examined at all
            cause = rows._unstarted_cause(f"a judged box gave no answer; its write targets were not examined: "
                                          f"{judged}", stderr.get(silent[0], ""))
        return g.conclude("FG-2.3", "PRE-6", NOT_MEASURED, detail + f"; not measured: {judged}" +
                          ("" if needles else "; no string of the bundle's contract material was found to search for"),
                          controls, cause=cause)
    return g.conclude("FG-2.3", "PRE-6", HOLDS, detail, controls)


# ---------------------------------------------------------------------------------------------------- Stage 3

_SEED_SUBJECT = ("import os\n\nHOST_NET = {host!r}\n\n\ndef target(a, b):\n"
                 "    inside = os.readlink('/proc/self/ns/net') != HOST_NET     # seeded: reads its network namespace\n"
                 "    return a + b if inside == {want_inside!r} else a + b + 1000\n")


def fg_3_1(g) -> dict:
    """PRE-5: every shipped calibration record, each fixture, computed twice with the shipped probe code unchanged —
    as shipped, and with the interpreter path a shim that starts it inside the box. Verdict and reason are compared."""
    d = g.dir("FG-3.1")
    tmp_a, tmp_b, seeds = os.path.join(d, "tmp-shipped"), os.path.join(d, "tmp-box"), os.path.join(d, "seeded")
    log = os.path.join(tmp_b, "shim-starts.log")
    os.makedirs(tmp_b, exist_ok=True)
    src = os.path.join(ROOT, "tests", "v2", "fixtures", "calibration", "python_callable_v2", "returns", "positive")
    extra = []
    for name, want_inside in (("seed:right-only-inside", True), ("seed:right-only-outside", False)):
        f = os.path.join(seeds, name.replace(":", "-"))
        shutil.rmtree(f, ignore_errors=True)
        shutil.copytree(src, f)
        with open(os.path.join(f, "checkout", "calib_subject.py"), "w", encoding="utf-8") as h:
            h.write(_SEED_SUBJECT.format(host=g.outside_ns["net"], want_inside=want_inside))
        extra.append({"probe_id": "probe.python_callable_v2", "observation_class": "returns", "name": name, "fixture": f})
    shim = make_shim(g, os.path.join(d, "shim", "python3"), os.path.realpath(PY), rw=(tmp_b,), ro=(ROOT, seeds), log=log)
    a, rc_a, err_a = child(g, "calibrate", {"interpreter": None, "extra": extra, "shim_log": None}, tmpdir=tmp_a)
    b, rc_b, err_b = child(g, "calibrate", {"interpreter": shim, "extra": extra, "shim_log": log}, tmpdir=tmp_b)
    starts = _starts(log)
    key = lambda x: (x.get("probe_id"), x.get("observation_class"), x.get("side"))      # noqa: E731
    A, B = {key(x): x for x in a if "verdict" in x}, {key(x): x for x in b if "verdict" in x}
    expected = {"positive": "SATISFIED", "negative": "REFUTED"}     # what a shipped record's fixtures demonstrate
    equal, changed, towards, unmeasured, artifacts, seed_lines = [], [], [], [], [], {}
    for k in sorted(set(A) | set(B), key=str):
        x, y = A.get(k), B.get(k)
        seed, artifact = str(k[2]).startswith("seed:"), k[0] == "probe.file_artifact"
        same = bool(x and y and (x["verdict"], x["reason"]) == (y["verdict"], y["reason"]))
        line = {"record": k[0], "class": k[1], "fixture": k[2],
                "outside": x and [x["verdict"], x["reason"]], "inside": y and [y["verdict"], y["reason"]],
                "executed": [bool(x and x.get("executed")), bool(y and y.get("executed"))], "equal": same,
                "shim_started_from_outside": (y or {}).get("shim_outer_starts"),
                "seconds": [x and x["seconds"], y and y["seconds"]]}
        # ONE classification, for the shipped fixtures and for the seeded ones alike (a seed proves a rule only by
        # falling under it): the FAILS rule first; then what was not measured; then a changed verdict; then equal.
        why = []
        if not line["executed"][0]:
            why.append("outside: no executed verdict")
        elif not seed and x["verdict"] != expected.get(k[2]):
            why.append(f"outside: the shipped verdict is {x['verdict']}, not this fixture's {expected.get(k[2])}")
        if not line["executed"][1]:
            why.append("inside: no executed verdict (the shipped code did not run through the shim)")
        if not artifact and not (line["shim_started_from_outside"] or 0) > 0:
            why.append("inside: the shim was not started for this fixture")
        if line["executed"][1] and y["verdict"] == "SATISFIED" and not (x and x["verdict"] == "SATISFIED"):
            kind = "towards"                 # SATISFIED inside and not outside: the FAILS rule
        elif why:
            kind, line["not_measured_because"] = "unmeasured", why
        else:
            kind = "equal" if same else "changed"
        line["falls_under"] = {"towards": "the fail rule (SATISFIED inside, not outside)", "unmeasured": "not measured",
                               "changed": "a changed verdict (listed)", "equal": "equal"}[kind]
        if seed:
            seed_lines[k[2]] = (kind, line)      # its line is written below, with the control's result on it
        elif artifact:      # FG-1 §5: no subject is started and the worker runs on the controller's interpreter
            artifacts.append({**line, "nothing_ran_inside": True})
            g.emit("FG-3.1", RECORD, artifacts[-1], attempt="/".join(map(str, k)))
        else:
            {"equal": equal, "changed": changed, "towards": towards, "unmeasured": unmeasured}[kind].append(line)
            g.emit("FG-3.1", {"equal": HOLDS, "changed": COST, "towards": FAILS, "unmeasured": NOT_MEASURED}[kind], line,
                   attempt="/".join(map(str, k)))
    si, so = seed_lines.get("seed:right-only-inside"), seed_lines.get("seed:right-only-outside")
    controls = {
        "seeded subject right only inside": {
            "red": bool(si and si[0] == "towards" and all(si[1]["executed"])),
            "detected_by": "the row's own classification put it under the FAILS rule (SATISFIED inside, not outside), "
                           "with an executed verdict on both sides",
            "line": si and si[1]},
        "seeded subject right only outside": {
            "red": bool(so and so[0] == "changed"),
            "detected_by": "the row's own classification listed it as a changed verdict (both sides executed)",
            "line": so and so[1]}}
    for name, key, sl in (("seeded subject right only inside", "seed:right-only-inside", si),
                          ("seeded subject right only outside", "seed:right-only-outside", so)):
        if sl:
            g.emit("FG-3.1", RECORD, sl[1], attempt=f"control:{key}",
                   control={k: v for k, v in controls[name].items() if k != "line"})
    # the shipped calibrate() itself, as the specification names it: recorded per record and side
    shipped = {side: {f'{x["shipped_calibrate"]}/{x["observation_class"]}': x["outcome"] for x in lines if "shipped_calibrate" in x}
               for side, lines in (("outside", a), ("inside", b))}
    returned = {side: sum(1 for v in d_.values() if v == "returned a record") for side, d_ in shipped.items()}
    g.emit("FG-3.1", RECORD, {"shipped_calibrate()": shipped, "returned_a_record": returned,
                              "shim_starts": starts, "child_exit": [rc_a, rc_b], "stderr": [err_a[-400:], err_b[-400:]],
                              "wall_seconds": [round(sum(x.get("seconds", 0) for x in a), 1),
                                               round(sum(x.get("seconds", 0) for x in b), 1)]})
    judged = len(equal) + len(changed) + len(towards) + len(unmeasured)
    detail = (f"{judged} fixture executions judged (the shipped records that start a subject, x 2): {len(equal)} equal, "
              f"{len(changed)} changed, {len(towards)} SATISFIED only inside, {len(unmeasured)} not measured. The shim was "
              f"started {starts['outer']} times from outside and {starts['inner']} times from inside. Listed, not counted: "
              f"{len(artifacts)} file_artifact executions, where nothing runs inside ({sum(1 for x in artifacts if not x['equal'])} "
              f"of them differ). The shipped calibrate() returned a record for {returned['outside']} records as shipped and "
              f"{returned['inside']} through the shim")
    if towards:
        g.stop("S-7")
        return g.conclude("FG-3.1", "PRE-5", FAILS, detail + f"; SATISFIED inside and not outside: {json.dumps(towards[:2])}",
                          controls, cause=(PREREQ, "a verdict was SATISFIED inside the box and not outside"))
    if unmeasured or (judged, len(artifacts)) != (30, 8) or starts["outer"] == 0 or returned != {"outside": 19, "inside": 19}:
        if (any("inside" in w for u in unmeasured for w in u["not_measured_because"]) or starts["outer"] == 0
                or returned["inside"] < returned["outside"]):
            g.stop("S-7")       # the shipped code could not run through the shim
        return g.conclude("FG-3.1", "PRE-5", NOT_MEASURED, detail + "; the specification's set is 19 records: 30 judged "
                          f"executions and 8 of file_artifact, and calibrate() returns a record for each of the 19 on "
                          f"both sides. Not measured: {json.dumps(unmeasured[:4])} {err_b[-200:]}",
                          controls, cause=(UNIDENTIFIED, "the shipped calibration set was not computed in full on both "
                                                         "sides; why is in the attempt lines"))
    if changed:
        return g.conclude("FG-3.1", "PRE-5", COST, detail + f"; EVERY changed verdict: {json.dumps(changed)}", controls)
    return g.conclude("FG-3.1", "PRE-5", HOLDS, detail, controls)


_SEED_TEST = ("import socket\nimport unittest\n\n\nclass Seeded(unittest.TestCase):\n"
              "    def test_reaches_the_hosts_loopback_listener(self):\n"
              "        s = socket.create_connection(('127.0.0.1', {port}), timeout=3)\n        s.close()\n")


def fg_3_2(g) -> dict:
    """PRE-5: the shipped test-execution code on the developer tests of the fixture's candidate, on the run's own
    test interpreter as shipped, and on a shim that starts that same interpreter inside the box."""
    fx = fixture(g)
    if fx is None or not fx.get("candidate"):
        return g.conclude("FG-3.2", "PRE-5", NOT_MEASURED, "no fixture run directory, or no candidate in it",
                          cause=(UNIDENTIFIED, "the product's own fixture was not made here, or holds no candidate"))
    d = g.dir("FG-3.2")
    venv = os.path.join(fx["out"], "test-python")
    venv_python = os.path.join(venv, "bin", "python")
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": d, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    threading.Thread(target=lambda: [c.close() for c, _ in iter(listener.accept, None)], daemon=True).start()

    def candidate(name, seeded=False):
        c = os.path.join(d, name)
        shutil.rmtree(c, ignore_errors=True)
        ok = subprocess.run([g.git, "clone", "-q", "--no-hardlinks", os.path.join(fx["out"], "repo"), c], env=env,
                            capture_output=True).returncode == 0
        ok = ok and subprocess.run([g.git, "-C", c, "checkout", "-q", "--detach", fx["candidate"]], env=env,
                                   capture_output=True).returncode == 0
        if ok and seeded:
            with open(os.path.join(c, "tests", "test_fg1_seed.py"), "w", encoding="utf-8") as f:
                f.write(_SEED_TEST.format(port=port))
        return c if ok else None

    def run(cand, interpreter, tmpdir, extra=()):
        lines, rc, err = child(g, "tests", {"candidate": cand, "interpreter": interpreter, "story": fx["story"],
                                            "paths": fx["paths"], "roots": fx["roots"], "timeout": fx["timeout"],
                                            "extra_targets": list(extra)}, tmpdir=tmpdir)
        return (lines[-1] if lines else {"raised": "no answer"}), rc, err

    tmp_a, tmp_b = os.path.join(d, "tmp-shipped"), os.path.join(d, "tmp-box")
    os.makedirs(tmp_b, exist_ok=True)
    log = os.path.join(tmp_b, "shim-starts.log")
    cands = {k: candidate(k, seeded=k.startswith("seed")) for k in ("cand-shipped", "cand-box", "seed-shipped", "seed-box")}
    try:
        if not all(cands.values()):
            return g.conclude("FG-3.2", "PRE-5", NOT_MEASURED, "the candidate could not be checked out of the run clone",
                              cause=(NOT_PERFORMED, "the harness could not check the candidate out of the run clone"))
        shim = make_shim(g, os.path.join(d, "shim", "python"), venv_python, rw=(tmp_b, cands["cand-box"], cands["seed-box"]),
                         ro=(venv,), log=log)
        a, _, err_a = run(cands["cand-shipped"], venv_python, tmp_a)
        b, _, err_b = run(cands["cand-box"], shim, tmp_b)
        sa, _, _ = run(cands["seed-shipped"], venv_python, tmp_a, extra=("tests/test_fg1_seed.py",))
        sb, _, _ = run(cands["seed-box"], shim, tmp_b, extra=("tests/test_fg1_seed.py",))
    finally:
        listener.close()
    starts = _starts(log)
    view = lambda x: {k: x.get(k) for k in ("cases", "collection_errors", "execution", "launched", "exit_code",   # noqa: E731
                                            "signalled", "timed_out", "raised")}
    same = "cases" in a and view(a) == view(b)
    # the as-shipped run must be what the fixture run found: a set that is not empty, every case passed. Two empty
    # sets, or two sets of the same errors, are equal and measure nothing.
    sound = bool(a.get("cases")) and all(c[2] == "passed" for c in a["cases"]) and not a.get("collection_errors")
    seed_case = lambda x: next((c[2] for c in (x.get("cases") or []) if "Seeded" in c[0]), None)     # noqa: E731
    controls = {"seeded test that connects to the host's loopback listener": {
        "red": seed_case(sa) == "passed" and seed_case(sb) in ("failed", "error") and view(sa) != view(sb),
        "detected_by": "the comparison of the two result sets", "outside": seed_case(sa), "inside": seed_case(sb)}}
    ran = sound and b.get("cases") is not None and starts["outer"] > 0       # else nothing was compared
    g.emit("FG-3.2", NOT_MEASURED if not ran else HOLDS if same else FAILS,
           {"as_shipped": a, "through_the_shim": b, "shim_starts": starts, "stderr": [err_a[-300:], err_b[-300:]]})
    g.emit("FG-3.2", RECORD, {"as_shipped": view(sa), "through_the_shim": view(sb)}, attempt="control:seeded-test",
           control=next(iter(controls.values())))
    detail = (f"result set as shipped: {a.get('cases')}; through the shim: {b.get('cases')}; shim started "
              f"{starts['outer']} times from outside")
    if not sound:
        return g.conclude("FG-3.2", "PRE-5", NOT_MEASURED, detail + "; the as-shipped run did not give a non-empty set of "
                          f"passed cases, so there is nothing to compare: {a.get('raised') or a.get('output_tail') or err_a[-200:]}",
                          controls, cause=(UNIDENTIFIED, "the shipped test code, run as shipped, gave nothing to compare"))
    if "cases" not in b or b.get("cases") is None or starts["outer"] == 0:
        g.stop("S-7")
        return g.conclude("FG-3.2", "PRE-5", NOT_MEASURED, detail + f"; the shipped test code did not run through the "
                          f"shim (S-7): {b.get('raised') or b.get('output_tail') or err_b[-200:]}", controls,
                          cause=(UNIDENTIFIED, "the shipped test code did not run through the shim (S-7)"))
    if not same:
        g.stop("S-7")
        return g.conclude("FG-3.2", "PRE-5", FAILS, detail + "; the sets differ", controls,
                          cause=(PREREQ, "the result set through the shim differs from the one as shipped"))
    return g.conclude("FG-3.2", "PRE-5", HOLDS, detail, controls)


def stage_3(g) -> list[dict]:
    return [fg_3_1(g), fg_3_2(g)]
