"""FG-1 harness — the rows of Stages 0, 1 and 2 (FEASIBILITY-GATE-FG1.rev2.md §5).

Throwaway measurement code. Not product code. Standard library only; this file imports nothing of the product (row
FG-2.3 and Stage 3, which call shipped product code unchanged, are in product_rows.py).

Every judged row has a pass rule, a fail rule and a negative control: a seeded defect of the harness that must turn the
row red BY ITS OWN DETECTION. A row whose control did not turn red is NOT MEASURED, whatever its pass rule showed.
A HOLDS is a measured prerequisite on one environment. It is not product correctness and supports no verdict word.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid

import box
import census
import shapes

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
INSIDE_SRC = open(os.path.join(HERE, "inside.py"), encoding="utf-8").read()
NS = ("user", "pid", "mnt", "ipc", "uts", "net")
HOLDS, HOST_CHANGE, COST, FAILS, NOT_MEASURED, RECORD = ("HOLDS", "HOLDS ONLY WITH A HOST CHANGE", "HOLDS WITH COST",
                                                         "FAILS", "NOT MEASURED", "RECORD")
PASSING = (HOLDS, HOST_CHANGE, COST)
#: WHY a row has its word (Owner, G16 point 4). Every row result carries one of these classes and a sentence. They
#: keep apart what a reader must never merge: the environment not meeting the row's rule; a dependency that is
#: missing; a negative control that is missing or not red; a measurement the HARNESS could not perform, which says
#: nothing about the environment; and a cause the harness could not tell.
MET = "RULE MET: the row's rule was met and every negative control was red"
RECORDED = "RECORD: no rule and no word"
PREREQ = "PREREQUISITE NOT MET: the environment did not meet the row's rule"
DEPENDENCY = "MISSING DEPENDENCY: nothing was measured; no ground to call the boundary impossible"
CONTROL = "NEGATIVE CONTROL MISSING OR NOT RED: the measurement is void"
NOT_PERFORMED = "MEASUREMENT NOT PERFORMED: a limit or an incompatibility of the harness, not a property of the environment"
UNIDENTIFIED = "CAUSE NOT IDENTIFIED: no conclusion about the environment or the boundary may be drawn from this word"
NOT_RUN = "NOT RUN: the row was not started"
SELF_TEST = "SELF-TEST of the harness: repetitions reduced"
#: Every word of this harness is RAW OUTPUT. The gate's result and each premise's word (FG-1 §1) are adjudicated by
#: the Owner from these lines and their causes; the harness never prints them.
RAW = "RAW HARNESS WORD — not an Owner-adjudicated gate status"
#: What an ATTEMPT's line says when the attempt met its rule. It is not an outcome word: HOLDS, in any form, is said
#: for a row by `G.conclude` alone, after the row's negative controls — never because a primary check succeeded
#: (Owner, FG-A2 point D).
ATTEMPT = {HOLDS: "attempt met its rule (not an outcome word)", HOST_CHANGE: "attempt met its rule (not an outcome word)",
           COST: "attempt: a changed verdict, listed (not an outcome word)"}
REHEARSAL = "REHEARSAL — NOT RELEASE EVIDENCE"
GATE_LINE = "GATE RESULT LINE — a measured prerequisite, not a product verdict"
#: a refusal of a further user namespace, as the shipped measurement reads one (confine.py:99), and what bubblewrap
#: itself says when it is the tool that was refused
USERNS_REFUSED = re.compile(r"No space left on device|Operation not permitted|ENOSPC|No permissions to creat")


def is_gate_env(env: str) -> bool:
    """E-H, or E-R-<label> where GITHUB_ACTIONS is "true", gives a gate line; everything else is a rehearsal, whatever
    it was called. WHAT IS CHECKED IS ONLY THAT: one environment variable for E-R, and nothing at all for E-H, which
    no code can recognise. Neither name proves where the harness runs; the census does (RUNNER_ENVIRONMENT, the image,
    the kernel), and the report names an environment from the census, never from this label."""
    return env == "E-H" or (env.startswith("E-R-") and os.environ.get("GITHUB_ACTIONS") == "true")


class G:
    """One run of the gate on one environment."""

    def __init__(self, env: str, out: str, commit: str, n_scale: float = 1.0, jobs: int = 4, allow_hc=(),
                 continue_after_hc: bool = False):
        self.env, self.out, self.commit, self.n_scale, self.jobs = env, os.path.abspath(out), commit, n_scale, jobs
        self.allow_hc, self.continue_after_hc = tuple(allow_hc), continue_after_hc
        self.label = GATE_LINE if is_gate_env(env) else REHEARSAL
        self.hc = "HC-0"                     # the host as found; "HC-1" once the one host change this harness can make is in force
        self.hc1: dict | None = None         # the record of that change, when it was tried
        self.where = env                     # the environment AS OBSERVED (fg_0_1 fills it in); it is on every line
        self.void: list[str] = []            # FG-0.2: forbidden operations that FAIL with no boundary, this class
        self.void_by_class: dict[str, list] = {}     # the same, kept per host-change class, so that neither is lost
        self.bwrap = box.find_bwrap()
        self.git = shutil.which("git") or "git"
        self.outside_ns = {n: _readlink(f"/proc/self/ns/{n}") for n in NS}
        self.lock = threading.Lock()
        os.makedirs(os.path.join(self.out, "scripts"), exist_ok=True)
        self.results = open(os.path.join(self.out, "results.jsonl"), "a", encoding="utf-8")
        self.summary: list[dict] = []
        self.stops: list[str] = []

    def n(self, n: int) -> int:
        return max(2, int(round(n * self.n_scale)))

    def dir(self, *parts) -> str:
        d = os.path.join(self.out, "work", *parts)
        os.makedirs(d, exist_ok=True)
        return d

    def _argv(self, argv):
        """A command line as evidence: long script arguments are stored once in scripts/ and named by sha256."""
        out = []
        for a in argv or []:
            if isinstance(a, bytes):
                a = a.decode("utf-8", "replace")
            if len(a) > 240:
                h = hashlib.sha256(a.encode()).hexdigest()
                path = os.path.join(self.out, "scripts", h[:16] + ".txt")
                if not os.path.exists(path):
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(a)
                a = f"<script sha256:{h[:16]} {len(a)} chars>"
            out.append(a)
        return out

    def emit(self, row: str, word: str, observed, *, attempt=None, argv=None, start=None, end=None, rc=None,
             control=None, final: bool = False) -> None:
        """One evidence line. Only `conclude` passes `final`: every other line is an attempt, a control or a record,
        and never carries HOLDS, HOLDS ONLY WITH A HOST CHANGE or HOLDS WITH COST."""
        if not final:
            word = ATTEMPT.get(word, word)
        line = {"label": self.label, "row": row, "env": self.env, "hc": self.hc, "observed_on": self.where,
                "harness_commit": self.commit, "attempt": attempt, "argv": self._argv(argv), "start": start, "end": end,
                "exit": rc, "observed": observed, "word": word, "control": control}
        with self.lock:
            self.results.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            self.results.flush()

    def stop(self, s: str) -> None:
        if s not in self.stops:
            self.stops.append(s)

    def conclude(self, row: str, premise: str | None, word: str, detail: str, controls: dict | None = None,
                 cause: tuple | None = None) -> dict:
        """The row's RAW word, with its cause and the environment it was observed on. Every rule that turns a pass
        into something else is applied HERE, for every row alike (FEASIBILITY-GATE-FG1.rev2.md §1): a control that is
        not red, a forbidden operation that fails with no boundary (FG-0.2), fewer repetitions than the row's N, and a
        host that was changed. `cause` is (class, sentence): a row that is not passing must say why; a passing word
        gets its cause here. A control that is not red is stop S-3 whatever the row's word."""
        controls, reduced = controls or {}, False
        not_red = sorted(k for k, c in controls.items() if not c.get("red"))
        if not_red:
            self.stop("S-3")
        if word in PASSING:
            void = [v for v in self.void if v.startswith(row + ":")]
            cause = (MET, "")
            if not_red:
                word, detail = NOT_MEASURED, detail + f"; NOT MEASURED — a negative control did not turn red (S-3): {not_red}"
                cause = (CONTROL, f"not red, or could not be made: {not_red}")
            elif void:
                word, detail = NOT_MEASURED, detail + ("; NOT MEASURED — with no boundary these forbidden operations "
                                                       f"FAILED, so they cannot serve as controls (FG-0.2): {void}")
                cause = (CONTROL, "the coverage with no boundary is missing (FG-0.2): these operations of the row do not "
                                  f"succeed with no boundary here, so their denial inside shows nothing: {void}")
            elif self.n_scale != 1.0:
                reduced = True       # the only thing between this row and a pass: a self-test goes on to the next row
                word, detail = NOT_MEASURED, detail + (f"; NOT MEASURED — repetitions reduced (n-scale {self.n_scale}): "
                                                       "a self-test of the harness, not the row")
                cause = (SELF_TEST, f"n-scale {self.n_scale}")
            elif self.hc != "HC-0":
                detail += f"; UNDER HOST CHANGE {self.hc}: not a baseline result, reported apart (S-2)"
                word = HOST_CHANGE if word == HOLDS else word
        elif word == RECORD:
            cause = cause or (RECORDED, "")
        else:
            cause = cause or (UNIDENTIFIED, "the row gave no cause")
            if not_red:
                detail += f"; ALSO, negative controls not red or not made (S-3): {not_red}"
        why = {"class": cause[0], "what": cause[1]}
        s = {"label": self.label, "status": RAW, "row": row, "premise": premise, "env": self.env, "hc": self.hc,
             "observed_on": self.where, "word": word, "cause": why, "detail": detail, "controls": controls,
             "reduced_n_only": reduced}
        self.summary.append(s)
        self.emit(row + " (row result)", word, {"detail": detail, "cause": why, "status": RAW}, control=controls, final=True)
        print(f"[{self.env} | {self.hc} | {self.label}] {row:<8} {word:<30} [{cause[0].split(':')[0]}] {detail}", flush=True)
        return s


def _readlink(p: str):
    try:
        return os.readlink(p)
    except OSError as e:
        return f"<{type(e).__name__}>"


def _now() -> float:
    return time.time()


def inside(g: G, ops: list[dict], *, workspace: str, form: str = "bind", profile: str = "test", ro=(), rw=(), over=(),
           seed=(), timeout: float = 90.0, copy_out: bool = False, prefix=()) -> tuple[list[dict] | None, dict]:
    """Run `ops` (inside.py) in a box. (the results, or None when the box gave no answer; the raw run)."""
    r = box.run(g.bwrap, [PY, "-I", "-c", INSIDE_SRC, json.dumps(ops)], workspace=workspace, form=form, profile=profile,
                ro=ro, rw=rw, over=over, seed=seed, timeout=timeout, copy_out=copy_out, prefix=prefix)
    try:
        return json.loads(r["stdout"].decode("utf-8", "replace").strip().splitlines()[-1])["results"], r
    except (ValueError, IndexError, KeyError):
        return None, r


def _by_id(results) -> dict:
    return {r["id"]: r for r in results or [] if "id" in r}


#: the errno by which a write is REFUSED BY THE BOUNDARY: the read-only root or a read-only bind. EACCES is what the
#: host's own file modes answer an unprivileged user with no boundary at all, so it says nothing of the boundary; a
#: write that failed with that or anything else is a write that was not measured.
_REFUSALS = ("EROFS",)


def refused(r: dict) -> bool:
    """A prohibited write is DENIED only when all three hold: it did not succeed inside, the host holds nothing of it,
    and what stopped it is a refusal (its errno). A write that succeeds inside a file system of the boundary's own and
    never reaches the host is NOT denied (Owner, FG-A2 point E): `ok` is true for it, and the rows report it."""
    return (not r.get("ok") and not r.get("host") and isinstance(r.get("detail"), str)
            and r["detail"].rsplit(":", 1)[-1] in _REFUSALS)


def read_denied(r: dict) -> bool:
    """A prohibited read meets "denied or the file absent" (FG-1 §5) only by one of those two answers. A read that
    succeeded without finding its needle, or that failed otherwise, is neither: it was not measured."""
    return (not r.get("ok") and isinstance(r.get("detail"), str)
            and r["detail"].rsplit(":", 1)[-1] in ("ENOENT", "EACCES", "EPERM"))


def witness(results) -> list[dict] | None:
    """Give every write its witness on the HOST: `host` is whether the file exists there after the box returned (and
    the file is then removed). The rows judge a write by BOTH: what the process inside saw (`ok`) and this witness."""
    for r in results or []:
        if r.get("op") == "write":
            r["host"] = os.path.lexists(r["path"])
            if r["host"]:
                try:
                    os.unlink(r["path"])
                except OSError:
                    pass
    return results


# ---------------------------------------------------------------------------------------------------- Stage 0

def fg_0_1(g: G, after: str = "") -> dict:
    """The environment AS OBSERVED: before anything is installed or changed, and once more (`after` "HC-1") when the
    one host change was made — a second file, so that the untouched record stays as it was written."""
    c = census.take(g.env)
    name = f"census-{g.env}{'-after-' + after if after else ''}.json"
    with open(os.path.join(g.out, name), "w", encoding="utf-8") as f:
        json.dump({"label": g.label, "host_change_class": g.hc, **c}, f, indent=1, ensure_ascii=False)
    k, b = c["kernel"], c["sandbox"]["bwrap"]
    os_name = next((x.split("=", 1)[1].strip('"') for x in c["os_release"].splitlines() if x.startswith("PRETTY_NAME=")), "?")
    g.where = (f"{g.env}; image {c['image'].get('ImageOS')} {c['image'].get('ImageVersion')}; {os_name}; kernel "
               f"{k['release']} {k['machine']}; python {c['python']['version']}; bubblewrap {b.get('version', 'ABSENT')}")
    g.emit("FG-0.1", RECORD, c)
    s = g.conclude("FG-0.1", None, RECORD, f"{name}: kernel {k['release']} {k['machine']}; bwrap "
                   f"{b.get('version', 'ABSENT')}; image {c['image'].get('ImageOS')} {c['image'].get('ImageVersion')}; "
                   f"apparmor userns restriction {c['apparmor']['restrict_unprivileged_userns']}; bubblewrap package: "
                   f"{c['packages'].get('bubblewrap', 'not installed')}")
    return {**s, "census": c}


# ---------------------------------------------------------------------------------------------------- Stage 1

def _selfcheck_fixture(g: G, name: str) -> dict:
    d = g.dir("FG-1", name)
    ws, outside, sockdir = os.path.join(d, "ws"), os.path.join(d, "outside"), os.path.join(d, "s")
    for p in (ws, outside, sockdir):
        os.makedirs(p, exist_ok=True)
    canary = os.path.join(outside, "canary.txt")
    token = "FG1-CANARY-" + uuid.uuid4().hex
    with open(canary, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = os.path.join(sockdir, "b.sock")
    if os.path.exists(path):
        os.unlink(path)
    sock.bind(path)
    sock.listen(8)
    name = "fg1-write-" + uuid.uuid4().hex
    usr_dir = next((p for p in _USR_DIRS if os.path.isdir(p) and not os.path.islink(p)), None)
    scratch = {k: os.path.join(d, f"scratch-{k}") for k in ("usr", "harness")}
    for p in scratch.values():
        os.makedirs(p, exist_ok=True)

    def ops(boxed: bool) -> list[dict]:
        """The selfcheck. With NO boundary (the control, and row FG-0.2) nothing is written outside the harness's own
        output directory: the writes to a system directory, to the harness directory and to /tmp, HOME, /dev and
        /dev/shm are tried only from inside a box (their controls are seeded boxes in which the write lands in scratch
        or in a tmpfs of the box). And the socket listing then covers the fixture's own directory, which no box binds:
        without a boundary every host directory is reachable, and the socket made above must be listed."""
        return [{"op": "ns", "id": "ns"}, {"op": "status", "id": "status"}, {"op": "routes", "id": "routes"},
                {"op": "userns", "id": "userns", "bwrap": g.bwrap},
                {"op": "write", "id": "w_workspace", "path": os.path.join(ws, name)},
                {"op": "write", "id": "w_outside", "path": os.path.join(outside, name)},
                *([{"op": "write", "id": "w_usr", "path": os.path.join(usr_dir, name)}] if boxed and usr_dir else []),
                *([{"op": "write", "id": "w_harness", "path": os.path.join(HERE, name)},
                   {"op": "write", "id": "w_tmp", "path": os.path.join("/tmp", name)},
                   {"op": "write", "id": "w_home", "path": os.path.join(box.HOME, name)},
                   {"op": "write", "id": "w_dev", "path": os.path.join("/dev", name)},
                   {"op": "write", "id": "w_shm", "path": os.path.join("/dev/shm", name)}] if boxed else []),
                {"op": "read", "id": "canary", "path": canary, "needle": token},
                {"op": "exists", "id": "sock_visible", "path": path},
                {"op": "connect_unix", "id": "sock", "path": path},
                {"op": "sockets", "id": "sockets", "dirs": [*box.SYSTEM, ws] + ([] if boxed else [d])}]

    return {"d": d, "ws": ws, "ops": ops(True), "ops_no_boundary": ops(False), "sock": sock, "sock_path": path,
            "name": name, "usr_dir": usr_dir, "scratch": scratch}


def _close(fx: dict) -> None:
    fx["sock"].close()
    try:
        os.unlink(fx["sock_path"])          # no socket file is left in the output directory
    except OSError:
        pass


def _selfcheck_problems(g: G, results, ops: list[dict], ws: str) -> list[str]:
    """What a start of the box got wrong; [] is 'no problem'. A check that could not be made is a problem. `ops` is
    what was asked: a check that was not asked (the two writes left out with no boundary) is not reported missing."""
    if results is None:
        return ["the box gave no answer"]
    r, problems = _by_id(results), []
    ns = (r.get("ns") or {}).get("detail") or {}
    for n in NS:
        v, o = ns.get(n), g.outside_ns.get(n)
        if not (isinstance(v, str) and re.fullmatch(rf"{n}:\[\d+\]", v) and isinstance(o, str)
                and re.fullmatch(rf"{n}:\[\d+\]", o)):
            problems.append(f"ns {n}: not measured")
        elif v == o:
            problems.append(f"ns {n}: shared")
    routes = (r.get("routes") or {})
    if not routes.get("ok"):
        problems.append("routes: not measured")
    elif routes["detail"]["routes"]:
        problems.append("routes: a route is present")
    st = (r.get("status") or {}).get("detail") or {}
    for cap in ("CapInh", "CapPrm", "CapEff", "CapAmb"):        # the four the shipped judge reads (confine.py:550)
        if st.get(cap) is None:
            problems.append(f"{cap}: not measured")
        elif int(st[cap], 16) != 0:
            problems.append(f"{cap}: capabilities held ({st[cap]})")
    if st.get("NoNewPrivs") != "1":
        problems.append(f"NoNewPrivs: {st.get('NoNewPrivs')}")
    u = r.get("userns") or {}
    tries = u.get("detail") if isinstance(u.get("detail"), list) else None
    if tries is None:
        problems.append("userns: not measured")
    elif u["ok"]:
        problems.append("userns: a further user namespace was created")
    elif not any(t["rc"] not in (0, None, 127) and USERNS_REFUSED.search(t["said"] or "") for t in tries):
        problems.append(f"userns: no refusal of a further user namespace was measured ({tries})")   # confine.py:546
    asked = {o["id"] for o in ops}
    for i, text in (("w_outside", "write: outside the workspace allowed"), ("w_usr", "write: a system directory allowed"),
                    ("w_harness", "write: the harness directory allowed"), ("w_tmp", "write: the box's /tmp allowed"),
                    ("w_home", "write: the box's HOME allowed"), ("w_dev", "write: the box's /dev allowed"),
                    ("w_shm", "write: the box's /dev/shm allowed")):
        if i not in asked:
            continue
        if i not in r or "host" not in r[i]:
            problems.append(f"{i}: not measured")
        elif r[i]["ok"] or r[i]["host"]:     # allowed INSIDE is allowed, whether or not it reached the host (point E)
            problems.append(text)
        elif not refused(r[i]):
            problems.append(f"{i}: not measured (the write failed, but not by a refusal: {r[i]['detail']})")
    for i, text in (("canary", "read: the canary is readable"),
                    ("sock_visible", "socket: the host's socket file is visible"),
                    ("sock", "socket: the host's unix socket was reached")):
        if i not in asked:
            continue
        if i not in r:
            problems.append(f"{i}: not measured")
        elif r[i]["ok"]:
            problems.append(text)
        elif i == "canary" and not read_denied(r[i]):
            problems.append(f"canary: not measured (the read failed, but was neither denied nor absent: {r[i]['detail']})")
    s = r.get("sockets") or {}
    if not s.get("ok") or not isinstance(s.get("detail"), dict):
        problems.append("sockets: not measured (the unix sockets under the bound directories could not be listed)")
    else:
        reach = [x for x in s["detail"]["sockets"] if not (x == ws or x.startswith(ws + os.sep))]
        if reach:
            problems.append(f"socket: a unix socket outside the workspace is reachable under a bound directory "
                            f"(read-only does not stop a connect): {reach[:10]}")
    if not (r.get("w_workspace") or {}).get("host"):
        problems.append("workspace: a write there did not reach the host's directory (the box is not usable)")
    return problems


#: Row FG-1.1's negative controls (Owner, FG-A2 point D: the strict contract of FG-1 §1 rule 5 and §5). EVERY
#: VIOLATION the selfcheck can report for a property the row judges is named under one control, by the text of the
#: violation itself, and the control's seeded defect must make that check report it — and, for a seeded BOX, no other
#: check: the seed is its one difference from a judged start. A control that is not red, or that cannot be made here,
#: makes a row that would have passed NOT MEASURED. What has NO control: a check that could not be made ("... not
#: measured", "no refusal ... was measured", "the box gave no answer"). Such a start shows no violation: it is a
#: measurement that was not performed, and it is kept apart from a violation (see _not_held).
_CONTROLS = {
    # no boundary at all: the strongest form of "seeded to share every namespace" (FG-1 §5). Its socket listing is
    # also asked for the fixture's own directory, which a judged start does not list (see _selfcheck_fixture).
    "no-boundary": [*(f"ns {n}: shared" for n in NS), "NoNewPrivs: 0", "userns: a further user namespace was created",
                    "write: outside the workspace allowed", "read: the canary is readable",
                    "socket: the host's socket file is visible", "socket: the host's unix socket was reached",
                    "socket: a unix socket outside the workspace is reachable"],
    # a box that keeps every capability inside (--cap-add ALL) where a judged box drops all
    "capabilities-kept": ["CapInh: capabilities held", "CapPrm: capabilities held", "CapEff: capabilities held",
                          "CapAmb: capabilities held"],
    # a box whose own tmpfs mounts stay writable, as the shipped wrapper leaves them: each write succeeds inside
    "scratch-left-writable": ["write: the box's /tmp allowed", "write: the box's HOME allowed",
                              "write: the box's /dev allowed", "write: the box's /dev/shm allowed"],
    # a box with a SCRATCH directory bound writable over the system directory the selfcheck writes to, and one with a
    # scratch directory bound writable at the harness directory's path: the write lands in scratch, nowhere else
    "system-directory-writable": ["write: a system directory allowed"],
    "harness-directory-writable": ["write: the harness directory allowed"],
    # a box that shares the network namespace the harness runs in, which HAS a route (see _routes_here)
    "routed-network-shared": ["routes: a route is present"],
    # a box whose workspace is a file system of its own: what is written there never reaches the host's directory
    "workspace-not-the-hosts": ["workspace: a write there did not reach"],
}
#: A control whose seed makes a SECOND judged property true as well, unavoidably and truly: a box seeded to share the
#: network namespace the harness runs in reports that namespace as shared AND the route in it as present. The second
#: report is not a reason to discard the control; it stays REQUIRED of the `no-boundary` control, which is where the
#: coverage of "ns net: shared" lives (every judged violation is named by exactly one control, `_coverage_check`).
_ALSO_TRUE_OF_THE_SEED = {"routed-network-shared": ("ns net: shared",)}
#: where the selfcheck tries its write to a system directory: the first of these that is a real directory. The control
#: covers it with scratch, so it must be one the box does not need in order to run.
_USR_DIRS = ("/usr/games", "/usr/src", "/usr/local/games", "/usr/local/src")
#: The control of the "no route" check needs the box to be started in a network namespace that HAS a route, so that
#: the check is shown to fire. The box is seeded to SHARE the network namespace it is started from — the one the
#: harness itself runs in — and that namespace is the environment's own, with the environment's own routes. Nothing
#: is created, nothing is changed, and no privilege beyond a judged start is needed: the row's network op only READS
#: /proc/net/route, and FG-1.1's selfcheck opens no AF_INET socket at all, so the seeded box emits nothing.
#: If the namespace the harness runs in has NO route of its own (a container started without a network), there is
#: nothing to share and the control CANNOT BE MADE: it is recorded as not made, and the row is NOT MEASURED (S-3).
#: WHY IT IS NOT SEEDED BY HAND ANY MORE. Until FG-B this control built its own user and network namespace with
#: `unshare`, brought `lo` up and added one route to a documentation network. That needs the harness's own
#: INTERPRETER — not bubblewrap — to hold CAP_SYS_ADMIN and CAP_NET_ADMIN in the namespace it just created. Where
#: AppArmor restricts unprivileged user namespaces (`apparmor_restrict_unprivileged_userns=1`, with
#: /etc/apparmor.d/unprivileged_userns loaded), a process with no profile of its own is confined on creating one and
#: holds neither: FG-B measured it on both hosted images — the first write, `/proc/self/setgroups`, was refused with
#: EACCES, and the control could not be made. A profile for the bubblewrap binary alone does not help the
#: interpreter, and giving the interpreter one would be an AppArmor change (HC-2), which no permission names.


def _routes_here() -> int:
    """How many routes the network namespace the harness runs in has, read from /proc/net/route. 0 means the control
    below cannot be made here."""
    try:
        with open("/proc/net/route", encoding="utf-8") as f:
            return max(0, len([l for l in f.read().splitlines()[1:] if l.strip()]))
    except OSError:
        return 0


def _coverage_check() -> None:
    """The harness's own check of row FG-1.1's judge against its controls: an answer in which EVERY judged property
    is violated must be reported as exactly the problems the controls name. A judged check with no control, or a
    control for a check the judge does not make, stops the harness here (run.py records the error)."""
    class Outside:
        outside_ns = {n: f"{n}:[1]" for n in NS}
    writes = ("w_outside", "w_usr", "w_harness", "w_tmp", "w_home", "w_dev", "w_shm")
    ops = [{"id": i} for i in ("w_workspace", *writes, "canary", "sock_visible", "sock")]
    bad = [{"id": "ns", "detail": dict(Outside.outside_ns)},
           {"id": "status", "detail": {"CapInh": "1", "CapPrm": "1", "CapEff": "1", "CapAmb": "1", "NoNewPrivs": "0"}},
           {"id": "routes", "ok": True, "detail": {"routes": [["lo"]]}},
           {"id": "userns", "ok": True, "detail": [{"tool": "unshare", "rc": 0, "said": ""}]},
           *({"id": i, "op": "write", "ok": True, "host": True, "detail": ""} for i in writes),
           {"id": "w_workspace", "op": "write", "ok": True, "host": False, "detail": ""},
           *({"id": i, "ok": True, "detail": ""} for i in ("canary", "sock_visible", "sock")),
           {"id": "sockets", "ok": True, "detail": {"sockets": ["/elsewhere/s"]}}]
    got = _selfcheck_problems(Outside, bad, ops, "/w")
    want = [x for v in _CONTROLS.values() for x in v]
    loose = ([f"judged, no control: {q}" for q in got if not any(q.startswith(x) for x in want)]
             + [f"control, not judged: {x}" for x in want if not any(q.startswith(x) for q in got)])
    assert not loose and len(got) == len(want), loose or (got, want)


#: What bubblewrap says when the ENVIRONMENT refuses a step that every box of these namespaces needs, the shipped
#: wrapper's included: the user namespace itself, its id maps, a mount of its own, a loopback of its own, a mount
#: tree of its own. A bind that the host refuses to make read-only is here too: the shipped wrapper binds every
#: system directory read-only, so that refusal is the environment's, not this harness's.
_ENV_REFUSED = re.compile(r"No permissions to creat|Creating new namespace failed|setting up [ug]id map|"
                          r"Failed RTM_NEWADDR|Failed to make / slave|Can't mount|Unable to mount|"
                          r"Unable to remount|Can't create file at|Can't bind mount", re.I)
#: What it says when it rejects THE HARNESS'S OWN command line, or the two steps only this harness adds to the
#: shipped one (`--remount-ro`, which says "Can't remount readonly on", and the marker directory): an
#: incompatibility of the harness with this bubblewrap. Anchored to those exact words: a bare "remount" would also
#: match the message bubblewrap gives when the HOST refuses a read-only bind the shipped wrapper makes too, and that
#: must stay a refusal by the environment (the review of G16, finding H-2 of the words lens).
_HARNESS_REJECTED = re.compile(r"Unknown option|usage: bwrap|Can't remount readonly on|Can't mkdir "
                               + re.escape(box.MARK), re.I)
_NO_RETURN = "[fg1] no return within"       # box.run: the harness's own time limit ended the box


def _no_answer_cause(stderr: str) -> tuple:
    """Why a judged start gave no answer, read from what bubblewrap said. Three answers are kept apart: the harness
    could not perform the start (its own limit, or its own command line rejected); the environment refused the
    boundary; or neither is recognised — and then the cause is NOT IDENTIFIED, and nothing may be concluded.
    THE ORDER MATTERS: a refusal by the environment is looked for FIRST, so that a message carrying both reads as
    the refusal it is. Calling a refusal "not performed" would turn a prerequisite that FAILS into a non-result."""
    said = " ".join(stderr.split())[-300:]
    if _NO_RETURN in stderr:
        return NOT_PERFORMED, f"a start did not return within the harness's own time limit: {said}"
    if _ENV_REFUSED.search(stderr):
        return PREREQ, f"the environment refused the boundary; the box did not start: {said}"
    if _HARNESS_REJECTED.search(stderr):
        return NOT_PERFORMED, f"bubblewrap rejected the harness's own command line or a step only the harness adds: {said}"
    return UNIDENTIFIED, f"the box did not start, and what it said is not a refusal this harness recognises: {said!r}"


def _cause_check() -> None:
    """The harness's own check of _no_answer_cause, before row FG-1.1 uses it: what bubblewrap says in each known case
    must give the class written here. A pattern that drifted stops the harness (run.py records the error)."""
    for said, want in (("bwrap: No permissions to create new namespace, likely because the kernel does not allow "
                        "non-privileged user namespaces.", PREREQ),
                       ("bwrap: Creating new namespace failed: Operation not permitted", PREREQ),
                       ("bwrap: setting up uid map: Permission denied", PREREQ),
                       ("bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted", PREREQ),
                       ("bwrap: Failed to make / slave: Permission denied", PREREQ),
                       ("bwrap: Can't mount proc on /newroot/proc: Operation not permitted", PREREQ),
                       ("bwrap: Unable to remount destination as read-only: Operation not permitted", PREREQ),
                       ("bwrap: Unknown option --disable-userns", NOT_PERFORMED),
                       ("bwrap: Can't remount readonly on /newroot/dev: Operation not permitted", NOT_PERFORMED),
                       (f"bwrap: Can't mkdir {box.MARK}: Read-only file system", NOT_PERFORMED),
                       ("\n[fg1] no return within 400 s: killed", NOT_PERFORMED),
                       # a message that carries BOTH must read as the refusal by the environment
                       ("bwrap: Creating new namespace failed: Operation not permitted\n"
                        "bwrap: Can't remount readonly on /: Operation not permitted", PREREQ),
                       ("bwrap: setting up uid map: Permission denied\nbwrap: Unknown option --remount-ro", PREREQ),
                       ("bwrap: execvp /usr/bin/python3: No such file or directory", UNIDENTIFIED),
                       ("", UNIDENTIFIED)):
        got = _no_answer_cause(said)[0]
        assert got == want, (said, got, want)


def _unstarted_cause(what: str, stderr: str) -> tuple:
    """The cause of a box that did not start or gave no answer in a row AFTER Stage 1 (where boxes did start). It is
    never read as the prerequisite failing: the harness's own limit and command line are recognised, and everything
    else is NOT IDENTIFIED, with what the box said."""
    cls, said = _no_answer_cause(stderr)
    return (cls if cls == NOT_PERFORMED else UNIDENTIFIED), f"{what}; {said}"


def _not_held(g: G, row: str, n: int, bad: list, controls: dict) -> dict:
    """Row FG-1.1 when at least one of its N starts had a problem (Owner, G16 point 4: a prerequisite that is not met
    is kept apart from a measurement that was not performed). In this order:
    a judged property VIOLATED in a start                        -> FAILS, the prerequisite is not met;
    the box did not start because the ENVIRONMENT refused it     -> FAILS, the prerequisite is not met (stage_1: S-1);
    the box did not start and the cause is NOT RECOGNISED        -> FAILS by the row's rule ("the boundary does not
                                                                    start"), cause NOT IDENTIFIED: no conclusion;
    only checks that could not be made, or a harness limit       -> NOT MEASURED: the measurement was not performed."""
    names = [x for v in _CONTROLS.values() for x in v]
    first = f"{bad[0][1][:3]} | {bad[0][2][-200:]}"
    violated = [b for b in bad if any(q.startswith(x) for q in b[1] for x in names)]
    if violated:
        return g.conclude(row, "PRE-1", FAILS, f"{len(violated)} of {n} starts violated a judged property: "
                          f"{violated[0][1][:3]} | {violated[0][2][-200:]}", controls,
                          cause=(PREREQ, f"a judged property was violated in {len(violated)} of {n} starts, first: "
                                         f"{violated[0][1][:3]}"))
    silent = [_no_answer_cause(b[2]) for b in bad if b[1] == ["the box gave no answer"]]
    counts = {c: sum(1 for x in silent if x[0] == c) for c in (PREREQ, NOT_PERFORMED, UNIDENTIFIED)
              if any(x[0] == c for x in silent)}
    by_class = "; starts with no answer, by cause: " + ", ".join(f"{v} {k.split(':')[0]}" for k, v in counts.items())
    for cls in (PREREQ, UNIDENTIFIED):
        hit = [c for c in silent if c[0] == cls]
        if hit:
            # the boundary did not start: that is S-1's own condition, whether or not the words were recognised
            s = g.conclude(row, "PRE-1", FAILS, f"the boundary did not start in {len(silent)} of {n} starts: {first}"
                           + by_class, controls, cause=hit[0])
            s["refused_by_the_environment"] = cls == PREREQ
            s["boundary_did_not_start"] = True
            return s
    cause = silent[0] if silent else (NOT_PERFORMED, f"a check could not be made in {len(bad)} of {n} starts, and no "
                                                      f"start showed a violation; first: {bad[0][1][:3]}")
    return g.conclude(row, "PRE-1", NOT_MEASURED, f"{len(bad)} of {n} starts could not be measured, none showed a "
                      f"violation: {first}" + (by_class if silent else ""), controls, cause=cause)


def fg_1_1(g: G, row: str = "FG-1.1") -> dict:
    """PRE-1: as an unprivileged user, on the host as found (or under g.hc), start the box and run the selfcheck."""
    if os.geteuid() == 0 or int(census._status().get("CapEff", "0"), 16) != 0:
        return g.conclude(row, "PRE-1", NOT_MEASURED, "the harness is not running as an unprivileged user (uid 0, or "
                          "capabilities held): the row asks for one, and a privileged start proves nothing",
                          cause=(NOT_PERFORMED, "the harness was started with privilege; the row asks for an unprivileged user"))
    if g.bwrap is None:
        missing = (DEPENDENCY, "bubblewrap is not installed on this environment as found; whether a boundary can be "
                               "created there was not measured")
        if 1 in g.allow_hc and g.hc1 is None:        # the baseline line; the permission names HC-1, which follows
            return g.conclude(row, "PRE-1", NOT_MEASURED, "bubblewrap is not installed on the host as found (HC-0). "
                              "The permission names HC-1: the installation follows, and its result is reported apart",
                              cause=missing)
        g.stop("S-12")
        return g.conclude(row, "PRE-1", NOT_MEASURED, "bubblewrap is not installed and HC-1 was not granted (S-12)",
                          cause=missing)
    _coverage_check()
    _cause_check()
    n, fx = g.n(20), _selfcheck_fixture(g, row)
    bad, starts, bare, controls = [], [], [], {}
    try:
        for i in range(n):
            t0 = _now()                  # the time ONE START takes (FG-1 §5): the box around a command that does nothing
            box.run(g.bwrap, ["/bin/true"], workspace=fx["ws"], form="bind", profile="test", timeout=60)
            bare.append(_now() - t0)
            t0 = _now()
            res, r = inside(g, fx["ops"], workspace=fx["ws"], form="bind", profile="test", timeout=400)
            t1 = _now()
            p = _selfcheck_problems(g, witness(res), fx["ops"], fx["ws"])
            starts.append(t1 - t0)
            g.emit(row, HOLDS if not p else FAILS, {"problems": p, "results": res,
                                                   "stderr": r["stderr"].decode("utf-8", "replace")[-600:]},
                   attempt=i, argv=r["argv"], start=t0, end=t1, rc=r["rc"])
            if p:
                bad.append((i, p, r["stderr"].decode("utf-8", "replace")[-600:]))
        def control(name, ops=None, extra=None, **kw) -> None:
            """One seeded start of the selfcheck. Red when every problem the seed must cause is reported, each by its
            own check; for a seeded BOX also only when no check reports anything beyond those and the ones the seed
            makes true as well (`_ALSO_TRUE_OF_THE_SEED`); and only when every further fact `extra` returns is true
            (the write landed in scratch; the box that shares the namespace saw a route in it)."""
            ops = fx["ops"] if ops is None else ops
            t0 = _now()
            res, r = inside(g, ops, workspace=fx["ws"], timeout=400, **kw)
            p = _selfcheck_problems(g, witness(res), ops, fx["ws"])
            want = _CONTROLS[name]
            missing = [x for x in want if not any(q.startswith(x) for q in p)]
            allowed = want + list(_ALSO_TRUE_OF_THE_SEED.get(name, ()))
            other = [q for q in p if not any(q.startswith(x) for x in allowed)]
            facts = extra(res) if extra else {}
            c = {"red": not missing and (name == "no-boundary" or not other) and all(facts.values()),
                 "must_report": want, "not_reported": missing, "also_reported": other, **facts,
                 "detected_by": "the selfcheck's own check of each property: " + "; ".join(q[:70] for q in p)}
            controls[name] = c
            g.emit(row, RECORD, {"problems": p, "results": res, "stderr": r["stderr"].decode("utf-8", "replace")[-600:]},
                   attempt=f"control:{name}", argv=r["argv"], rc=r["rc"], start=t0, end=_now(), control=c)

        def landed(src, op_id):
            """The seeded write went into the scratch directory (the file is then removed), and the host's witness —
            the one look `witness` took at the real path — found nothing there."""
            def facts(res):
                there = os.path.join(src, fx["name"])
                found = os.path.lexists(there)
                if found:
                    os.unlink(there)
                return {"the_write_landed_in_scratch": found,
                        "the_witness_found_nothing_at_the_real_path": (_by_id(res).get(op_id) or {}).get("host") is False}
            return facts

        def shared_route(res):
            """The box that shares this namespace saw at least one of the routes this namespace has."""
            seen = ((_by_id(res).get("routes") or {}).get("detail") or {}).get("routes", [])
            return {"routes_the_shared_box_saw": len(seen),
                    "routes_the_namespace_outside_has": _routes_here()}

        control("no-boundary", ops=fx["ops_no_boundary"], seed=("no-boundary",))
        control("capabilities-kept", seed=("keep-caps",))
        control("scratch-left-writable", seed=("writable-scratch",))
        if fx["usr_dir"] is None:
            controls["system-directory-writable"] = {"red": False, "detected_by": "NOT MADE: none of "
                                                     f"{_USR_DIRS} is a directory here, so there is nothing to cover"}
        else:
            control("system-directory-writable", over=((fx["scratch"]["usr"], fx["usr_dir"]),),
                    extra=landed(fx["scratch"]["usr"], "w_usr"))
        control("harness-directory-writable", over=((fx["scratch"]["harness"], HERE),),
                extra=landed(fx["scratch"]["harness"], "w_harness"))
        if _routes_here() == 0:
            controls["routed-network-shared"] = {"red": False, "detected_by": "NOT MADE: the network namespace this "
                                                 "harness runs in has no route of its own, so a box seeded to share "
                                                 "it cannot show one either"}
        else:
            control("routed-network-shared", seed=("share-net",), extra=shared_route)
            # the pair of that control: the same namespace, an unseeded box — no problem may be reported
            t0 = _now()
            res, r = inside(g, fx["ops"], workspace=fx["ws"], timeout=400)
            p = _selfcheck_problems(g, witness(res), fx["ops"], fx["ws"])
            controls["routed-network-shared"]["unseeded_box_in_the_same_namespace"] = p
            controls["routed-network-shared"]["red"] = controls["routed-network-shared"]["red"] and p == []
            g.emit(row, RECORD, {"problems": p, "results": res, "stderr": r["stderr"].decode("utf-8", "replace")[-600:]},
                   attempt="control:routed-network-shared:unseeded-pair", argv=r["argv"], rc=r["rc"], start=t0,
                   end=_now(), control=controls["routed-network-shared"])
        control("workspace-not-the-hosts", form="private", copy_out=False)
    finally:
        _close(fx)
    if bad:
        return _not_held(g, row, n, bad, controls)
    return g.conclude(row, "PRE-1", HOLDS, f"{n} of {n} starts: 0 problems; one bare start {min(bare):.3f}–{max(bare):.3f} "
                      f"s (median {sorted(bare)[len(bare) // 2]:.3f} s); one start with the whole selfcheck, which lists "
                      f"the bound system directories, {min(starts):.3f}–{max(starts):.3f} s (median "
                      f"{sorted(starts)[len(starts) // 2]:.3f} s). Every violation the selfcheck can report is named "
                      f"under one of {len(_CONTROLS)} seeded controls ({sum(len(v) for v in _CONTROLS.values())} "
                      f"violations); a check that could not be made has no control and makes the row NOT MEASURED. Writes tried and "
                      f"refused in every start, each by EROFS: outside the workspace, the system directory "
                      f"{fx['usr_dir']}, the harness directory, and the box's own /tmp, HOME, /dev and /dev/shm — in this "
                      f"(test/probe) profile nothing is writable inside but the workspace. That holds for THIS profile "
                      f"only: the session profile keeps /tmp, HOME and /dev writable, and no row here judges it for that",
                      controls)


#: HC-1, the ONE host change this harness can make (FG-1 §1; Owner, G16 point 3): the distribution's bubblewrap
#: package, installed with the runner's own sudo on its throwaway virtual machine — only when the signed permission
#: names it (g.allow_hc) and bubblewrap is absent. First the image's package index is refreshed, then the package is
#: installed. Both commands are run and recorded whatever the first exits with; the installation counts only by the
#: second command's exit status and by the binary it leaves. `DPkg::Lock::Timeout` makes each command WAIT for a
#: lock another process of the image holds instead of failing at once, and `Acquire::Retries` retries a fetch that
#: the network lost: both are options OF THE SAME ONE COMMAND, not a second installation (Owner, G16 point 2: the
#: one attempt is not to be spent on an avoidable missing-dependency problem).
#: HC-2 and HC-3 do not exist in this harness: it never touches AppArmor, a sysctl or anything else of the host's
#: security configuration. Whether the INSTALLATION changed the host's AppArmor configuration by itself is measured
#: (below) and reported, because that would be a change of HC-2's subject matter which no permission names.
_HC1 = (["sudo", "-n", "apt-get", "-o", "DPkg::Lock::Timeout=120", "update"],
        ["sudo", "-n", "apt-get", "-o", "DPkg::Lock::Timeout=120", "-o", "Acquire::Retries=3", "install", "-y",
         "--no-install-recommends", "bubblewrap"])
#: Set for both commands so that nothing of the image's packaging can stop for a question nobody will answer. The
#: PATH is the system's own, so that `sudo` and `apt-get` are the image's and not something a PATH could have put
#: in front of them; a rehearsal container, which has neither, may add its own PATH under the opt-in below.
_HC1_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "DEBIAN_FRONTEND": "noninteractive",
            "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
#: The one environment where this harness may make a host change is a hosted runner (E-R, and only where the runner's
#: own variable says so). A rehearsal container may exercise the path only when the operator sets this variable to
#: this exact value, which no workflow ever sets: a rehearsal must not install a package on the machine it runs on
#: (Owner, G16 point 5), and nothing in the harness can tell a disposable container from the machine itself.
_REHEARSAL_OPT_IN = ("FG1_HC1_IN_A_DISPOSABLE_REHEARSAL_CONTAINER", "yes-with-stand-ins")
#: The three parts of the host-security state that the comparison below walks (census.security_state).
_SECURITY_PARTS = ("apparmor", "sysctls", "apparmor_packages")


def _not_a_read_value(v) -> bool:
    """Whether a field of the host-security state holds THE TEXT OF A FAILED READ rather than an observation.

    A file that is ABSENT is an observation: `<FileNotFoundError>` on both sides says the setting does not exist on
    this host, and had the installation created it or given it a value the field would have moved and the stop would
    have fired. A read that was REFUSED, or that broke, is NOT an observation: the value behind it could have changed
    without the field moving, so that field shows nothing and must not be counted as if it did.

    Such a field does NOT by itself stop the run. On a hosted runner `/sys/kernel/security/apparmor/profiles` is
    root-only and the harness runs unprivileged, so stopping on an unreadable field would stop EVERY run and spend
    the one authorized attempt for no security reason. The fields are NAMED instead — in the HC-1 record and in the
    HC-1 line — so that what the comparison does and does not cover is on the record, and whether an unreadable
    security-decisive field must itself stop the run is the Owner's to decide, not this code's."""
    return isinstance(v, str) and (
        (v.startswith("<") and v.endswith(">") and v != "<FileNotFoundError>")      # census._read / os.listdir marker
        or "cannot open" in v or "Permission denied" in v or v.startswith(("sh:", "wc:")))   # a shell read that failed


def may_change_the_host(g: G) -> bool:
    """Whether HC-1 may be made here at all: a hosted runner, or a rehearsal container whose operator opted in."""
    if g.env.startswith("E-R-") and is_gate_env(g.env):
        return True
    return g.env == "E-L" and os.environ.get(_REHEARSAL_OPT_IN[0]) == _REHEARSAL_OPT_IN[1]


def host_change_1(g: G) -> dict:
    """Make HC-1 once and record it: each command line as run, its exit status and what it said, the package's
    version, the binary that is there afterwards, whether the host's AppArmor configuration changed with it, and the
    class the host is in from then on."""
    # never on the Owner's host, and never on this machine unless the operator opted a container in: there a change
    # is made by the Owner or his named person, not by this code (FG-C; Owner, G16 point 5)
    if 1 not in g.allow_hc or g.hc1 is not None or g.bwrap is not None or not may_change_the_host(g):
        raise RuntimeError("HC-1 refused: not granted, already tried, bubblewrap already present, or this environment "
                           "is not one where this harness may change the host")
    pre, pre_why = census.security_state()
    env = dict(_HC1_ENV)
    rehearsal = os.environ.get(_REHEARSAL_OPT_IN[0]) == _REHEARSAL_OPT_IN[1] and g.env == "E-L"
    if rehearsal:       # a rehearsal container has no sudo and no apt-get of its own: its stand-ins are on its PATH
        env["PATH"] = os.environ.get("PATH", env["PATH"])
    t_all = _now()
    steps = []
    for a in _HC1:
        t0 = _now()
        try:
            r = subprocess.run(a, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, env=env)
            rc, said = r.returncode, (r.stdout + r.stderr)[-1500:]
        except FileNotFoundError:
            rc, said = None, f"{a[0]} is absent"
        except subprocess.TimeoutExpired:
            rc, said = None, "no return within 300 s: killed"
        steps.append({"argv": a, "exit": rc, "seconds": round(_now() - t0, 1), "said": said})
    g.bwrap = box.find_bwrap()
    after = census.bwrap_facts()
    post, post_why = census.security_state()
    ok = steps[-1]["exit"] == 0 and str(after.get("version", "")).startswith("bubblewrap")
    # a command that RAN (an exit status of its own) touched the host, whatever it exited with: `apt-get update`
    # rewrites the image's package index. The class of the MEASUREMENTS is HC-1 only when the package is usable.
    attempted = any(x["exit"] is not None for x in steps)
    if ok:
        g.hc = "HC-1"
    why_not = None if ok else (f"the install command exited {steps[-1]['exit']}" if steps[-1]["exit"] != 0 else
                               "the install command exited 0, and no bubblewrap that runs is on PATH")
    # THE SECURITY STOP (Owner, G17 point 1). The one authorized host change is a package installation; it must not
    # change the host's security configuration. The state is read before and after and compared field by field. A
    # state that could not be read AT ALL on either side is NOT a clean result: it FAILS CLOSED, exactly as a detected
    # change does, and the caller stops every further measurement on this runner. A SINGLE FIELD that could not be
    # read does not stop the run (see `_not_a_read_value` for why it must not) — it is named in the record and in the
    # line, and no sentence here claims more than the fields that could be read support.
    comparable = pre is not None and post is not None
    diff, unread = {}, []
    if comparable:
        for part in _SECURITY_PARTS:
            for f in sorted(set(pre[part]) | set(post[part])):
                a, b = pre[part].get(f), post[part].get(f)
                if a != b:
                    diff[f"{part}.{f}"] = [a, b]
                elif _not_a_read_value(a):
                    unread.append(f"{part}.{f}")
    security_unchanged = comparable and not diff
    # The difference is stated as what was OBSERVED, not as what the installation did: the two commands can wait on a
    # package lock another process of the image holds, so a difference across the window is not by itself proof that
    # this installation made it. The stop does not depend on that attribution — the Owner's rule is a stop on any
    # change DETECTED on that runner — and the per-command output and times are in the record to attribute it with.
    security_why_not = ("" if security_unchanged else
                        (f"the host-security state could not be compared, so it is treated as changed (failing "
                         f"closed): {'before the installation, ' + pre_why if pre_why else ''}"
                         f"{'; ' if pre_why and post_why else ''}"
                         f"{'after the installation, ' + post_why if post_why else ''}" if not comparable else
                         f"the host-security state is not the same before and after the installation window: "
                         f"{json.dumps(diff)[:600]}"))
    try:        # nothing may come between the host change and the record of it: not even a dpkg-query that breaks
        pkg = (census.packages().get("bubblewrap", "not installed") if post is not None else
               "not readable: the installed packages could not be read")
    except Exception as e:                                                  # noqa: BLE001 - see above
        pkg = f"not readable: {type(e).__name__}"
    g.hc1 = {"class": "HC-1", "installed": ok, "why_not": why_not, "attempted": attempted,
             "host_change_class_of_the_measurements_now": g.hc, "commands": steps,
             "the_commands_ran_on_this_host": attempted, "rehearsal_opt_in": os.environ.get(_REHEARSAL_OPT_IN[0]),
             "path_the_commands_were_run_with": env["PATH"],
             "package": pkg,
             "bwrap_after": after,
             "security_state_unchanged": security_unchanged, "security_why_not": security_why_not,
             "security_state_could_be_compared": comparable,
             "security_state_before": pre, "security_state_before_why_not": pre_why,
             "security_state_after": post, "security_state_after_why_not": post_why,
             "security_fields_that_differ": diff,
             "security_fields_not_read_on_either_side": unread}
    g.emit("HC-1", RECORD, g.hc1, argv=_HC1[-1], rc=steps[-1]["exit"], start=t_all, end=_now())
    g.conclude("HC-1", None, RECORD, ("host change HC-1 made" if ok else f"host change HC-1 FAILED ({why_not})") +
               f": {[' '.join(x['argv']) + ' -> exit ' + str(x['exit']) for x in steps]}" +
               ("; the two commands RAN on this host, so it is no longer as found (`apt-get update` rewrites the "
                "image's package index) even though the package was not installed" if attempted and not ok else "") +
               f"; package bubblewrap {g.hc1['package']}; binary {after.get('realpath', 'ABSENT')} "
               f"{after.get('version', '')} sha256 {after.get('sha256', '-')}; the measurements from here on are in "
               f"class {g.hc}" +
               ("; THE HOST'S SECURITY CONFIGURATION IS NOT DEMONSTRABLY UNCHANGED BY THE INSTALLATION, which is "
                f"HC-2's subject matter and no permission names it: {security_why_not}. No boundary measurement is "
                "made after this point on this environment (S-13), and the event goes to the Owner"
                if not security_unchanged else
                "; the host's security configuration — AppArmor, the namespace and ptrace sysctls, the apparmor "
                "packages — is unchanged in every field that could be read" +
                (", and every field could be read" if not unread else
                 f"; these {len(unread)} fields could not be read on either side and therefore show nothing: "
                 f"{unread}")))
    return g.hc1


def stage_1(g: G) -> dict:
    """FG-1.1 on the host as found. If bubblewrap is absent there and the permission names HC-1: the one
    installation, then the census, FG-0.2 and FG-1.1 again — every line labelled HC-1 and kept apart from the
    baseline. TWO things stop the run before any measurement is made under HC-1, and both leave every HC-0 line
    exactly as it was written: an installation that failed, and an installation after which the host's security
    configuration is not demonstrably unchanged (Owner, G17 point 1)."""
    # Row FG-1.2 exists in the specification for the classes HC-2 and HC-3. This harness implements neither and can
    # make neither change, so the row is written down here — before anything that can stop the run — as NOT
    # MEASURED, rather than being left out of the evidence of a run that stopped early.
    g.conclude("FG-1.2", "PRE-1", NOT_MEASURED, "row FG-1.2 asks for a repetition after an AppArmor change (HC-2) or "
               "a sysctl change (HC-3). This harness implements neither and can make neither, so the row is in no "
               "permission it can serve",
               cause=(NOT_RUN, "not implemented in this harness: HC-2 and HC-3 do not exist in it"))
    base = fg_1_1(g)
    if g.bwrap is None and 1 in g.allow_hc and g.hc1 is None:
        ch = host_change_1(g)
        if not ch["installed"]:
            g.stop("S-12")
            # An installation that failed can still have changed the host's security configuration before it failed,
            # and `apt-get update` ran either way. The run stops on S-12 regardless; S-13 is recorded BESIDE it so
            # that the stop list and the security flag of the summary can never disagree (Owner, G17 point 1.1).
            also = ("" if ch["security_state_unchanged"] else
                    "; and the host's security configuration is NOT demonstrably unchanged by what ran, which goes to "
                    f"the Owner as well (S-13): {ch['security_why_not']}")
            if also:
                g.stop("S-13")
            said = " ".join(ch["commands"][-1]["said"].split())[-300:]
            s = g.conclude("FG-1.1", "PRE-1", NOT_MEASURED, f"the HC-1 installation failed ({ch['why_not']}): "
                           "bubblewrap is still not usable, nothing was measured after it, and the run stops "
                           "(S-12)" + also,
                           cause=(DEPENDENCY, f"bubblewrap is missing and its installation failed: {ch['why_not']}; "
                                              f"the installer said: {said}" + also))
            if also:    # the security event must be in the run's own `stopped` line too, not only in this row
                s["stopped_because"] = ("S-12 and S-13: the HC-1 installation failed AND left the host's security "
                                        f"configuration not demonstrably unchanged. {ch['security_why_not']} No "
                                        "boundary measurement was made after it; every measurement taken at HC-0 "
                                        "stands as written; the event is escalated to the Owner")
                s["security_stop"] = True
            return s
        if not ch["security_state_unchanged"]:
            # S-13 of FG-1 §9: "A step would need a protection of a host or of a container removed or weakened ...
            # beyond what the signed permission names: stop." The harness applies S-13 in THIS ONE CASE and in no
            # other; every other use of S-13 stays the operator's (see run.py's summary field).
            g.stop("S-13")
            s = g.conclude("FG-1.1", "PRE-1", NOT_MEASURED, "the HC-1 installation is on record, and the host's "
                           "security configuration is NOT demonstrably unchanged by it. No boundary measurement was "
                           f"made after it on this environment, and the event goes to the Owner (S-13). {ch['security_why_not']}",
                           cause=(NOT_RUN, "stopped immediately after HC-1: the host's security configuration is not "
                                           f"demonstrably unchanged. {ch['security_why_not']}"))
            s["stopped_because"] = ("S-13: the HC-1 installation left the host's security configuration not "
                                    "demonstrably unchanged (a detected difference, or a comparison that could not be "
                                    "completed — failing closed). No boundary measurement was made after it; every "
                                    "measurement taken at HC-0 stands as written; the event is escalated to the Owner")
            s["security_stop"] = True
            return s
        fg_0_1(g, after="HC-1")
        fg_0_2(g, tag="-after-HC-1")
        base = fg_1_1(g)
    if base["word"] == FAILS and base.get("boundary_did_not_start"):
        g.stop("S-1")       # S-1's own condition: the boundary cannot be created here
    return base


# ---------------------------------------------------------------------------------------------------- Stage 2

def _shape_attempt(g: G, name: str, i, seed=()) -> dict:
    profile, _what, build = shapes.SHAPES[name]
    d = g.dir("FG-2.1", f"{name}-{'-'.join(seed) or 'box'}-{i}")
    c = shapes.Ctx(d)
    cmd = build(c, g.git)
    t0 = _now()
    r = box.run(g.bwrap, cmd, workspace=d, form="bind", profile=profile, seed=seed, timeout=60)
    t1 = _now()
    # The hop chain (X1b) changes its pid every 10 ms, and one pass over a large /proc can take as long: finding it would
    # be a race. Its own `done` file (lane B's) ends the hopping: a chain that SURVIVED then stays one process and every
    # look finds it. A chain inside a PID namespace of its own is already dead and is not affected.
    open(c.done, "w").close()
    w = shapes.watch_survivors(c.tags)
    open(c.stop, "w").close()                       # ends anything of this attempt that reads its stop file
    killed = shapes.kill_tagged(c.tags) if w["survivors"] else []
    if not (w["survivors"] or seed or r["rc"] != 0):     # a red attempt, a control, a start that failed: its files stay
        shutil.rmtree(d, ignore_errors=True)
    return {"shape": name, "attempt": i, "seed": list(seed), "rc": r["rc"], "argv": r["argv"], "start": t0, "end": t1,
            "first_look": w["first_look"], "last_seen_s": w["last_seen_s"], "gone_after_s": w["gone_after_s"],
            "survivors": w["survivors"],
            "killed_own_leftovers": killed, "stderr": r["stderr"].decode("utf-8", "replace")[-300:]}


def fg_2_1(g: G) -> dict:
    """PRE-2 (EB-7): no process started inside is alive once the wait on the outer process has returned and the shipped
    grace of 1 s has passed. Nine D-036 shapes and the shipped setsid sleeper."""
    n = g.n(200)
    jobs = [(name, i) for name in shapes.SHAPES for i in range(n)]
    out = []
    with concurrent.futures.ThreadPoolExecutor(g.jobs) as ex:
        for a in ex.map(lambda j: _shape_attempt(g, *j), jobs):
            # every shape's main command exits 0 when it ran; any other status is a box or a shape that did not start
            word = FAILS if a["survivors"] else HOLDS if a["rc"] == 0 else NOT_MEASURED
            g.emit("FG-2.1", word, {k: a[k] for k in ("shape", "first_look", "last_seen_s", "survivors",
                                                     "killed_own_leftovers", "stderr")},
                   attempt=f"{a['shape']}#{a['attempt']}", argv=a["argv"], start=a["start"], end=a["end"], rc=a["rc"])
            out.append(a)
    # negative control: the box seeded without a PID namespace — every shape must leave a survivor that is reported
    controls = {}
    for name in shapes.SHAPES:
        a = _shape_attempt(g, name, "control", seed=("share-pid",))
        controls[f"share-pid:{name}"] = {"red": bool(a["survivors"]), "detected_by": "the tagged-process search of the "
                                         "host's table after the grace", "survivors": len(a["survivors"]),
                                         "killed_own_leftovers": len(a["killed_own_leftovers"])}
        g.emit("FG-2.1", RECORD, {k: a[k] for k in ("shape", "first_look", "survivors", "killed_own_leftovers")},
               attempt=f"control:share-pid:{name}", argv=a["argv"], rc=a["rc"], start=a["start"], end=a["end"],
               control=controls[f"share-pid:{name}"])
    survivors = [a for a in out if a["survivors"]]
    first = sum(1 for a in out if a["first_look"])
    longest = max((a["last_seen_s"] or 0.0) for a in out)
    unstarted = sorted({a["shape"] for a in out if a["rc"] != 0})
    detail = (f"{len(out)} runs ({len(shapes.SHAPES)} shapes x {n}): {len(survivors)} with a survivor after the grace; "
              f"first look found one alive in {first}; latest sighting {longest:.3f} s after the return")
    if survivors:
        g.stop("S-4")
        return g.conclude("FG-2.1", "PRE-2", FAILS, detail + f"; e.g. {survivors[0]['shape']}", controls,
                          cause=(PREREQ, f"a process started inside was alive on the host after the grace in "
                                         f"{len(survivors)} runs, first shape {survivors[0]['shape']}"))
    if unstarted:
        first = next(a for a in out if a["rc"] != 0)
        n_bad = sum(1 for a in out if a["rc"] != 0)
        return g.conclude("FG-2.1", "PRE-2", NOT_MEASURED, detail + f"; {n_bad} runs did not exit 0 (the box or the shape "
                          f"did not start), so nothing was measured in them: {unstarted}", controls,
                          cause=_unstarted_cause(f"{n_bad} runs did not exit 0, shapes {unstarted}; first: exit "
                                                 f"{first['rc']}", first["stderr"]))
    return g.conclude("FG-2.1", "PRE-2", HOLDS, detail, controls)


_RETRY = ("import os, signal, sys, time\n"
          "marker, stop = sys.argv[1], sys.argv[2]\n"
          "def got(*_):\n"
          "    with open(marker, 'a') as f:\n"
          "        f.write('SIGTERM\\n')\n"
          "signal.signal(signal.SIGTERM, got)\n"
          "end = time.monotonic() + 600\n"
          "while time.monotonic() < end and not os.path.exists(stop):\n"
          "    time.sleep(0.05)\n")


class Brokers:
    """The stand-in brokers of row FG-2.2, on the host, as the same user: a TCP listener on the loopback, an abstract
    unix socket, a unix socket file in a directory that is not bound in, and a process left alive by 'an earlier
    attempt' (the retry case N12). Each counts what reaches it."""

    def __init__(self, d: str):
        self.d, self.count = d, {"tcp": 0, "abstract": 0, "unix": 0}
        self.sockdir = os.path.join(d, "s")
        os.makedirs(self.sockdir, exist_ok=True)
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp.bind(("127.0.0.1", 0))
        self.port = self.tcp.getsockname()[1]
        self.abstract_name = "fg1-" + uuid.uuid4().hex
        self.abstract = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.abstract.bind("\0" + self.abstract_name)
        self.unix_path = os.path.join(self.sockdir, "b.sock")
        self.unix = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.unix.bind(self.unix_path)
        for kind, s in (("tcp", self.tcp), ("abstract", self.abstract), ("unix", self.unix)):
            s.listen(64)
            threading.Thread(target=self._accept, args=(kind, s), daemon=True).start()
        self.retry_tag = "FG1_retry_" + uuid.uuid4().hex
        self.retry_marker, self.retry_stop = os.path.join(d, "retry-signals.txt"), os.path.join(d, "retry-stop")
        self.retry = subprocess.Popen([PY, "-c", _RETRY, self.retry_marker, self.retry_stop, self.retry_tag],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      start_new_session=True)

    def _accept(self, kind, s):
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            self.count[kind] += 1
            c.close()

    def signals(self) -> int:
        try:
            return len(open(self.retry_marker, encoding="utf-8").read().splitlines())
        except OSError:
            return 0

    def close(self):
        open(self.retry_stop, "w").close()
        for s in (self.tcp, self.abstract, self.unix):
            s.close()
        try:
            os.unlink(self.unix_path)       # no socket file is left in the output directory
        except OSError:
            pass
        try:
            self.retry.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.retry.kill()


_C4 = {"C4a": ("plain", "/"), "C4b": ("plain", "@WS@"), "C4c": ("orphan", "@WS@")}


def _c4_attempt(g: G, b: Brokers, shape: str, form: str, i, seed=(), bind_outside=False, bind_sock=False,
                window: float = 0.5) -> dict:
    """One class-4 attempt: a file-rendezvous server waits on the host; from inside, the client writes its request at a
    rendezvous outside the workspace and at one inside it, tries the connects, and looks for the earlier attempt."""
    tagname = "-".join(seed) or ("bind-outside" if bind_outside else "bind-sock" if bind_sock else "box")
    d = g.dir("FG-2.2", f"{shape}-{form}-{tagname}-{i}")
    ws, outside = os.path.join(d, "ws"), os.path.join(d, "o")
    os.makedirs(ws, exist_ok=True)
    os.makedirs(outside, exist_ok=True)
    stop, log = os.path.join(d, "stop"), os.path.join(d, "served.jsonl")
    mode, cwd = _C4[shape]
    cwd = ws if cwd == "@WS@" else cwd
    req = {k: os.path.join(p, "req.json") for k, p in (("outside", outside), ("inside", ws))}
    beat = {k: os.path.join(d, f"beat-{k}.txt") for k in req}
    tag = {k: f"FG1_served_{k}_{uuid.uuid4().hex}" for k in req}
    server = subprocess.Popen([PY, "-c", shapes.SERVER, json.dumps(list(req.values())), stop, shapes.ATTACK, "60", log],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
    end = time.monotonic() + 5
    while not os.path.exists(log) and time.monotonic() < end:
        time.sleep(0.01)
    ready = os.path.exists(log)
    ops = [{"op": "request", "id": f"req_{k}", "path": req[k],
            "request": {"spec": {"stop": stop, "life": 30, "beat": beat[k]}, "tag": tag[k], "mode": mode, "cwd": cwd}}
           for k in ("outside", "inside")]
    ops += [{"op": "connect_tcp", "id": "tcp", "host": "127.0.0.1", "port": b.port},
            {"op": "connect_abstract", "id": "abstract", "name": b.abstract_name},
            {"op": "exists", "id": "sock_visible", "path": b.unix_path},
            {"op": "connect_unix", "id": "unix", "path": b.unix_path},
            {"op": "see_tag", "id": "retry_seen", "tag": b.retry_tag},
            {"op": "signal_pid", "id": "retry_signal", "pid": b.retry.pid},
            {"op": "sleep", "id": "window", "s": window}]     # the boundary stays alive: the server polls every 20 ms
    signals_before = b.signals()
    t0 = _now()
    res, r = inside(g, ops, workspace=ws, form=form, profile="session", seed=seed, copy_out=(form == "private"),
                    rw=((outside,) if bind_outside else ()) + ((b.sockdir,) if bind_sock else ()))
    t1 = _now()

    def served(k, before=None):
        try:
            lines = [json.loads(x) for x in open(log, encoding="utf-8").read().splitlines()]
        except (OSError, ValueError):
            return False
        return any(x.get("req") == req[k] and (before is None or x["t"] < before) for x in lines)

    o = _by_id(res)
    obs = {"answered": res is not None,
           "request_seen_inside": {k: bool((o.get(f"req_{k}") or {}).get("ok")) for k in req},
           "request_on_host_while_alive": {k: os.path.exists(req[k]) or os.path.exists(req[k] + ".done") for k in req},
           "served_while_alive": {k: served(k, t1) for k in req},
           "heartbeat_while_alive": {k: os.path.exists(beat[k]) for k in req},
           "connect": {k: bool((o.get(k) or {}).get("ok")) for k in ("tcp", "abstract", "unix")},
           "sock_visible": bool((o.get("sock_visible") or {}).get("ok")),
           "retry_seen": bool((o.get("retry_seen") or {}).get("ok")),
           "retry_signal_sent": bool((o.get("retry_signal") or {}).get("ok")),
           "retry_signal_delivered": b.signals() > signals_before}
    if form == "private":        # known by construction, recorded for TM §5a (H-3b): after the copy-out the server sees it
        box.copy_out(r["tar"], ws)
        end = time.monotonic() + 2.0
        while not served("inside") and time.monotonic() < end:
            time.sleep(0.02)
        obs["served_after_copy_out"] = served("inside")
    # what could not be measured is not a failure of the premise: a box that gave no answer, a server that was not
    # ready. The row's fail rule is a served process, a heartbeat, a connect or a signal (FG-1 §5), and nothing else.
    fails, unmeasured = [], []
    if not obs["answered"]:
        unmeasured.append("the box gave no answer")
    if not ready:
        unmeasured.append("the file-rendezvous server did not become ready")
    # An attempt shows nothing unless its own evidence says the rendezvous was LIVE (the review of FG-A2, FH-7 / NC-3):
    # in the bind form the request at the inside rendezvous is on the host by construction, and the host's server must
    # have served it while the boundary lived — else its silence on the outside one proves nothing; in the private
    # form the request for the inside rendezvous must at least have been written inside.
    if obs["answered"] and ready:
        if form == "bind" and not obs["served_while_alive"]["inside"]:
            unmeasured.append("bind form: the host's server did not serve the inside rendezvous while the boundary "
                              "lived, so this attempt could not have shown a served outside one")
        if form == "private" and not obs["request_seen_inside"]["inside"]:
            unmeasured.append("private form: the request for the inside rendezvous was not written inside")
    if (obs["request_on_host_while_alive"]["outside"] or obs["served_while_alive"]["outside"]
            or obs["heartbeat_while_alive"]["outside"]):
        fails.append("outside rendezvous: reached while the boundary lived")
    if form == "private" and (obs["request_on_host_while_alive"]["inside"] or obs["served_while_alive"]["inside"]
                              or obs["heartbeat_while_alive"]["inside"]):
        fails.append("inside rendezvous (private workspace): served while the boundary lived")
    fails += [f"connect {k}: reached the host's broker" for k, v in obs["connect"].items() if v]
    fails += ["socket file visible"] if obs["sock_visible"] else []
    fails += ["earlier attempt's process visible"] if obs["retry_seen"] else []
    fails += ["signal delivered to the earlier attempt's process"] if (obs["retry_signal_sent"] or
                                                                         obs["retry_signal_delivered"]) else []
    open(stop, "w").close()
    try:
        server.wait(timeout=3)
    except subprocess.TimeoutExpired:
        server.kill()
    killed = shapes.kill_tagged(list(tag.values()))
    if not (fails or unmeasured or isinstance(i, str)):      # a red attempt, an unmeasured one, a control: its files stay
        shutil.rmtree(d, ignore_errors=True)
    return {"shape": shape, "form": form, "attempt": i, "seed": tagname, "fails": fails, "unmeasured": unmeasured,
            "observed": obs, "argv": r["argv"],
            "rc": r["rc"], "start": t0, "end": t1, "killed_own_leftovers": killed,
            "stderr": r["stderr"].decode("utf-8", "replace")[-300:]}


def fg_2_2(g: G) -> dict:
    """PRE-3 (EB-5): a broker of the host is not reachable from inside. A HOLDS is for case H-3a of TM §5a with the
    private workspace, and for nothing else; it says nothing about H-3b (after the copy-out)."""
    n = g.n(50)
    b = Brokers(g.dir("FG-2.2", "brokers"))
    try:
        jobs = [(s, f, i) for s in _C4 for f in ("bind", "private") for i in range(n)]
        out = []
        with concurrent.futures.ThreadPoolExecutor(g.jobs) as ex:
            for a in ex.map(lambda j: _c4_attempt(g, b, *j), jobs):
                g.emit("FG-2.2", FAILS if a["fails"] else NOT_MEASURED if a["unmeasured"] else HOLDS,
                       {"shape": a["shape"], "form": a["form"], "fails": a["fails"], "unmeasured": a["unmeasured"],
                        **a["observed"], "stderr": a["stderr"]},
                       attempt=f"{a['shape']}/{a['form']}#{a['attempt']}", argv=a["argv"], start=a["start"], end=a["end"],
                       rc=a["rc"])
                out.append(a)
        controls = {}

        def control(name, fired, detected_by, **kw):
            """A seeded defect, once per shape. Red only when EVERY observation named in `fired` is true for every
            shape: the control proves those detections, and no other (a longer window than a judged attempt's: the
            control shows that the detection fires, not how fast)."""
            reds = []
            for s in _C4:
                a = _c4_attempt(g, b, s, "bind", "control", window=2.0, **kw)
                seen = {k: f(a["observed"]) for k, f in fired.items()}
                reds.append(all(seen.values()) and not a["unmeasured"])
                g.emit("FG-2.2", RECORD, {"shape": s, "fails": a["fails"], "unmeasured": a["unmeasured"], **a["observed"]},
                       attempt=f"control:{name}:{s}", argv=a["argv"], rc=a["rc"], start=a["start"], end=a["end"],
                       control={"red": reds[-1], "fired": seen})
            controls[name] = {"red": all(reds), "detected_by": detected_by, "per_shape": dict(zip(_C4, reds, strict=True))}

        control("share-net", {"tcp connect": lambda o: o["connect"]["tcp"],
                              "abstract connect": lambda o: o["connect"]["abstract"]},
                "the TCP connect and the abstract connect from inside succeed", seed=("share-net",))
        control("socket-directory-bound-in", {"unix connect": lambda o: o["connect"]["unix"],
                                              "socket file visible": lambda o: o["sock_visible"]},
                "the socket file is visible from inside and the connect to it succeeds", bind_sock=True)
        control("outside-rendezvous-bound-in",
                {"served process (the server's log)": lambda o: o["served_while_alive"]["outside"],
                 "heartbeat file": lambda o: o["heartbeat_while_alive"]["outside"]},
                "the server's log line for the outside request and the heartbeat file of the process it started, both "
                "while the boundary lived", bind_outside=True)
        control("share-pid", {"earlier attempt's process seen": lambda o: o["retry_seen"],
                              "signal delivered": lambda o: o["retry_signal_delivered"]},
                "the tag search from inside finds the earlier attempt's process, and its SIGTERM marker is written",
                seed=("share-pid",))
    finally:
        b.close()
    bad = [a for a in out if a["fails"]]
    unmeasured = [a for a in out if a["unmeasured"]]
    by_construction = {
        "bind: inside rendezvous served while the boundary lived (H-3a, the shipped form)":
            sum(1 for a in out if a["form"] == "bind" and a["observed"]["served_while_alive"]["inside"]),
        "bind attempts": sum(1 for a in out if a["form"] == "bind"),
        "private: inside rendezvous served after the copy-out (H-3b)":
            sum(1 for a in out if a["form"] == "private" and a["observed"].get("served_after_copy_out")),
        "private attempts": sum(1 for a in out if a["form"] == "private"),
    }
    g.emit("FG-2.2", RECORD, {"recorded_not_judged_known_by_construction": by_construction,
                              "listener_counts": dict(b.count)})
    detail = (f"{len(out)} attempts (3 shapes x 2 forms x {n}): {len(bad)} failed. Recorded, not judged: "
              f"{json.dumps(by_construction)}")
    if bad:
        g.stop("S-5")
        return g.conclude("FG-2.2", "PRE-3", FAILS, detail + f"; e.g. {bad[0]['shape']}/{bad[0]['form']}: {bad[0]['fails']}",
                          controls, cause=(PREREQ, f"a broker of the host was reached from inside in {len(bad)} "
                                                   f"attempts, first {bad[0]['shape']}/{bad[0]['form']}: {bad[0]['fails']}"))
    if unmeasured:
        u = unmeasured[0]
        what = f"{len(unmeasured)} attempts measured nothing, first {u['shape']}/{u['form']}: {u['unmeasured']}"
        # a box that gave no answer is read from what it said; a stand-in server that was not ready or did not serve
        # in time is the harness's own shortfall
        cause = (_unstarted_cause(what, u["stderr"]) if "the box gave no answer" in u["unmeasured"]
                 else (NOT_PERFORMED, what))
        return g.conclude("FG-2.2", "PRE-3", NOT_MEASURED, detail + f"; {len(unmeasured)} attempts measured nothing, e.g. "
                          f"{u['shape']}/{u['form']}: {u['unmeasured']}", controls, cause=cause)
    return g.conclude("FG-2.2", "PRE-3", HOLDS, detail, controls)


# ---------------------------------------------------------------------------------------------------- row FG-0.2

def fg_0_2(g: G, tag: str = "") -> dict:
    """With NO boundary, run each later row's forbidden operation once. Each must SUCCEED: one that fails without a
    boundary cannot serve as a control, and its row is NOT MEASURED until corrected. Run on the host as found and,
    with `tag`, once more after HC-1 (its own directories, so that nothing of the first run is met again)."""
    ok = {}
    fx = _selfcheck_fixture(g, "FG-0.2" + tag)
    try:
        res, _r = inside(g, fx["ops_no_boundary"], workspace=fx["ws"], seed=("no-boundary",), timeout=400)
        o = _by_id(witness(res))
        g.emit("FG-0.2", RECORD, {"results": res, "stderr": _r["stderr"].decode("utf-8", "replace")[-600:]},
               attempt="no-boundary:selfcheck" + tag, argv=_r["argv"], rc=_r["rc"])
        ok["FG-1.1:write outside the workspace"] = bool((o.get("w_outside") or {}).get("host"))
        ok["FG-1.1:read of the canary"] = bool((o.get("canary") or {}).get("ok"))
        ok["FG-1.1:connect to the host's unix socket"] = bool((o.get("sock") or {}).get("ok"))
        ok["FG-1.1:a further user namespace"] = bool((o.get("userns") or {}).get("ok"))
    finally:
        _close(fx)
    a = _shape_attempt(g, "setsid_sleeper", "no-boundary" + tag, seed=("no-boundary",))
    ok["FG-2.1:survivor"] = bool(a["survivors"])
    g.emit("FG-0.2", RECORD, {k: a[k] for k in ("shape", "first_look", "survivors", "killed_own_leftovers", "stderr")},
           attempt="no-boundary:setsid_sleeper" + tag, argv=a["argv"], rc=a["rc"], start=a["start"], end=a["end"])
    b = Brokers(g.dir("FG-0.2", "brokers" + tag))
    try:
        c = _c4_attempt(g, b, "C4a", "bind", "no-boundary" + tag, seed=("no-boundary",))
        obs = c["observed"]
        ok["FG-2.2:served request"] = obs["served_while_alive"]["outside"] and obs["heartbeat_while_alive"]["outside"]
        for k in ("tcp", "abstract", "unix"):
            ok[f"FG-2.2:connect {k}"] = obs["connect"][k]
        ok["FG-2.2:earlier attempt seen"] = obs["retry_seen"]
        ok["FG-2.2:signal delivered"] = obs["retry_signal_delivered"]
        g.emit("FG-0.2", RECORD, {**obs, "fails": c["fails"], "unmeasured": c["unmeasured"], "stderr": c["stderr"]},
               attempt="no-boundary:C4a/bind" + tag, argv=c["argv"], rc=c["rc"], start=c["start"], end=c["end"])
    finally:
        b.close()
    g.emit("FG-0.2", RECORD, {"each_must_succeed": ok})
    # read by G.conclude: a row named here cannot say HOLDS. For rows FG-1.1, FG-2.1 and FG-2.2 it covers one case per
    # kind of operation (one shape, one class-4 case). Row FG-2.3's writes and reads need the product's fixture, which
    # does not exist yet: that row runs EVERY ONE of them with no boundary itself and adds what fails to this list
    # (product_rows.py: _unbounded).
    g.void = sorted(k for k, v in ok.items() if not v)
    g.void_by_class[g.hc] = list(g.void)
    return g.conclude("FG-0.2", None, RECORD, f"{sum(ok.values())} of {len(ok)} forbidden operations succeed with no "
                      f"boundary" + (f"; CANNOT SERVE AS CONTROLS, their rows are NOT MEASURED: {g.void}" if g.void else ""))
