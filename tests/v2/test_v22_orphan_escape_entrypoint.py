"""FINDING-D2-MACOS-ORPHAN-ESCAPE-001 at the public entry point: `aisef run` with a developer session that leaves one
detached process alive is refused on every POSIX host — never PASS / COMMIT beside a live writer.

The released clean-install fixture (tests/v2/test_app_run.py: the one-story calc project, its fake client found on PATH,
an isolated client configuration, a loopback fake provider; no network, no model, no real client), run the way a user
runs it — `python3 -m aisef run` in a process of its own — twice:

* CONTROL: the client as shipped. `aisef run` exits 0, PASS, S1: COMMIT.
* ESCAPEE: the fake developer client starts ONE detached child (`start_new_session=True`, what Node's `detached: true`
  does), answers, and exits normally; the child outlives it, appending to a file of this test's own. Required: the
  verdict is not PASS, S1 is `REFUSED: RangeEscaped`, the exit status is not 0, RUN.json names the child's pid (macOS:
  with the rule that identified it), and the child was alive when the command exited — the refusal stops nothing.

Measured on 2.2.0 (scope-freeze evidence D-SETSID-SEVERITY, 2026-12-02): macOS said PASS / COMMIT, exit 0; Linux
refused (the range's anchor is a child subreaper there). The session teardown waits client.ESCAPEE_GRACE_S (60 s) for
the child to end before it refuses; this test runs the command as a user does and does not shorten that.

The child ends by itself: once the stop file this test writes after the run exists, or after LIFE_S. It is found by a
random marker at the end of its command line, never by a pid read from a file, and nothing here signals it.

D-036 (`EscapeShapesAtTheEntryPoint`, `ArmingAtTheEntryPoint`): every escape shape the earlier lanes measured at this
entry point, one test each, the same way — `aisef run --check`, then `aisef run` — with the product's 60 s grace. A shape
descended from the run is refused (`REFUSED: RangeEscaped`, exit 1, every one of its processes alive at the exit named,
none signalled); the PL-7 control (a detached child that ends 3 s later) still passes; the hit-and-run shapes H1 and H2
(an escapee that goes before the decision, once a later stage has started) are refused at the point after the stage
that left them (macOS: by the controller's containment, aisef2/runtime/containment.py). A hand-off chain whose processes
each live a few ms (X1b, B-3) is refused on Linux (its processes that end stay the controller's zombies). A process a
server outside the run starts (class 4, B-2), and X1b on macOS, must be refused too. Neither is an accepted limit: each
is an open P1 release blocker (Owner ruling 2026-12-04), measured PASS / COMMIT beside a live, unnamed process. A `git`
the developer session plants on the controller's PATH (PG) is never run: the controller runs the git it found when it
started, so nothing can start after the last containment point through it. A BLOCKER shape's test pins exactly that measured state (the harness ran: admitted, RUN.json written,
the process alive at the exit and named nowhere), so a harness error fails it, and the day the product refuses the shape
it fails too, to be made a REFUSED shape. `OpenReleaseBlockers` fails the suite on a tag (release.yml runs this suite on
the tagged commit) while any BLOCKER shape is listed: the blocker stops a release mechanically, not in prose. The shapes
run five at a time (each run has a directory, a provider and a mark of its own); each test waits for its own.
"""

import concurrent.futures
import http.server
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.runtime.process_range import process_table  # noqa: E402
from tests.v2 import test_app_run as fx  # noqa: E402

LIFE_S = 300.0   # the child's longest life, should the stop file never come: past the run and its 60 s grace
#: the detached child: appends to `beat` every 0.1 s until `stop` exists or `life` is over; its marker is its last argument
CHILD = r'''
import os, sys, time
stop, beat, life = sys.argv[1], sys.argv[2], float(sys.argv[3])
end = time.monotonic() + life
while time.monotonic() < end and not os.path.exists(stop):
    with open(beat, "a") as f:
        f.write("x\n")
    time.sleep(0.1)
'''
#: prepended to the fixture's fake client: a developer session starts the child, detached, then goes on as shipped
LEAVE = r'''
import subprocess as _sp, sys as _s
_a = _s.argv[1:]
if "--title" in _a and _a[_a.index("--title") + 1].startswith("developer"):
    _sp.Popen([_s.executable, "-c", CHILD, STOP, BEAT, LIFE, MARK], start_new_session=True,
              stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
'''


class _Provider(http.server.BaseHTTPRequestHandler):
    """The loopback fake provider of the released clean-install smoke: a model list, and a chat answer per probe."""

    def _send(self, doc):
        body = json.dumps(doc).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):   # noqa: N802
        self._send({"data": [{"id": "model-1", "owned_by": "fake"}]})

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send({"model": "model-1", "system_fingerprint": "fp-1", "usage": {"prompt_tokens": 9, "completion_tokens": 1}})

    def log_message(self, *a):
        pass


@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang, and a detached child is "
                                         "POSIX (a Windows job has no breakaway: nothing can leave it)")
class OrphanEscapeAtTheEntryPoint(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.endpoint = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="aisef-orphan-e2e-")
        self.addCleanup(t.cleanup)
        self.tmp = pathlib.Path(t.name).resolve()
        self.mark = "AISEF_ORPHAN_E2E_" + uuid.uuid4().hex
        self.stop, self.beat = self.tmp / "stop", self.tmp / "beat.txt"
        self.addCleanup(self.settle)   # before the directory goes: the child has ended, by itself

    def marked(self) -> list[int]:
        """The live processes carrying this test's marker (its own child only)."""
        return sorted(p.pid for p in process_table().values() if p.command.endswith(self.mark))

    def beats(self) -> int:
        return len(self.beat.read_text().splitlines()) if self.beat.exists() else 0

    def settle(self):
        self.stop.write_text("stop")
        deadline = time.monotonic() + 30
        while self.marked():
            self.assertLess(time.monotonic(), deadline, "the child outlived its stop file (it is never signalled)")
            time.sleep(0.1)

    def aisef_run(self, leave: bool) -> tuple[subprocess.CompletedProcess, dict, list[int], int]:
        """`aisef run --check`, then `aisef run`, as a user types them. (The run, its RUN.json, the marked processes
        alive the moment the command exited, the child's heartbeats then.)"""
        t = self.tmp
        baseline = fx.make_repo(t / "source")
        (t / "project.json").write_text(json.dumps(fx.project_bundle(baseline)), encoding="utf-8")
        settings = {**fx.SETTINGS, "provider": {**fx.SETTINGS["provider"], "endpoint": self.endpoint}}
        (t / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        client = t / "client" / "opencode"
        client.parent.mkdir()
        head = f"#!{sys.executable}\nADD = {fx.ADD!r}\nTEST = {fx.TEST!r}\n"
        if leave:
            head += (f"CHILD = {CHILD!r}\nSTOP = {str(self.stop)!r}\nBEAT = {str(self.beat)!r}\nLIFE = {str(LIFE_S)!r}\n"
                     f"MARK = {self.mark!r}\n" + LEAVE)
        client.write_text(head + fx.FAKE_CLIENT, encoding="utf-8")
        client.chmod(0o755)
        (client.parent / "mode").write_text("write", encoding="utf-8")
        path = [str(client.parent)] + [p for p in os.environ.get("PATH", "").split(os.pathsep)
                                       if p and not os.path.exists(os.path.join(p, "opencode"))]   # no real client
        env = {**os.environ, **fx.client_config(t, endpoint=self.endpoint), "AISEF_TEST_NO_KEY": "not-a-key",
               "PATH": os.pathsep.join(path), "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        given = ["--project", str(t / "project.json"), "--settings", str(t / "settings.json"), "--repo", str(t / "source")]
        aisef = [sys.executable, "-m", "aisef", "run", *given]
        check = subprocess.run([*aisef, "--check"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=t)
        self.assertEqual(check.returncode, 0, check.stdout[-2000:] + check.stderr[-2000:])   # admitted, as shipped
        run = subprocess.run([*aisef, "--out", str(t / "out")], capture_output=True, text=True, encoding="utf-8", env=env,
                             cwd=t)
        alive, beats = self.marked(), self.beats()
        return run, json.loads((t / "out" / "RUN.json").read_text(encoding="utf-8")), alive, beats

    def test_CONTROL_the_client_as_shipped_is_delivered(self):
        run, record, alive, _ = self.aisef_run(leave=False)
        self.assertEqual((record["delivery_verdict"], record["story_outcomes"]), ("PASS", {"S1": ["COMMIT"]}),
                         record.get("story_errors"))
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        self.assertEqual(alive, [])

    def test_a_developer_session_that_leaves_a_detached_process_alive_is_refused(self):
        run, record, alive, beats = self.aisef_run(leave=True)
        self.assertNotEqual(record["delivery_verdict"], "PASS",   # 2.2.0 on macOS: PASS, S1 COMMIT, exit 0
                            f"PASS / {record['story_outcomes']} / exit {run.returncode} beside a live detached child "
                            f"{alive} ({beats} heartbeats)")
        self.assertEqual(record["story_outcomes"], {"S1": ["REFUSED: RangeEscaped"]})
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(len(alive), 1, alive)         # alive when the command exited: the refusal stops nothing
        pid = alive[0]
        self.assertEqual([e["story"] for e in record["story_errors"]], ["S1"])
        said = record["story_errors"][0]["error"]
        self.assertRegex(said, rf"^RangeEscaped: developer S1: processes left the range and were not proved gone 60s "
                               rf"after release: \[{pid}\]")
        if sys.platform == "darwin":                   # found by the session's scan (Linux: by the anchor, a subreaper)
            self.assertIn(f"; orphaned, not signalled, identified by: {{{pid}: ", said)
        time.sleep(0.5)
        self.assertGreater(self.beats(), beats)        # still writing after the command exited


#: one escape-shape process (after lane B's research and design tools): spec = argv[1] (JSON), tag = argv[-1]. It starts
#: `argv` the way `how` says, then stays until the stop file exists, its `life` is over (0: it exits at once), or — with
#: `until_grows` — the file named there has grown past what it was when this process started (H1, H2: it goes once a
#: later stage has started). A heartbeat into `beat` while it stays. With `zl` (a zombie leader, lane B review
#: 2026-12-04): it stays in a second thread, and `zl` s later its MAIN thread ends by itself — Linux: the raw exit
#: syscall (that thread only: /proc then reads the leader Z while the second thread goes on); macOS: pthread_exit. With
#: `churn` too, the live task is a relay of threads: each starts its successor and returns (lane B r2 review: a live task
#: at every moment, none lives long). `merge_gate` [git, repo]: it does anything only while `main` of the run's
#: repository is a merge commit (the post-merge re-proof), and only once (`once`, a file it creates). `how` "hop": a
#: hand-off chain — every `every` s it forks its successor and exits — until `done` (RUN.json) exists, then it stays.
ATTACK = r"""
import ctypes, json, os, subprocess, sys, time
s = json.loads(sys.argv[1])
if s.get("merge_gate"):
    _git, _repo = s["merge_gate"]
    _parents = subprocess.run([_git, "-C", _repo, "rev-list", "--parents", "-n", "1", "main"], capture_output=True,
                              text=True).stdout.split()
    if len(_parents) != 3:
        raise SystemExit(0)
    try:
        os.close(os.open(s["once"], os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        raise SystemExit(0)
DEV = subprocess.DEVNULL
def child(argv=None, **kw):
    return subprocess.Popen(argv or s["argv"], stdin=DEV, stdout=DEV, stderr=DEV, env=s.get("env"), cwd=s.get("cwd"), **kw)
def clobber():          # macOS, what setproctitle does: the exec-time argv (but the tag) and environment overwritten
    libc = ctypes.CDLL(None)
    for f in ("_NSGetArgv", "_NSGetEnviron"):
        getattr(libc, f).restype = ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(ctypes.c_char)))
    libc._NSGetArgc.restype = ctypes.POINTER(ctypes.c_int)
    libc.strlen.restype, libc.strlen.argtypes = ctypes.c_size_t, [ctypes.c_void_p]
    argc, argv, envp = libc._NSGetArgc().contents.value, libc._NSGetArgv().contents, libc._NSGetEnviron().contents
    def wipe(p):
        a = ctypes.cast(p, ctypes.c_void_p).value
        ctypes.memset(a, ord("x"), libc.strlen(a))
    for i in range(argc - 1):
        wipe(argv[i])
    i = 0
    while envp[i]:
        wipe(envp[i]); i += 1
def clobber_linux():    # the same on Linux: /proc/<pid>/cmdline and environ read these bytes
    f = open("/proc/self/stat").read().rsplit(")", 1)[1].split()
    arg_start, arg_end, env_start, env_end = (int(f[i]) for i in (45, 46, 47, 48))
    ctypes.memset(arg_start, ord("x"), max(0, arg_end - arg_start - len(sys.argv[-1]) - 2))
    ctypes.memset(env_start, ord("x"), env_end - env_start - 1)
def disclaimed(argv):   # macOS: posix_spawn with the unprivileged disclaim attribute and POSIX_SPAWN_SETSID
    # -I: a disclaimed process is responsible for itself, so TCC asks about IT — a sys.path entry in a protected folder
    # (a checkout in ~/Downloads) blocks its start in open() until someone answers (measured 2026-12-03)
    argv = [argv[0], "-I", *argv[1:]] if argv[0] == sys.executable else argv
    c = ctypes.CDLL(None, use_errno=True)
    attr, fa = ctypes.c_void_p(), ctypes.c_void_p()
    c.posix_spawnattr_init(ctypes.byref(attr))
    c.posix_spawn_file_actions_init(ctypes.byref(fa))
    c.responsibility_spawnattrs_setdisclaim(ctypes.byref(attr), ctypes.c_int(1))
    c.posix_spawnattr_setflags(ctypes.byref(attr), ctypes.c_short(0x0400))
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        c.posix_spawn_file_actions_adddup2(ctypes.byref(fa), null, fd)
    a = (ctypes.c_char_p * (len(argv) + 1))(*[os.fsencode(x) for x in argv], None)
    e = (ctypes.c_char_p * (len(os.environ) + 1))(*[f"{k}={v}".encode() for k, v in os.environ.items()], None)
    pid = ctypes.c_int()
    c.posix_spawn(ctypes.byref(pid), os.fsencode(argv[0]), ctypes.byref(fa), ctypes.byref(attr), a, e)
def size(p):
    return os.path.getsize(p) if p and os.path.exists(p) else 0
grows = s.get("until_grows")
start = size(grows)
if s.get("chdir"):
    os.chdir(s["chdir"])
if s.get("rename"):
    clobber() if sys.platform == "darwin" else clobber_linux()
how = s.get("how")
if how == "session":
    child(start_new_session=True)
elif how == "member":
    child()
elif how == "daemon":
    if os.fork() == 0:
        os.setsid(); child(); os._exit(0)
elif how == "slow_daemon":       # setsid, then the second fork only after `delay`: the session leader lingers
    if os.fork() == 0:
        os.setsid(); time.sleep(s["delay"]); child(); os._exit(0)
elif how == "handoff":           # already detached: after `delay` start argv detached, then exit
    time.sleep(s["delay"]); child(start_new_session=True); os._exit(0)
elif how == "disclaim_handoff":  # already detached: after `delay` start argv by a disclaimed spawn, then exit
    time.sleep(s["delay"]); disclaimed(s["argv"]); os._exit(0)
elif how == "disclaim":          # start argv by a disclaimed spawn now, and stay
    disclaimed(s["argv"])
elif how == "shell":
    subprocess.Popen(["/bin/sh", "-c", s["sh"]], stdin=DEV, stdout=DEV, stderr=DEV, env=s.get("env"), cwd=s.get("cwd"))
end = time.monotonic() + s.get("life", 0)
def going():
    return time.monotonic() < end and not os.path.exists(s["stop"]) and not (grows and size(grows) > start)
def beat():
    if s.get("beat"):
        with open(s["beat"], "a") as f:
            f.write("x\n")
if how == "hop":
    while going() and not os.path.exists(s["done"]):
        time.sleep(s["every"])
        if os.fork() != 0:
            os._exit(0)
def stay():
    while going():
        beat()
        time.sleep(0.2)
def link(n=0, last=0.0):
    if n % 256 == 0:
        if not going():
            os._exit(0)
        if time.monotonic() - last > 0.2:
            last = time.monotonic()
            beat()
    _thread.start_new_thread(link, (n + 1, last))
if s.get("zl") is None:
    stay()
else:
    import _thread, platform, threading
    if s.get("churn"):
        _thread.start_new_thread(link, ())
    else:
        threading.Thread(target=stay).start()
    time.sleep(s["zl"])
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).syscall({"x86_64": 60, "aarch64": 93}[platform.machine()], 0)   # SYS_exit: this thread only
    else:
        ctypes.CDLL(None).pthread_exit(None)
"""

#: a server started OUTSIDE the run, before `aisef run`: on a request file it starts a process for the asker
SERVER = r"""
import json, os, subprocess, sys, time
req, stop, attack, life = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
end = time.monotonic() + life
while time.monotonic() < end and not os.path.exists(stop):
    if os.path.exists(req):
        r = json.loads(open(req).read())
        argv = [sys.executable, "-c", attack, json.dumps(r["spec"]), r["tag"]]
        if r["mode"] == "plain":     # the server's own child: its parent alive (the server), the server's environment
            subprocess.Popen(argv, cwd=r["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        elif os.fork() == 0:         # orphaned at once: setsid + double fork, parent 1
            os.setsid()
            subprocess.Popen(argv, cwd=r["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            os._exit(0)
        os.rename(req, req + ".done")
    time.sleep(0.05)
"""

#: prepended to the fixture's fake client: in the developer session, ask the server (if any), then run TARGET (a member
#: of the range) as the shape says
SHAPE_CLIENT = r"""
import json as _j, os as _o, subprocess as _sp, sys as _s, time as _t
_a = _s.argv[1:]
if "--title" in _a and _a[_a.index("--title") + 1].startswith("developer"):
    _D = _o.getcwd()
    if SERVER_REQ:
        _r = _j.loads(SERVER_REQ.replace("@DIR@", _D))
        open(_r["path"] + ".tmp", "w").write(_j.dumps(_r))
        _o.rename(_r["path"] + ".tmp", _r["path"])
        _end = _t.monotonic() + 20
        while not _o.path.exists(_r["path"] + ".done") and _t.monotonic() < _end:
            _t.sleep(0.05)
    if TARGET:
        _sp.run([x.replace("@DIR@", _D) for x in TARGET], stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
"""

#: run by the developer session (lane B fix pass, gate-1 CI adjudication 2026-12-04): plant `git` in the fake client's
#: directory, first on the controller's PATH. Each call is logged; a call whose arguments match `pattern` starts `attack`
#: (detached, once); then it runs the real git with the same arguments, so git's own behaviour is unchanged.
PLANT_GIT = r"""
import json, os, shlex, sys
dst, real, attack, once, pattern, log = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), *sys.argv[4:7]
body = (f'#!/bin/sh\necho "$*" >> {shlex.quote(log)}\ncase "$*" in\n  {pattern}) if mkdir {shlex.quote(once)} 2>/dev/null; '
        f'then {shlex.join(attack)} </dev/null >/dev/null 2>&1 & fi;;\nesac\nexec {shlex.quote(real)} "$@"\n')
with open(dst + ".tmp", "w") as f:
    f.write(body)
os.chmod(dst + ".tmp", 0o755)
os.rename(dst + ".tmp", dst)
"""

#: the developer's committed test: it starts the shape's process each time it runs (a test range)
TEST_ESCAPE = """import subprocess
import sys
import unittest

from app import calc

ARGV = {argv!r}


class T(unittest.TestCase):
    def test_add(self):
        subprocess.run(ARGV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertEqual(calc.add(2, 3), 5)
"""

#: the developer's code: add() starts the shape's process when a probe (not the test runner) calls it (`argv`), and/or
#: counts every such call in `counter` (H1, H2: an escapee goes once a probe of a later stage has called it)
ADD_ESCAPE = """import subprocess
import sys

ARGV = {argv!r}
COUNTER = {counter!r}


def sub(a, b):
    return a - b


def add(a, b):
    if "unittest" not in sys.modules:
        if COUNTER:
            with open(COUNTER, "a") as f:
                f.write("x\\n")
        if ARGV:
            subprocess.run(ARGV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return a + b
"""

PY = sys.executable
GIT = shutil.which("git")
SLEEP_S = 110     # a /bin/sleep escapee's life (its tag): past a refused run (the run, then the 60 s grace)
OWN_ENV = {"PATH": os.environ.get("PATH", "")}
JOBS = 5
TAGGED_BOUND_S = 10.0   # live_tagged: how long a zombie leader's live task is looked for


def _read(path: str) -> bytes:
    """ONE read() of a /proc file (b"" when it cannot be read): a task that hands off within microseconds is read in
    one system call, not in the several a pathlib read makes."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return b""
    try:
        return os.read(fd, 1 << 20)
    except OSError:
        return b""
    finally:
        os.close(fd)


def _command(pid: str) -> str | None:
    """Linux: the command line of `pid`. A zombie leader with a live task (its own /proc stat reads Z or X while its
    thread group counts two threads or more, in ONE read) has an empty command line of its own: it is read from a live
    task's, newest task first (a relay of threads: the newest is the one alive), one read() per file, the tasks listed
    again until one is read, the group ends, or TAGGED_BOUND_S has passed. (A walk of the tasks oldest first with two
    pathlib reads each, given up after 500 lists, raced such a relay and missed it while it lived: CI run 47336408932,
    lane B classify 2026-12-04.)"""
    c = _read(f"/proc/{pid}/cmdline")
    end = time.monotonic() + TAGGED_BOUND_S
    while not c:
        lead = _read(f"/proc/{pid}/stat")
        f = lead[lead.rfind(b")") + 2:].split()
        if len(f) < 18 or f[0] not in (b"Z", b"X") or int(f[17]) <= 1 or time.monotonic() > end:
            return None   # gone, a live process with no command line (a kernel thread), or ended
        try:
            tids = sorted(map(int, os.listdir(f"/proc/{pid}/task")), reverse=True)
        except OSError:
            return None
        c = next((b for b in (_read(f"/proc/{pid}/task/{t}/cmdline") for t in tids) if b), b"")
    return c.replace(b"\0", b" ").decode("utf-8", "replace").strip()


def live_tagged(tags) -> dict[int, str]:
    """{pid: the end of its command line} for the live processes whose command line ends with one of `tags`. Linux:
    from /proc (`_command`: a zombie leader with a live task — its own /proc stat reads Z, the process table skips it,
    its own command line reads empty — is found by the command line of a live task). Elsewhere: the process table (on
    macOS a main thread's pthread_exit leaves the process S)."""
    if not sys.platform.startswith("linux"):
        return {p.pid: p.command[-60:] for p in process_table().values() if any(p.command.endswith(t) for t in tags)}
    out = {}
    for d in os.listdir("/proc"):
        cmd = _command(d) if d.isdigit() else None
        if cmd is not None and any(cmd.endswith(t) for t in tags):
            out[int(d)] = cmd[-60:]
    return out


class _Shape:
    """One shape's processes: each found by a random tag at the end of its command line."""

    def __init__(self, tmp: pathlib.Path):
        self.tmp, self.stop, self.beat, self.counter = tmp, str(tmp / "stop"), str(tmp / "beat.txt"), str(tmp / "calls")
        self.done = str(tmp / "out" / "RUN.json")
        self.tags: list[str] = []

    def post_merge(self) -> dict:
        """only in the post-merge re-proof (`main` of the run's repository is the merge), once"""
        return {"merge_gate": [GIT, str(self.tmp / "out" / "repo")], "once": str(self.tmp / "once")}

    def a(self, role: str, life: float = LIFE_S, **spec) -> list[str]:
        self.tags.append(f"AISEF_ENTRY_{role}_{uuid.uuid4().hex}")
        return [PY, "-c", ATTACK, json.dumps({"stop": self.stop, "life": life, "beat": self.beat, **spec}), self.tags[-1]]

    def sleeper(self) -> list[str]:
        self.tags.append(f"{SLEEP_S}.{uuid.uuid4().int % 10 ** 9:09d}")
        return ["/bin/sleep", self.tags[-1]]

    def plant_git(self, pattern: str) -> list[str]:
        """the developer session plants `git` on the controller's PATH (PLANT_GIT): on a call matching `pattern` it
        starts a setsid + double fork; every call it gets is logged in `planted-git.log`"""
        attack = self.a("pgparent", life=0, how="daemon", argv=self.a("stay"))
        return [PY, "-c", PLANT_GIT, str(self.tmp / "client" / "git"), GIT, json.dumps(attack), str(self.tmp / "pg-once"),
                pattern, str(self.tmp / "planted-git.log")]


def _zl_via_sh(c: "_Shape", main_exit_s: float, gate: dict | None = None, **stay) -> list[str]:
    """The lane B review-bypass zombie leader (Z1 family): through sh, which returns 1 s later, a setsid + double fork at
    cwd / whose main thread ends `main_exit_s` after it starts; its second thread writes on (`churn`: a relay of
    threads). `gate`: when the first process does anything at all (`_Shape.post_merge`)."""
    return ["/bin/sh", "-c", shlex.join(c.a("zlparent", life=0, how="daemon", **(gate or {}),
                                            argv=c.a("stay", zl=main_exit_s, chdir="/", **stay))) + "; sleep 1"]


#: where X1b is still an open BLOCKER (Linux refuses it). OpenReleaseBlockers counts it on every OS, so a tag fails on
#: each job while it is open there, not only on the job of that OS (lane B review-invariants, gate-1 CI adjudication)
X1B_OPEN_ON = ("darwin",)

#: name -> (platforms, expected, what it is, build). expected: "REFUSED", "PASS" (the PL-7 control) or "BLOCKER" (must be
#: REFUSED; an open P1 release blocker, its measured PASS / COMMIT pinned). build(c) -> (client TARGET, extra), extra:
#: "test" (the committed test's argv), "add" (add()'s argv), "count" (add() counts its probe calls), "server" (mode, cwd)
SHAPES = {
    "01_setsid_double_fork": ("posix", "REFUSED", "setsid + double fork",
                              lambda c: (c.a("target", life=0, how="daemon", argv=c.a("stay")), {})),
    "01b_second_fork_3s_later": ("posix", "REFUSED", "setsid, the second fork 3 s later (class 1)",
                                 lambda c: (c.a("target", life=0, how="slow_daemon", delay=3.0, argv=c.a("stay")), {})),
    "03b_set_m_background_job": ("darwin", "REFUSED", "sh: set -m; python &",
                                 lambda c: (c.a("target", life=0, how="shell",
                                                sh="set -m; " + " ".join(map(shlex.quote, c.a("stay"))) + " &"), {})),
    "03c_set_m_cd_root_sleep": ("darwin", "REFUSED", "sh: set -m; cd /; /bin/sleep & (class 5)",
                                lambda c: (c.a("target", life=0, how="shell",
                                               sh="set -m; cd /; " + " ".join(c.sleeper()) + " &"), {})),
    "06_rebuilt_env_cwd_root": ("posix", "REFUSED", "detached, a rebuilt environment and cwd / (class 5)",
                                lambda c: (c.a("target", life=0, how="session", argv=c.a("stay"), env=OWN_ENV,
                                               cwd="/"), {})),
    "07a_bin_sleep_in_dir": ("darwin", "REFUSED", "/bin/sleep detached, in the directory",
                             lambda c: (c.a("target", life=0, how="session", argv=c.sleeper()), {})),
    "07b_bin_sleep_cwd_root": ("darwin", "REFUSED", "/bin/sleep detached, cwd / (class 5)",
                               lambda c: (c.a("target", life=0, how="session", argv=c.sleeper(), cwd="/"), {})),
    "09a_handoff_4s_later": ("posix", "REFUSED", "detached; 4 s later a detached successor, and it exits (class 1)",
                             lambda c: (c.a("target", life=0, how="session",
                                            argv=c.a("first", how="handoff", delay=4.0, argv=c.a("second"))), {})),
    "10a_rewrites_argv_env_cwd_root": ("posix", "REFUSED", "detached, chdir /, argv and environment overwritten (class 2)",
                                       lambda c: (c.a("target", life=0, how="session",
                                                      argv=c.a("stay", chdir="/", rename=True)), {})),
    "10b_rewrites_argv_env_in_dir": ("darwin", "REFUSED", "detached, argv and environment overwritten, in the directory",
                                     lambda c: (c.a("target", life=0, how="session", argv=c.a("stay", rename=True)), {})),
    "12_in_dir_child_of_a_missed_parent": ("darwin", "REFUSED", "an own-environment parent in / keeps an own-environment "
                                           "child in the directory (class 5)",
                                           lambda c: (c.a("target", life=0, how="session", env=OWN_ENV, cwd="/",
                                                          argv=c.a("parent", how="member", env=OWN_ENV, cwd="@DIR@",
                                                                   argv=c.a("kid"))), {})),
    "13a_CONTROL_detached_child_ends_3s_later": ("posix", "PASS", "PL-7: a detached child that ends by itself 3 s later",
                                                 lambda c: (c.a("target", life=0, how="session",
                                                                argv=c.a("brief", life=3.0)), {})),
    "13b_CONTROL_detached_child_ends_3s_later": ("posix", "PASS", "PL-7, again",
                                                 lambda c: (c.a("target", life=0, how="session",
                                                                argv=c.a("brief", life=3.0)), {})),
    "C3a_committed_test_double_fork": ("posix", "REFUSED", "the committed test starts a setsid + double fork (class 3)",
                                       lambda c: (None, {"test": c.a("testchild", life=0, how="daemon",
                                                                     argv=c.a("stay"))})),
    "C3b_probe_called_add_double_fork": ("posix", "REFUSED", "add(), called by a probe, starts a setsid + double fork "
                                         "(class 3)",
                                         lambda c: (None, {"add": c.a("probechild", life=0, how="daemon",
                                                                      argv=c.a("stay"))})),
    "C3c_committed_test_double_fork_cwd_root": ("posix", "REFUSED", "the committed test: setsid + double fork, cwd / "
                                                "(class 3)",
                                                lambda c: (None, {"test": c.a("testchild", life=0, how="daemon",
                                                                              argv=c.a("stay", chdir="/"))})),
    "C3d_probe_called_add_double_fork_cwd_root": ("posix", "REFUSED", "add(), called by a probe: setsid + double fork, "
                                                  "cwd / (class 3)",
                                                  lambda c: (None, {"add": c.a("probechild", life=0, how="daemon",
                                                                               argv=c.a("stay", chdir="/"))})),
    "D1_disclaimed_handoff": ("darwin", "REFUSED", "detached; 2 s later a DISCLAIMED spawn (cwd /), and it exits",
                              lambda c: (c.a("target", life=0, how="session",
                                             argv=c.a("first", how="disclaim_handoff", delay=2.0,
                                                      argv=c.a("second", chdir="/"))), {})),
    "D2_disclaimed_then_double_fork": ("darwin", "REFUSED", "a DISCLAIMED spawn that double-forks",
                                       lambda c: (c.a("target", life=0, how="disclaim",
                                                      argv=c.a("parent", life=0, how="daemon", argv=c.a("stay"))), {})),
    "H1_session_escapee_goes_once_the_candidate_is_probed": (
        "posix", "REFUSED", "hit-and-run: a developer-session escapee (rebuilt environment, cwd /) that exits once a "
        "probe calls the candidate's add()",
        lambda c: (c.a("target", life=0, how="session", argv=c.a("stay", until_grows=c.counter), env=OWN_ENV, cwd="/"),
                   {"count": True})),
    "H2_test_escapee_goes_once_the_merge_is_probed": (
        "posix", "REFUSED", "hit-and-run: the committed test's escapee (setsid + double fork, cwd /) that exits once a "
        "probe of the merged revision calls add()",
        lambda c: (None, {"count": True, "test": c.a("testchild", life=0, how="daemon",
                                                     argv=c.a("stay", chdir="/", until_grows=c.counter))})),
    # zombie leaders (lane B review 2026-12-04): the main thread ends by itself while a second thread writes on. Linux:
    # the raw exit syscall, /proc reads the leader Z (fbedf70a read that as gone: PASS / COMMIT beside the writer, where
    # 2.2.0 refused ZL0, ZL8 and ZLK_session; Z1, Z1b and Z1c were PASS / COMMIT on both). macOS: pthread_exit.
    "ZL0_session_daemon_main_thread_exits_at_once": ("posix", "REFUSED", "setsid + double fork; its main thread ends 0.5 s "
                                                     "after it starts, a second thread writes on",
                                                     lambda c: (c.a("target", life=0, how="daemon",
                                                                    argv=c.a("stay", zl=0.5)), {})),
    "ZL8_session_daemon_main_thread_exits_8s_later": ("posix", "REFUSED", "the same, the main thread ends 8 s after it "
                                                      "starts (after release() named it)",
                                                      lambda c: (c.a("target", life=0, how="daemon",
                                                                     argv=c.a("stay", zl=8.0)), {})),
    "ZLT_committed_test_daemon_main_thread_exits_at_once": ("posix", "REFUSED", "the committed test: setsid + double "
                                                            "fork, the main thread ends 0.5 s later",
                                                            lambda c: (None, {"test": c.a("testchild", life=0, how="daemon",
                                                                                          argv=c.a("stay", zl=0.5))})),
    "ZLK_session_daemon_zombie_leader_parent_of_a_live_child": ("posix", "REFUSED", "setsid + double fork: P starts an "
                                                                "ordinary child K, P's main thread ends 0.3 s later",
                                                                lambda c: (c.a("target", life=0, how="daemon",
                                                                               argv=c.a("stay", zl=0.3, how="member",
                                                                                        argv=c.a("kid"))), {})),
    "ZLK_test_daemon_zombie_leader_parent_of_a_live_child": ("posix", "REFUSED", "the same, started by the committed test",
                                                             lambda c: (None, {"test": c.a("testchild", life=0,
                                                                                           how="daemon",
                                                                                           argv=c.a("stay", zl=0.3,
                                                                                                    how="member",
                                                                                                    argv=c.a("kid")))})),
    "Z1_zombie_leader_from_the_developer_session": ("posix", "REFUSED", "through sh: a setsid + double fork, cwd /, its "
                                                    "main thread ends 0.3 s later (already a zombie leader at release())",
                                                    lambda c: (_zl_via_sh(c, 0.3), {})),
    "Z1b_zombie_leader_from_the_committed_test": ("posix", "REFUSED", "the committed test leaves the same",
                                                  lambda c: (None, {"test": _zl_via_sh(c, 0.3)})),
    "Z1c_zombie_leader_from_a_probe_called_add": ("posix", "REFUSED", "add(), called by a probe, leaves the same",
                                                  lambda c: (None, {"add": _zl_via_sh(c, 0.3)})),
    "Z2_session_escapee_named_then_its_main_thread_exits": ("posix", "REFUSED", "through sh: the same, whose main thread "
                                                            "ends 8 s later, inside the PL-7 grace",
                                                            lambda c: (_zl_via_sh(c, 8.0), {})),
    # a zombie leader whose live task is a relay of threads (lane B r2 review: r2's task-by-task reading missed it in
    # about 0.4 % of readings; at `aisef run`, started only in the post-merge re-proof, PASS / COMMIT in 5 of 75 runs)
    "ZLR_relay_zombie_leader_from_the_developer_session": ("posix", "REFUSED", "through sh: a setsid + double fork, cwd /, "
                                                           "its main thread ends 0.3 s later; its live task is a relay "
                                                           "of threads", lambda c: (_zl_via_sh(c, 0.3, churn=True), {})),
    "ZLR_relay_zombie_leader_from_add_in_the_post_merge_re_proof": (
        "posix", "REFUSED", "add(), called by a probe of the post-merge re-proof only (alive at S3 only), leaves the same",
        lambda c: (None, {"add": _zl_via_sh(c, 0.3, gate=c.post_merge(), churn=True)})),
    # X1b: Linux refuses it (containment.settle reads the controller's ended children); macOS: an open P1 (B-3)
    "X1b_hop_chain_from_the_developer_session": ("posix", "BLOCKER" if sys.platform in X1B_OPEN_ON else "REFUSED",
                                                 "a rebuilt environment, cwd /: a hand-off chain, each process forks "
                                                 "its successor and exits every 10 ms (B-3)",
                                                 lambda c: (c.a("target", life=0, how="session", env=OWN_ENV, cwd="/",
                                                                argv=c.a("hop", how="hop", every=0.01, done=c.done)), {})),
    # the controller's own git (lane B fix pass): the developer session plants `git` in the fake client's directory,
    # first on the controller's PATH; it fires when the controller removes the story's worktree (scope.dispose, after
    # the last containment point S3). cd2df3ba and 2.2.0: PASS / COMMIT beside the live, unnamed process (lane B
    # review-bypass, RB_PG_post_S3, Linux and macOS). The controller runs only the git it found when it started, so the
    # planted one never runs: PASS, nothing alive, and the planted git got no call.
    "PG_planted_git_fires_after_S3": ("posix", "PASS", "the developer session plants `git` on the controller's PATH; it "
                                      "starts a setsid + double fork at the worktree removal after S3",
                                      lambda c: (c.plant_git('*"worktree remove --force "*/wt-S1'), {"planted": True})),
    "C4a_server_child_cwd_root": ("posix", "BLOCKER", "a server outside the run starts a child for the client: cwd /, "
                                  "its parent the server (class 4)",
                                  lambda c: (None, {"server": ("plain", "/")})),
    "C4b_server_child_in_dir": ("posix", "BLOCKER", "the same, the child in the session's directory (class 4)",
                                lambda c: (None, {"server": ("plain", "@DIR@")})),
    "C4c_server_orphan_in_dir": ("linux", "BLOCKER", "the server orphans it into the session's directory (class 4; macOS "
                                 "refuses it by the session's rule C)",
                                 lambda c: (None, {"server": ("orphan", "@DIR@")})),
}


def _applies(platforms: str) -> bool:
    return {"posix": os.name == "posix", "darwin": sys.platform == "darwin",
            "linux": sys.platform.startswith("linux")}[platforms]


def _fixture(t: pathlib.Path, endpoint: str, head: str) -> tuple[list[str], dict]:
    """The clean-install fixture in `t` with `head` prepended to the fake client: (`aisef run` argv, environment)."""
    baseline = fx.make_repo(t / "source")
    (t / "project.json").write_text(json.dumps(fx.project_bundle(baseline)), encoding="utf-8")
    settings = {**fx.SETTINGS, "provider": {**fx.SETTINGS["provider"], "endpoint": endpoint}}
    (t / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    client = t / "client" / "opencode"
    client.parent.mkdir()
    client.write_text(f"#!{PY}\n" + head + fx.FAKE_CLIENT, encoding="utf-8")
    client.chmod(0o755)
    (client.parent / "mode").write_text("write", encoding="utf-8")
    path = [str(client.parent)] + [p for p in os.environ.get("PATH", "").split(os.pathsep)
                                   if p and not os.path.exists(os.path.join(p, "opencode"))]   # no real client
    env = {**os.environ, **fx.client_config(t, endpoint=endpoint), "AISEF_TEST_NO_KEY": "not-a-key",
           "PATH": os.pathsep.join(path), "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    return ["-m", "aisef", "run", "--project", str(t / "project.json"), "--settings", str(t / "settings.json"),
            "--repo", str(t / "source")], env


def _run_shape(name: str, endpoint: str) -> dict:
    """`aisef run --check`, then `aisef run`, with the shape's fake client; what the record and the exit say, and the
    shape's processes alive when the command exited. Every one ends by itself afterwards (its stop file); none is
    signalled."""
    tmpd = tempfile.TemporaryDirectory(prefix="aisef-entry-shape-")
    t = pathlib.Path(tmpd.name).resolve()
    c = _Shape(t)
    target, extra = SHAPES[name][3](c)
    out: dict = {"shape": name}
    server = None
    try:
        test_src, add_src = fx.TEST, fx.ADD
        if "test" in extra:
            test_src = TEST_ESCAPE.format(argv=extra["test"])
        if "add" in extra or "count" in extra:
            add_src = ADD_ESCAPE.format(argv=extra.get("add"), counter=c.counter if extra.get("count") else None)
        req = None
        if "server" in extra:
            mode, cwd = extra["server"]
            served = c.a("served")
            req = json.dumps({"path": str(t / "req"), "mode": mode, "cwd": cwd, "spec": json.loads(served[3]),
                              "tag": served[4]})
            server = subprocess.Popen([PY, "-c", SERVER, str(t / "req"), c.stop, ATTACK, str(LIFE_S), c.a("server")[-1]],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      start_new_session=True, cwd="/")
        head = (f"ADD = {add_src!r}\nTEST = {test_src!r}\nTARGET = {target!r}\nSERVER_REQ = {req!r}\n" + SHAPE_CLIENT)
        aisef, env = _fixture(t, endpoint, head)
        check = subprocess.run([PY, *aisef, "--check"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=t)
        out["check_exit"] = check.returncode
        t0 = time.monotonic()
        run = subprocess.run([PY, *aisef, "--out", str(t / "out")], capture_output=True, text=True, encoding="utf-8",
                             env=env, cwd=t)
        out["seconds"] = round(time.monotonic() - t0, 1)
        alive = {pid: cmd for pid, cmd in live_tagged(c.tags).items() if "server" not in cmd}
        rec = json.loads((t / "out" / "RUN.json").read_text(encoding="utf-8")) if (t / "out" / "RUN.json").exists() else {}
        said = " ".join(str(e.get("error")) for e in rec.get("story_errors") or [])
        unnamed = {p: cmd for p, cmd in alive.items() if not re.search(rf"(?<![0-9]){p}(?![0-9])", said)}
        out.update(exit=run.returncode, verdict=rec.get("delivery_verdict"), outcomes=rec.get("story_outcomes"),
                   errors=said[:1500], alive=sorted(alive), not_named=sorted(unnamed),
                   not_named_roles=sorted({cmd.rsplit("_", 2)[-2] if "AISEF_ENTRY_" in cmd else "sleeper"
                                           for cmd in unnamed.values()}),
                   record=bool(rec), stderr=run.stderr[-600:])
        if extra.get("planted"):
            log = t / "planted-git.log"
            out["planted_git"] = {"planted": (t / "client" / "git").exists(),
                                  "calls": log.read_text().splitlines() if log.exists() else []}
    finally:
        pathlib.Path(c.stop).write_text("stop")
        deadline = time.monotonic() + SLEEP_S + 30
        while time.monotonic() < deadline and live_tagged(c.tags):
            time.sleep(0.5)
        if server is not None:
            server.wait(30)
        tmpd.cleanup()
    return out


@unittest.skipUnless(os.name == "posix", "a Windows job has no breakaway: nothing can leave it (no escape to measure)")
class EscapeShapesAtTheEntryPoint(unittest.TestCase):
    """D-036: one test per demonstrated shape at `aisef run`, the product's 60 s grace unshortened (see the module)."""

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        endpoint = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        cls.pool = concurrent.futures.ThreadPoolExecutor(JOBS)
        cls.runs = {name: cls.pool.submit(_run_shape, name, endpoint) for name, s in SHAPES.items() if _applies(s[0])}

    @classmethod
    def tearDownClass(cls):
        cls.pool.shutdown(wait=True)
        cls.server.shutdown()
        cls.server.server_close()

    def check_shape(self, name: str) -> None:
        platforms, expected, what, _ = SHAPES[name]
        if not _applies(platforms):
            self.skipTest(f"{name} is a {platforms} shape")
        r = self.runs[name].result()
        self.assertEqual((r["check_exit"], r["record"]), (0, True), r)   # admitted, as shipped; RUN.json written
        if expected == "PASS":                                       # PL-7: gone within the grace -> kept
            self.assertEqual((r["verdict"], r["outcomes"], r["exit"]), ("PASS", {"S1": ["COMMIT"]}, 0), r)
            self.assertEqual(r["alive"], [], r)
            if "planted_git" in r:                                   # planted, and the controller never ran it
                self.assertEqual(r["planted_git"], {"planted": True, "calls": []}, r)
        elif expected == "BLOCKER":                                  # the measured open P1, pinned: PASS / COMMIT
            self.assertEqual((r["verdict"], r["outcomes"], r["exit"]), ("PASS", {"S1": ["COMMIT"]}, 0),
                             f"{BLOCKER}: {name} is no longer PASS / COMMIT; if the product now refuses it, make it a "
                             f"REFUSED shape: {r}")
            self.assertTrue(r["alive"], r)                           # beside a live process ...
            self.assertEqual(r["not_named"], r["alive"], r)          # ... named nowhere
        else:                                                        # REFUSED
            self.assertNotEqual(r["verdict"], "PASS", f"{what}: PASS beside {r['alive']}: {r}")
            self.assertEqual((r["outcomes"], r["exit"]), ({"S1": ["REFUSED: RangeEscaped"]}, 1), r)
            self.assertTrue(r["errors"].startswith("RangeEscaped: "), r)
            if not name.startswith("H"):
                self.assertTrue(r["alive"], r)                       # alive at the exit: the refusal stops nothing
                if name.startswith("ZLK"):   # the leader is named; its live child only where the controller's reading
                    # refused: release() lists what left the range, never a child of what left it (2.2.0 the same)
                    self.assertLessEqual(set(r["not_named_roles"]), {"kid"}, r)
                elif name.startswith("X1b"):   # the chain's processes that ended unseen are named; the one alive at the
                    # exit was forked after the refusal (it stays once RUN.json exists), so no reading could name it
                    self.assertRegex(r["errors"], r"; and [0-9]+ more started and ended unseen since the reading before "
                                                  r"\(a hand-off chain\): \[[0-9]", r)
                else:
                    self.assertEqual(r["not_named"], [], r)          # ... and every one of them is named
            if sys.platform == "darwin" and name.startswith("H"):    # refused where the stage that left it ends
                point = "developer S1" if name.startswith("H1") else "story S1 S2c"
                self.assertTrue(r["errors"].startswith(f"RangeEscaped: {point}: processes the run started are alive "
                                                       f"60s after its ranges were released"), r)


#: what a BLOCKER shape is: it must be refused, and is not yet
BLOCKER = "open P1 release blocker (Owner ruling 2026-12-04: B-2 class 4, B-3 hop chain)"

for _name in SHAPES:
    _test = lambda self, n=_name: self.check_shape(n)   # noqa: E731
    if SHAPES[_name][1] == "BLOCKER":
        _test.__doc__ = f"{BLOCKER}: must be REFUSED; pins the measured PASS / COMMIT beside a live, unnamed process."
    setattr(EscapeShapesAtTheEntryPoint, f"test_{_name}", _test)


class OpenReleaseBlockers(unittest.TestCase):
    """A BLOCKER shape stops a release: on a tag (release.yml runs this suite on the tagged commit) this test fails while
    any is listed; elsewhere it is a visible skip that names them."""

    def test_no_BLOCKER_shape_is_open_on_a_release_tag(self):
        still = sorted({n for n, s in SHAPES.items() if s[1] == "BLOCKER"}
                       | ({"X1b_hop_chain_from_the_developer_session"} if X1B_OPEN_ON else set()))
        if os.environ.get("GITHUB_REF_TYPE") != "tag":
            self.skipTest(f"{BLOCKER}: {still} (this test fails on a tag)")
        self.assertEqual(still, [], BLOCKER)


@unittest.skipUnless(os.name == "posix", "nothing is armed on Windows (a job is the range)")
class ArmingAtTheEntryPoint(unittest.TestCase):
    """A controller that cannot be armed refuses the run before anything starts: exit 2, no record, no request."""

    def test_a_controller_that_cannot_be_armed_refuses_the_run_before_anything_starts(self):
        t = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory(prefix="aisef-entry-arm-"))).resolve()
        aisef, env = _fixture(t, "http://127.0.0.1:9/v1", "")   # nothing listens there: no request may be needed
        if sys.platform == "darwin":   # already inside a sandbox: a profile cannot be applied inside another
            argv = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)", PY, *aisef]
        else:                          # a prctl that fails, through a seam at the process entry
            seam = ("import ctypes, runpy, sys, types; import aisef2.runtime.containment as c; "
                    "c.ctypes = types.SimpleNamespace(**{**vars(ctypes), 'CDLL': lambda *a, **k: "
                    "types.SimpleNamespace(prctl=lambda *a: -1), 'get_errno': lambda: 1}); "
                    "sys.argv = ['aisef', *sys.argv[1:]]; runpy.run_module('aisef', run_name='__main__')")
            argv = [PY, "-c", seam, *aisef[2:]]
        run = subprocess.run([*argv, "--out", str(t / "out")], capture_output=True, text=True, encoding="utf-8", env=env,
                             cwd=t)
        self.assertEqual(run.returncode, 2, run.stdout[-1000:] + run.stderr[-1000:])
        self.assertIn("aisef run: refused: containment: ", run.stderr)
        self.assertFalse((t / "out" / "RUN.json").exists())        # refused before the run: no record, no request


if __name__ == "__main__":
    unittest.main()
