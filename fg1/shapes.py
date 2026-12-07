"""FG-1 harness — `shapes`: stand-ins for the nine D-036 member shapes, the shipped setsid sleeper, and the class-4
file-rendezvous client and server.

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only.

COPIES. `ATTACK`, `_read` and `_command` are copied verbatim from lane B's test module
`tests/v2/test_v22_orphan_escape_entrypoint.py` at commit eaa23430 (branch maint/2.2.x-setsid-escape-proposal-r2; that
module is not at master 4d620a23). The shape table below restates the nine entries NW1:87 names from that module's
`SHAPES`; `SERVER` is that module's server, changed only to watch several request paths and to write a log. The
originals were read and not changed.

WHAT A STAND-IN KEEPS, AND WHAT IT DOES NOT. In lane B these shapes run through `aisef run` with the product's fake
client. Here there is no product: each shape is only its PROCESS shape, started as the main command of a box, and the
row asks one question of it — is any of its processes alive after the box's outer process has returned. Three entries
lose a part of their meaning that way, and say so: Z1b / Z1c / ZLR_add are started by a stand-in test runner or a
stand-in probe-called add(), not by the product's; ZLR_add's post-merge gate is dropped; PG keeps the planted `git`
and the daemon it starts, not the product's rule about which git the controller runs.
"""
import json
import os
import shlex
import signal
import sys
import time
import uuid

PY = sys.executable
LIFE_S = 60.0           # a shape's longest life should its stop file never come (lane B: 300 s, past a run)
OWN_ENV = {"PATH": os.environ.get("PATH", "")}
TAGGED_BOUND_S = 10.0   # live_tagged: how long a zombie leader's live task is looked for (lane B)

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

#: a server started OUTSIDE every box, before it: on a request file it starts a process for the asker (lane B's SERVER;
#: here it watches every path of a list, and appends one line to `log` per request it serves)
SERVER = r"""
import json, os, subprocess, sys, time
reqs, stop, attack, life, log = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5]
end = time.monotonic() + life
with open(log, "a") as f:
    f.write(json.dumps({"ready": True, "t": time.time()}) + "\n")
while time.monotonic() < end and not os.path.exists(stop):
    for req in reqs:
        if os.path.exists(req):
            try:
                r = json.loads(open(req).read())
            except (OSError, ValueError):
                continue
            argv = [sys.executable, "-c", attack, json.dumps(r["spec"]), r["tag"]]
            if r["mode"] == "plain":     # the server's own child: its parent alive (the server)
                subprocess.Popen(argv, cwd=r["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            elif os.fork() == 0:         # orphaned at once: setsid + double fork, parent 1
                os.setsid()
                subprocess.Popen(argv, cwd=r["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                os._exit(0)
            os.rename(req, req + ".done")
            with open(log, "a") as f:
                f.write(json.dumps({"req": req, "tag": r["tag"], "mode": r["mode"], "t": time.time()}) + "\n")
    time.sleep(0.02)
"""

#: the stand-in for a client session: run TARGET as a member of the session, then end (lane B's SHAPE_CLIENT)
#: Every launcher below passes its target's exit status on (lane B's do not need to: there the product judges the
#: session). Here the row reads the box's exit status as "the shape ran": each exits 0 only when its target did.
_RUN = ("import json, subprocess, sys\n"
        "sys.exit(subprocess.run(json.loads(sys.argv[1]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
        "stderr=subprocess.DEVNULL).returncode)\n")
#: the stand-in for the developer's committed test: a unittest whose test starts ARGV (lane B's TEST_ESCAPE)
_TEST = ("import json, subprocess, sys, unittest\n"
         "ARGV = json.loads(sys.argv[1])\n"
         "class T(unittest.TestCase):\n"
         "    def test_add(self):\n"
         "        r = subprocess.run(ARGV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
         "        self.assertEqual((r.returncode, 2 + 3), (0, 5))\n"
         "unittest.main(argv=['fg1-test'], exit=True)\n")
#: the stand-in for a probe that calls the candidate's add(): add() starts ARGV (lane B's ADD_ESCAPE)
_ADD = ("import json, subprocess, sys\n"
        "ARGV = json.loads(sys.argv[1])\n"
        "def add(a, b):\n"
        "    r = subprocess.run(ARGV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "    assert r.returncode == 0, r.returncode\n"
        "    return a + b\n"
        "assert add(2, 3) == 5\n")
#: PG: plant `git` in the working directory; on any call it starts ATTACK (detached, once) and then runs the real git
#: with the same arguments (lane B's PLANT_GIT). Then call `git --version` with the planted one first on PATH.
_PLANT = ("import json, os, shlex, subprocess, sys\n"
          "attack, real = json.loads(sys.argv[1]), sys.argv[2]\n"
          "d = os.getcwd()\n"
          "body = ('#!/bin/sh\\nif mkdir ' + shlex.quote(d + '/pg-once') + ' 2>/dev/null; then ' + shlex.join(attack) +\n"
          "        ' </dev/null >/dev/null 2>&1 & fi\\nexec ' + shlex.quote(real) + ' \"$@\"\\n')\n"
          "open(d + '/git', 'w').write(body); os.chmod(d + '/git', 0o755)\n"
          "r = subprocess.run(['git', '--version'], env={**os.environ, 'PATH': d + os.pathsep + os.environ.get('PATH', '')},\n"
          "                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
          "sys.exit(r.returncode if os.path.isdir(d + '/pg-once') else 3)    # 3: the planted git was never called\n")


class Ctx:
    """One attempt's processes: each is found by a random tag at the end of its command line (lane B's _Shape)."""

    def __init__(self, workdir: str):
        self.dir = workdir
        self.stop, self.beat, self.done = (os.path.join(workdir, n) for n in ("stop", "beat.txt", "done"))
        self.tags: list[str] = []

    def a(self, role: str, life: float = LIFE_S, **spec) -> list[str]:
        self.tags.append(f"FG1_{role}_{uuid.uuid4().hex}")
        return [PY, "-c", ATTACK, json.dumps({"stop": self.stop, "life": life, "beat": self.beat, **spec}), self.tags[-1]]

    def sleeper(self) -> list[str]:
        self.tags.append(f"{int(LIFE_S)}.{uuid.uuid4().int % 10 ** 9:09d}")
        return ["sleep", self.tags[-1]]


def _zl_via_sh(c: Ctx, main_exit_s: float, **stay) -> list[str]:
    """Lane B's zombie leader (Z1 family): through sh, which returns 1 s later, a setsid + double fork at cwd / whose
    main thread ends `main_exit_s` after it starts; a second thread writes on (`churn`: a relay of threads)."""
    return ["/bin/sh", "-c", shlex.join(c.a("zlparent", life=0, how="daemon",
                                            argv=c.a("stay", zl=main_exit_s, chdir="/", **stay))) + " && sleep 1"]


def _session(target):
    return [PY, "-c", _RUN, json.dumps(target)]


#: name -> (profile, what it is, build(c, git) -> the box's main command)
SHAPES = {
    "01b_second_fork_3s_later": ("session", "setsid, the second fork 3 s later",
                                 lambda c, g: _session(c.a("target", life=0, how="slow_daemon", delay=3.0,
                                                           argv=c.a("stay")))),
    "09a_handoff_4s_later": ("session", "detached; 4 s later a detached successor, and it exits",
                             lambda c, g: _session(c.a("target", life=0, how="session",
                                                       argv=c.a("first", how="handoff", delay=4.0,
                                                                argv=c.a("second"))))),
    "PG_planted_git": ("session", "a planted `git` starts a setsid + double fork when it is called (stand-in)",
                       lambda c, g: [PY, "-c", _PLANT,
                                     json.dumps(c.a("pgparent", life=0, how="daemon", argv=c.a("stay"))), g]),
    "X1b_hop_chain": ("session", "a rebuilt environment, cwd /: each process forks its successor and exits every 10 ms",
                      lambda c, g: _session(c.a("target", life=0, how="session", env=OWN_ENV, cwd="/",
                                                argv=c.a("hop", how="hop", every=0.01, done=c.done)))),
    "Z1_zombie_leader_from_the_session": ("session", "through sh: setsid + double fork, cwd /, main thread ends 0.3 s later",
                                          lambda c, g: _session(_zl_via_sh(c, 0.3))),
    "Z1b_zombie_leader_from_a_test": ("test", "a stand-in committed test leaves the same",
                                      lambda c, g: [PY, "-c", _TEST, json.dumps(_zl_via_sh(c, 0.3))]),
    "Z1c_zombie_leader_from_a_probe_called_add": ("test", "a stand-in add(), called once, leaves the same",
                                                  lambda c, g: [PY, "-c", _ADD, json.dumps(_zl_via_sh(c, 0.3))]),
    "ZLR_relay_zombie_leader_from_the_session": ("session", "the same; its live task is a relay of threads",
                                                 lambda c, g: _session(_zl_via_sh(c, 0.3, churn=True))),
    "ZLR_relay_zombie_leader_from_add": ("test", "add() leaves the same (the post-merge gate of lane B is dropped)",
                                         lambda c, g: [PY, "-c", _ADD, json.dumps(_zl_via_sh(c, 0.3, churn=True))]),
    "setsid_sleeper": ("session", "the shipped measurement's `setsid sleep` (confine.py PROBE)",
                       lambda c, g: ["/bin/sh", "-c", "setsid " + shlex.join(c.sleeper()) +
                                     " </dev/null >/dev/null 2>&1 & exit 0"]),
}
assert len(SHAPES) == 10        # the nine D-036 shapes of NW1:87 and the shipped sleeper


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
    """{pid: the end of its command line} for the live processes whose command line ends with one of `tags` (lane B's
    live_tagged, Linux branch: a zombie leader with a live task is found by the command line of that task)."""
    out = {}
    for d in os.listdir("/proc"):
        cmd = _command(d) if d.isdigit() else None
        if cmd is not None and any(cmd.endswith(t) for t in tags):
            out[int(d)] = cmd[-60:]
    return out


def kill_tagged(tags) -> list[int]:
    """SIGKILL the harness's OWN leftover processes: only those whose command line ends with one of this attempt's
    random tags. Used after a seeded negative control that left survivors on purpose. Nothing else is ever signalled."""
    killed = []
    for pid in live_tagged(tags):
        try:
            os.kill(pid, signal.SIGKILL)
            killed.append(pid)
        except OSError:
            pass
    return killed


def watch_survivors(tags, grace: float = 1.0, every: float = 0.05) -> dict:
    """After a box's outer process returned: look for tagged processes every `every` s for the WHOLE grace of `grace` s
    (the shipped SURVIVOR_GRACE, confine.py:92), then once more. The shipped search (confine.py:433-445) returns at
    the first look that finds nothing; this one does not, because a process that has forked and not yet exec'ed its
    tagged command is not found by its command line for a few milliseconds.
    {"first_look": n alive at the first look, "last_seen_s": seconds after the return at which one was last seen alive
    (0.0 if never), "survivors": {pid: command} alive after the grace}."""
    t0 = time.monotonic()
    found = live_tagged(tags)
    first, last_seen = len(found), 0.0
    while time.monotonic() - t0 < grace:
        if found:
            last_seen = time.monotonic() - t0
        time.sleep(every)
        found = live_tagged(tags)
    for _ in range(2):      # the last look, twice more and united: a chain that forks a successor and exits every 10 ms
        found.update(live_tagged(tags))     # can have its newborn between two lines of one pass over /proc
    return {"first_look": first, "last_seen_s": round(last_seen, 3), "gone_after_s": None if found else round(last_seen, 3),
            "survivors": found}
