"""D-036 — the armed controller (aisef2/runtime/containment.py): every process the run starts stays recognisable, and
what is alive where no range is open refuses the story. Nothing is ever signalled.

* `Settle`, `Unarmed` — the grace and the fail-closed paths over synthetic readings, and an unarmed process (a test, a
  library call): every OS.
* `Ended` — when a Linux process counts as gone: every task reads Z or X; a zombie LEADER whose other thread lives (its
  main thread ended by the raw exit syscall, lane B review 2026-12-04) is not gone, and what cannot be read is not gone.
  Synthetic readings on every OS; `ZombieLeaderLinux`, the same with a REAL process.
* `Armed` — REAL processes read by a REAL armed controller: a child process of this test that arms itself (so this
  test process is never sandboxed or re-parented) and reports what it reads. macOS: the Seatbelt mark; Linux: the
  child subreaper. In it, `os.kill` with any signal but 0 (the existing read-only liveness probe), `os.killpg` and
  `signal.pthread_kill` raise: nothing is signalled.
* `SessionTeardownArmed` — the armed twins of tests/v2/p4/test_orphan_scan.py's DECLARED LIMITS: `client._release_session`
  in an armed controller refuses (S1) what the session's own teardown leaves clean.

Every process a test starts ends by itself (a stop file, or its life). It is found by a random tag at the end of its
command line, never by a pid read from a file, and signalled by nobody.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import client  # noqa: E402
from aisef2.runtime import containment  # noqa: E402
from aisef2.runtime.process_range import Proc, RangeEscaped, process_table  # noqa: E402
from tests.v2.test_v22_orphan_escape_entrypoint import ATTACK, live_tagged  # noqa: E402

PY = sys.executable
POSIX = os.name == "posix"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
OWN_ENV = {"PATH": os.environ.get("PATH", "")}

#: the armed controller: arms, starts `start` (each argv, from this process), waits `wait_s`, then reads (`strays`), and
#: settles (`grace_s`, `poll_s`) or tears a session down (`session`: a range as client.session starts one, then
#: `client._release_session`, the grace shortened). It prints one JSON line and exits once `hold` (a file) exists.
CONTROLLER = r'''
import json, os, signal, sys, time
spec = json.loads(sys.argv[1])
_kill = os.kill
def kill(pid, sig):
    if sig != 0:
        raise AssertionError(f"os.kill({pid}, {sig})")
    return _kill(pid, sig)
def never(*a):
    raise AssertionError(f"signalled: {a}")
if not spec.get("session"):          # a range's own release ladder is the range's authority, not this module's
    os.kill, os.killpg, signal.pthread_kill = kill, never, never
import subprocess
from aisef2.runtime import containment as c
from aisef2.runtime.process_range import RangeEscaped
out = {"pid": os.getpid()}
try:
    c.arm()
    c.arm()                          # idempotent
except c.ArmFailed as e:
    print(json.dumps({**out, "arm_failed": str(e)}), flush=True)
    raise SystemExit(0)
if spec.get("break_mark"):           # a mark that no longer reads as armed (a changed SPI)
    c._denies = lambda sb, pid, name: 0
for argv in spec.get("start", ()):
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(spec.get("wait_s", 0))
if spec.get("session"):
    from aisef2.app import client
    from aisef2.runtime import orphan_scan
    from aisef2.runtime.process_range import ProcessRange
    client.ESCAPEE_GRACE_S, client.POLL_S = spec["grace_s"], spec["poll_s"]
    w = orphan_scan.watch(spec["cwd"])
    r = ProcessRange("r", spec["session"], cwd=spec["cwd"], env=None if w is None else w.env(None),
                     grace_s=(1.0, 1.0), wait_s=10.0).start()
    out["target_exit"] = r.wait(20)
    time.sleep(spec.get("settle_s", 0))
    try:
        out["gone"] = client._release_session(r, w)
    except RangeEscaped as e:
        out["refused"] = str(e)
    out["ledger"] = [s["stage"] for s in r.ledger]
else:
    try:
        out["strays"] = {str(k): v for k, v in c.strays().items()}
    except c.Unreadable as e:
        out["unreadable"] = str(e)
    try:
        out["gone"] = c.settle("t", grace_s=spec.get("grace_s", 0.5), poll_s=spec.get("poll_s", 0.1))
    except RangeEscaped as e:
        out["refused"] = str(e)
    if spec.get("zombie_pid_tag"):   # Linux: an adopted escapee that ended is this controller's zombie
        from aisef2.app import client
        from aisef2.runtime.process_range import Proc
        tag = spec["zombie_pid_tag"]
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    cmd = open(f"/proc/{d}/cmdline", "rb").read()
                    stat = open(f"/proc/{d}/stat").read()
                except OSError:
                    continue
                if stat.rsplit(")", 1)[1].split()[1] == str(os.getpid()) and stat.rsplit(")", 1)[1].split()[0] == "Z":
                    out.setdefault("zombies", []).append(int(d))
        out["zombies_gone"] = [client._is_gone(z, Proc(z, os.getpid(), 0, None, "")) for z in out.get("zombies", [])]
print(json.dumps(out), flush=True)
while spec.get("hold") and not os.path.exists(spec["hold"]):
    time.sleep(0.1)
'''


class Settle(unittest.TestCase):
    """The grace over synthetic readings: every OS."""

    def setUp(self):
        sleep = mock.patch.object(containment.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def readings(self, *seq):
        it = iter(seq)

        def find():
            r = next(it)
            if isinstance(r, Exception):
                raise r
            return r
        return find

    def test_nothing_found_returns_at_once_and_never_sleeps(self):
        self.assertEqual(containment.settle("s", find=self.readings({})), [])
        self.sleep.assert_not_called()

    def test_what_goes_within_the_grace_is_named_and_the_outcome_kept(self):
        self.assertEqual(containment.settle("s", grace_s=60, find=self.readings({7: "x"}, {7: "x"}, {})), [7])

    def test_what_stays_past_the_grace_refuses_and_is_named(self):
        with self.assertRaises(RangeEscaped) as e:
            containment.settle("story S1 S3", grace_s=0, find=self.readings({7: "why"}))
        self.assertEqual(str(e.exception), "story S1 S3: processes the run started are alive 0s after its ranges were "
                                           "released, not signalled, identified by: {7: 'why'}")

    def test_each_reading_follows_what_a_process_seen_before_started(self):
        self.assertEqual(containment.settle("s", grace_s=60, find=self.readings({7: "x"}, {8: "x"}, {})), [7, 8])

    def test_a_host_that_cannot_be_read_refuses_at_once(self):
        with self.assertRaises(RangeEscaped) as e:
            containment.settle("s", grace_s=60, find=self.readings({7: "x"}, containment.Unreadable("no ps")))
        self.assertIn("the host could not be read (no ps)", str(e.exception))


class Unarmed(unittest.TestCase):
    """An unarmed process — this test process, a library call of `execute()` — finds nothing: exactly as before."""

    def test_unarmed_finds_nothing_and_settles_at_once(self):
        self.assertIsNone(containment.ARMED)
        self.assertEqual(containment.strays(), {})
        with mock.patch.object(containment.time, "sleep", side_effect=AssertionError("slept")):
            self.assertEqual(containment.settle("s"), [])

    def test_arming_is_once_and_a_host_with_no_mechanism_refuses(self):
        with mock.patch.object(containment, "ARMED", "subreaper"), \
                mock.patch.object(containment.ctypes, "CDLL", side_effect=AssertionError("armed twice")):
            containment.arm()                                    # already armed: nothing is asked again
        if POSIX:
            with mock.patch.object(containment, "LINUX", False), mock.patch.object(containment, "MACOS", False):
                with self.assertRaises(containment.ArmFailed):
                    containment.arm()                            # a POSIX host with neither mechanism: the run refused
            self.assertIsNone(containment.ARMED)

    def test_only_a_process_entry_arms(self):
        self.assertFalse(containment.ENTRY)                     # importing, testing, `cli.run(argv)`: never armed


class Ended(unittest.TestCase):
    """`containment.ended` over synthetic /proc readings, and what the session teardown and the Linux reading make of it:
    every OS."""

    def ended(self, tids, *states) -> bool:
        with mock.patch.object(containment.os, "listdir", side_effect=tids if isinstance(tids, Exception) else [tids]), \
                mock.patch.object(containment, "_stat_state", side_effect=list(states)):
            return containment.ended(4242)

    def test_every_task_dead_is_ended(self):
        self.assertTrue(self.ended(["4242"], b"Z"))
        self.assertTrue(self.ended(["4242", "4243"], b"Z", b"X"))

    def test_a_zombie_leader_with_a_live_thread_is_not_ended(self):
        self.assertFalse(self.ended(["4242", "4243"], b"Z", b"S"))
        self.assertFalse(self.ended(["4242", "4243"], b"Z", b"R"))

    def test_what_cannot_be_read_is_not_ended(self):
        self.assertFalse(self.ended(PermissionError("hidepid")))                 # the task list
        self.assertFalse(self.ended(FileNotFoundError("reaped")))                # no such pid: pid_alive decides
        self.assertFalse(self.ended(["4242", "4243"], b"Z", OSError("torn")))   # one task's state
        self.assertFalse(self.ended(["4242"], ValueError("no ')'")))
        self.assertFalse(self.ended([]))                                         # no task at all

    def test_the_session_teardown_reads_a_zombie_leader_with_a_live_thread_as_not_gone(self):
        proc = Proc(4242, 1, 0, None, "")
        with mock.patch.object(containment, "LINUX", True), mock.patch.object(client, "process_table", return_value={}), \
                mock.patch.object(client, "pid_alive", return_value=True):   # kill(pid, 0) answers for both
            with mock.patch.object(containment, "ended", return_value=False):
                self.assertFalse(client._is_gone(4242, proc))
            with mock.patch.object(containment, "ended", return_value=True):
                self.assertTrue(client._is_gone(4242, proc))

    def test_a_linux_reading_that_does_not_list_the_controller_is_no_reading(self):
        with mock.patch.object(containment, "ARMED", "subreaper"), mock.patch.object(containment, "LINUX", True), \
                mock.patch.object(containment, "_linux_table", return_value={}):
            with self.assertRaises(containment.Unreadable):
                containment.strays()


class _Real(unittest.TestCase):
    """REAL processes and a REAL armed controller (a child of this test), found by tag, ended by their stop file."""

    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="aisef2-containment-")
        self.addCleanup(d.cleanup)
        self.tmp = pathlib.Path(d.name).resolve()
        self.stop, self.hold = self.tmp / "stop", self.tmp / "hold"
        self.mark, self.tags, self.started = "AISEF_CONTAIN_" + uuid.uuid4().hex, [], []
        self.addCleanup(self.settle)

    def a(self, role: str, life: float = 60.0, **spec) -> list[str]:
        self.tags.append(f"{self.mark}-{role}")
        return [PY, "-c", ATTACK, json.dumps({"stop": str(self.stop), "life": life, **spec}), self.tags[-1]]

    def pids(self, role: str) -> list[int]:
        return sorted(live_tagged([f"{self.mark}-{role}"]))

    def settle(self):
        self.stop.write_text("stop")
        self.hold.write_text("go")
        deadline = time.monotonic() + 30
        while live_tagged(self.tags):
            self.assertLess(time.monotonic(), deadline, "a test process outlived its test (it is never signalled)")
            time.sleep(0.1)
        for p in self.started:
            p.wait(30)

    def controller(self, *, background: bool = False, wrap=(), **spec) -> dict | subprocess.Popen:
        argv = [*wrap, PY, "-c", CONTROLLER, json.dumps(spec)]
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        if background:
            p = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, env=env, cwd=self.tmp)
            self.started.append(p)
            self.addCleanup(p.stdout.close)
            return p
        r = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=self.tmp, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout.splitlines()[-1])

    def assert_found_and_refused(self, out: dict, *roles: str) -> None:
        pids = [pid for role in roles for pid in self.pids(role)]
        self.assertEqual(len(pids), len(roles), (roles, out))
        self.assertTrue(set(map(str, pids)) <= set(out["strays"]), (pids, out))
        self.assertIn("processes the run started are alive", out["refused"])
        for pid in pids:
            self.assertIn(str(pid), out["refused"])
        self.assertEqual(pids, [pid for role in roles for pid in self.pids(role)])   # alive after: never signalled


class StoryPoint(unittest.TestCase):
    """story_runner._contained, the one helper of S2a-S2d and S3: every OS, the reading stood in for."""

    def setUp(self):
        from aisef2.orchestrate import story_runner
        self.calls, self.contained = [], story_runner._contained
        calls = self.calls

        class Scope:
            def acquire(self, r):
                calls.append(("acquire", r.name))
                return r
        self.scope = Scope()

    def test_nothing_alive_or_gone_within_the_grace_changes_nothing(self):
        for found in ([], [7]):
            with mock.patch.object(containment, "settle", return_value=found):
                self.contained(self.scope, "S1", "S3", undo=lambda: self.calls.append("undo"))
        self.assertEqual(self.calls, [])

    def test_a_refusal_undoes_this_attempt_s_merge_then_holds_the_scope_and_propagates(self):
        with mock.patch.object(containment, "settle", side_effect=RangeEscaped("story S1 S3: alive")):
            with self.assertRaises(RangeEscaped):
                self.contained(self.scope, "S1", "S3", undo=lambda: self.calls.append("undo"))
        self.assertEqual(self.calls, ["undo", ("acquire", "story S1 S3 containment")])


@unittest.skipUnless(MACOS or LINUX, "the armed controller runs on macOS (Seatbelt mark) and Linux (subreaper)")
class Armed(_Real):
    """What the armed controller reads of the host."""

    def test_an_orphan_is_found_through_setsid_a_double_fork_its_own_environment_and_a_directory_elsewhere(self):
        out = self.controller(start=[self.a("t", life=0, how="daemon",
                                            argv=self.a("stay", env=OWN_ENV, chdir="/", rename=True))], wait_s=2.0)
        self.assert_found_and_refused(out, "stay")
        if MACOS:
            self.assertIn(containment.BY_MARK, out["strays"].values())

    def test_a_successor_handed_off_to_within_the_grace_is_followed(self):
        out = self.controller(start=[self.a("t", life=0, how="session",
                                            argv=self.a("first", life=0, how="handoff", delay=1.0,
                                                        argv=self.a("second")))], wait_s=0.5, grace_s=4, poll_s=0.2)
        second = self.pids("second")
        self.assertEqual((self.pids("first"), len(second), len(out["strays"])), ([], 1, 1), out)   # read: the first
        self.assertRegex(out["refused"], rf"^t: processes the run started are alive 4s after its ranges were released, "
                                         rf"not signalled, identified by: {{{second[0]}: ")   # refused: its successor

    @unittest.skipUnless(MACOS, "the disclaimed spawn is macOS's (responsibility)")
    def test_a_disclaimed_spawn_still_carries_the_mark(self):
        out = self.controller(start=[self.a("t", life=0, how="session",
                                            argv=self.a("first", life=0, how="disclaim_handoff", delay=0.5,
                                                        argv=self.a("second", chdir="/")))], wait_s=2.0)
        self.assert_found_and_refused(out, "second")

    def test_a_zombie_is_never_counted_alive(self):
        out = self.controller(start=[self.a("brief", life=0.2)], wait_s=2.0)  # its parent (the controller) never reaps it
        self.assertEqual((out["strays"], out["gone"]), ({}, []), out)
        if LINUX:   # an adopted escapee that ended: the controller's zombie, gone for the session teardown too
            out = self.controller(start=[self.a("t", life=0, how="daemon", argv=self.a("brief2", life=0.3))],
                                  wait_s=2.0, zombie_pid_tag=self.mark)
            self.assertEqual(out["strays"], {}, out)
            self.assertTrue(out.get("zombies"), out)
            self.assertEqual(set(out["zombies_gone"]), {True}, out)

    def test_a_zombie_leader_with_a_live_thread_and_its_live_child_are_found(self):
        """P (setsid + double fork) starts an ordinary child K, then P's main thread ends by itself (Linux: the raw exit
        syscall — P's /proc stat reads Z, and process_range's table skips P and so cuts K's parent edge; macOS:
        pthread_exit) while P's second thread goes on. Both are the run's, alive: found and refused."""
        out = self.controller(start=[self.a("t", life=0, how="daemon",
                                            argv=self.a("leader", zl=0.3, how="member", argv=self.a("kid")))], wait_s=2.0)
        self.assert_found_and_refused(out, "leader", "kid")

    def test_a_process_outside_the_run_and_another_controller_s_are_never_found(self):
        outside = subprocess.Popen(self.a("outside"), stdin=subprocess.DEVNULL)
        self.started.append(outside)
        other = self.controller(background=True, start=[self.a("theirs", how="daemon", life=0,
                                                                argv=self.a("theirs_stay"))],
                                wait_s=1.5, hold=str(self.hold), grace_s=0.2)
        first = json.loads(other.stdout.readline())
        self.assertTrue(first["strays"], first)                  # the other controller sees its own ...
        out = self.controller(wait_s=0)
        self.assertEqual((out["strays"], out["gone"]), ({}, []), out)   # ... this one sees neither
        self.assertTrue(self.pids("outside") and self.pids("theirs_stay"))

    @unittest.skipUnless(MACOS, "Seatbelt")
    def test_a_controller_already_inside_a_sandbox_cannot_be_armed(self):
        out = self.controller(wrap=["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)"])
        self.assertIn("already runs inside a sandbox", out["arm_failed"])

    @unittest.skipUnless(MACOS, "Seatbelt")
    def test_a_mark_that_no_longer_reads_as_armed_refuses(self):
        out = self.controller(break_mark=True)
        self.assertIn("does not read as armed", out["unreadable"])
        self.assertIn("the host could not be read", out["refused"])


@unittest.skipUnless(LINUX, "the raw exit syscall of one thread is Linux's (a macOS pthread_exit leaves the process S)")
class ZombieLeaderLinux(_Real):
    """A REAL zombie leader, this test's own child, unarmed: its main thread ended by the raw exit syscall while a second
    thread lives. Not gone, for the session teardown (`client._is_gone`) and for the controller's reading
    (`containment._linux_table`); once its last thread has gone (waited for, not reaped: a real zombie), gone for both."""

    def test_a_zombie_leader_with_a_live_thread_is_not_gone_and_a_real_zombie_is(self):
        p = subprocess.Popen(self.a("zl", zl=0.0), stdin=subprocess.DEVNULL)
        self.started.append(p)
        deadline = time.monotonic() + 20
        while containment._stat_state(f"/proc/{p.pid}/stat") != b"Z":
            self.assertLess(time.monotonic(), deadline, "its main thread did not end")
            time.sleep(0.05)
        proc = Proc(p.pid, os.getpid(), 0, None, "")
        self.assertEqual(self.pids("zl"), [p.pid])                     # a live task runs on ...
        self.assertNotIn(p.pid, process_table())                       # ... which process_range's table skips
        self.assertFalse(containment.ended(p.pid))
        self.assertFalse(client._is_gone(p.pid, proc))
        self.assertIn(p.pid, containment._linux_table())
        self.stop.write_text("stop")
        os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)            # its last thread has gone; not reaped
        self.assertTrue(containment.ended(p.pid))
        self.assertTrue(client._is_gone(p.pid, proc))
        self.assertNotIn(p.pid, containment._linux_table())


@unittest.skipUnless(MACOS or LINUX, "the armed controller runs on macOS and Linux")
class SessionTeardownArmed(_Real):
    """The armed twins of the session teardown's DECLARED LIMITS (tests/v2/p4/test_orphan_scan.py): run unarmed, in the
    test process, `_release_session` keeps them clean; in an armed controller S1 refuses them. The PL-7 control stays."""

    def session(self, target: list[str], **spec) -> dict:
        d = self.tmp / "range"
        d.mkdir(exist_ok=True)
        return self.controller(session=target, cwd=str(d), grace_s=spec.pop("grace_s", 1.0), poll_s=0.1, **spec)

    def assert_refused_at_s1(self, out: dict, role: str) -> None:
        pid = self.one(role)
        self.assertEqual((out["target_exit"], out["ledger"]), (0, []), out)   # the range sent nothing
        self.assertRegex(out["refused"], rf"^r: processes the run started are alive 1s after its ranges were released, "
                                         rf"not signalled, identified by: {{.*{pid}: ")
        self.assertEqual(self.pids(role), [pid])                               # alive after: never signalled

    def one(self, role: str) -> int:
        found = self.pids(role)
        self.assertEqual(len(found), 1, found)
        return found[0]

    @unittest.skipUnless(MACOS, "Linux: the anchor (a subreaper) already sees this orphan at release()")
    def test_S1_a_child_with_its_own_environment_that_changed_directory(self):
        out = self.session(self.a("t", life=0, how="session", argv=self.a("stay"), env=OWN_ENV, cwd="/"))
        self.assert_refused_at_s1(out, "stay")

    @unittest.skipUnless(MACOS, "Linux: the anchor already sees this orphan at release()")
    def test_S1_a_child_that_rewrites_its_command_line_and_changed_directory(self):
        out = self.session(self.a("t", life=0, how="session", argv=self.a("stay", chdir="/", rename=True)),
                           settle_s=1.0)
        self.assert_refused_at_s1(out, "stay")

    @unittest.skipUnless(LINUX, "macOS: the session's own scan follows a hand-off (test_orphan_scan Identification)")
    def test_S1_an_escapee_that_hands_off_after_release_named_it(self):
        out = self.session(self.a("t", life=0, how="session",
                                  argv=self.a("first", life=0, how="handoff", delay=1.5, argv=self.a("second"))),
                           grace_s=6.0)
        pid = self.one("second")
        self.assertRegex(out["refused"], rf"^r: processes the run started are alive 6s after its ranges were released, "
                                         rf"not signalled, identified by: {{.*{pid}: ")

    def test_S1_CONTROL_a_detached_child_that_ends_within_the_grace_is_named_and_kept(self):
        out = self.session(self.a("t", life=0, how="session", argv=self.a("brief", life=1.0)), grace_s=10.0)
        self.assertNotIn("refused", out)
        self.assertEqual(len(out["gone"]), 1, out)


if __name__ == "__main__":
    unittest.main()
