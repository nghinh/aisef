"""FINDING-D2-MACOS-ORPHAN-ESCAPE-001 — a session's escapee that was ORPHANED is found on a host with no child subreaper.

A descendant that leaves a range's process group and then loses its parent re-parents to launchd on macOS, where
`ProcessRange.release()` cannot see it (Linux: the anchor is a subreaper and always saw it). The session teardown
(`client._release_session`) now asks `aisef2/runtime/orphan_scan.py` on macOS once the range is disposed. Here, next to
tests/v2/p4/test_process_range.py and tests/v2/test_v21_pl7_session_teardown.py:

* `Rule`, `Readings`, `Wiring` — the rule over synthetic readings, the parsers, the fail-closed paths and how the
  session uses them: every OS.
* `Escapes` — the escape scenarios and the two controls with REAL processes through the session teardown: every POSIX
  host, one required outcome (Linux by its subreaper, macOS by the scan), nothing signalled.
* `FalsePositives` — processes that merely sit in the session's directory are not reported: every POSIX host.
* `Identification`, `DeclaredLimits` — macOS only: which rule finds what, and what stays invisible.
* `DeclaredLimitsEveryPosixHost` — what neither Linux's subreaper nor the macOS scan sees; `DeclaredLimitsLinux` —
  what Linux's teardown, which reads nothing after release(), does not follow. A DECLARED LIMIT test documents a limit
  of the mechanism; it passing is not a claim of closure.

D-036: every test here tears the session down UNARMED, in this test process, so each limit stays true of the session's
own teardown (`orphan_scan` and release()) and does not flip. At `aisef run` the controller is armed and the session
teardown's last step (S1, aisef2/runtime/containment.py) refuses the shapes of `DeclaredLimits` (but the two on the
refusing side) and of `DeclaredLimitsLinux`: tests/v2/p4/test_containment.py (`SessionTeardownArmed`, the armed twins)
and tests/v2/test_v22_orphan_escape_entrypoint.py (`EscapeShapesAtTheEntryPoint`). `DeclaredLimitsEveryPosixHost`
(class 4) is not closed by the armed controller either. It is NOT an accepted limit: it is an open P1 release blocker
(Owner ruling 2026-12-04 B-2). The entry shapes C4a-C4c require REFUSED and are expected failures.

The teardown's grace (client.ESCAPEE_GRACE_S, 60 s) is shortened here as tests/v2/test_v21_pl7_session_teardown.py
shortens it; tests/v2/test_v22_orphan_escape_entrypoint.py runs `aisef run` and waits the real 60 s.

Every process a test starts ends by itself: on a stop file the test writes, or after its lifetime. A test finds its
processes by a random tag at the end of their command line, never by a pid read from a file, and signals none of them.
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
from aisef2.runtime import orphan_scan as scan  # noqa: E402
from aisef2.runtime import process_range as pr  # noqa: E402
from aisef2.runtime.orphan_scan import BY_CWD, BY_TOKEN, ENV, Row, Unreadable, Watch  # noqa: E402
from aisef2.runtime.process_range import Proc, ProcessRange, RangeEscaped  # noqa: E402

PY = sys.executable
POSIX = os.name == "posix"
MACOS = sys.platform == "darwin"
FAST = {"grace_s": (1.0, 1.0), "wait_s": 10.0}
ME = os.getpid()
TOKEN, WINDOW = "0123456789abcdef0123456789abcdef", 10
HERE = os.path.realpath(tempfile.gettempdir())
RANGE_DIR = os.path.join(HERE, "range-dir")

#: one test process, told what to do by a JSON spec (argv[1]); its tag is its last argument. It starts `argv` (if any)
#: the way `how` says, then stays until the stop file exists or its lifetime is over (`life` 0: it exits at once).
SUBJECT = r'''
import json, os, subprocess, sys, time
s = json.loads(sys.argv[1])
if s.get("rewrite"):           # macOS, what setproctitle does: its exec-time argv (but the tag) and environment strings,
    import ctypes              # which `ps -E` reads from this process's memory, overwritten in place
    libc = ctypes.CDLL(None)
    for f in ("_NSGetArgv", "_NSGetEnviron"):
        getattr(libc, f).restype = ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(ctypes.c_char)))
    libc._NSGetArgc.restype = ctypes.POINTER(ctypes.c_int)
    libc.strlen.restype, libc.strlen.argtypes = ctypes.c_size_t, [ctypes.c_void_p]
    argc, argv, envp = libc._NSGetArgc().contents.value, libc._NSGetArgv().contents, libc._NSGetEnviron().contents
    strings, i = [argv[k] for k in range(argc - 1)], 0
    while envp[i]:
        strings.append(envp[i])
        i += 1
    for p in strings:
        a = ctypes.cast(p, ctypes.c_void_p).value
        ctypes.memset(a, ord("x"), libc.strlen(a))
def spawn(**kw):
    subprocess.Popen(s["argv"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=s.get("env"), cwd=s.get("cwd"), **kw)
how = s.get("how")
if how == "member":            # an ordinary child: it stays in the group
    spawn()
elif how == "session":         # one detached child: what `start_new_session` and Node's `detached: true` do
    spawn(start_new_session=True)
elif how == "group":           # a new process group in the same session
    spawn(preexec_fn=os.setpgrp)
elif how == "daemon":          # setsid, then a second fork: the classic daemon
    if os.fork() == 0:
        os.setsid()
        spawn()
        os._exit(0)
elif how == "on_request":      # a server that was already running: it starts `argv` when asked (a request file)
    while not os.path.exists(s["request"]) and not os.path.exists(s["stop"]):
        time.sleep(0.05)
    if os.path.exists(s["request"]):
        spawn()
end = time.monotonic() + s.get("life", 0)
while time.monotonic() < end and not os.path.exists(s["stop"]):
    time.sleep(0.05)
'''


def table(*extra: tuple[int, Row]) -> dict[int, Row]:
    """A reading with this process and `extra`."""
    return {ME: Row(1, ME, "S", 900, "python"), **dict(extra)}


def nowhere(pids):
    raise AssertionError(f"lsof was asked about {list(pids)}: nothing here needs a working directory")


class _Range:
    """A disposed range as the teardown sees it: release() is clean or raises; left_the_range() is what it named."""

    def __init__(self, left=(), escaped: bool = False, name: str = "developer S1"):
        self.name, self._left, self._escaped = name, list(left), escaped

    def release(self):
        if self._escaped:
            raise RangeEscaped(f"{self.name}: processes left the range and are alive: "
                               f"{[(p.pid, p.command) for p in self._left]}")

    def left_the_range(self):
        return list(self._left)


class Rule(unittest.TestCase):
    """`orphan_scan.decide` over synthetic readings: the exact identification rule."""

    def test_T_a_process_that_carries_the_session_s_token_is_an_escapee_whatever_else_it_is(self):
        rows = table((600, Row(1, 600, "S", 3, f"python daemon.py PATH=/bin {ENV}={TOKEN}")),
                     (601, Row(77, 77, "S", 9999, f"old and with a live parent {ENV}={TOKEN} HOME=/h")))
        self.assertEqual(scan.decide(rows, TOKEN, WINDOW, None, nowhere), {600: BY_TOKEN, 601: BY_TOKEN})

    def test_T_another_session_s_token_or_a_part_of_this_one_is_not_this_session_s(self):
        rows = table((600, Row(1, 600, "S", 3, f"python x {ENV}={'f' * 32}")),
                     (601, Row(1, 601, "S", 3, f"python x {ENV}={TOKEN[:-1]}")))
        self.assertEqual(scan.decide(rows, TOKEN, WINDOW, None, nowhere), {})

    def test_C_needs_all_four_no_token_orphaned_born_during_the_session_and_in_its_directory(self):
        inside = os.path.join(RANGE_DIR, "sub")
        asked = []

        def cwd_of(pids):
            asked.append(list(pids))
            return {ME: HERE, 600: inside, 601: RANGE_DIR, 604: inside, 605: os.path.dirname(RANGE_DIR),
                    606: RANGE_DIR + "-other", 608: RANGE_DIR, 609: RANGE_DIR}
        rows = table((600, Row(1, 600, "S", 10, "/bin/sleep 60")),            # all four: born as the session started
                     (601, Row(1, 601, "S", 0, "python own-env.py")),          # all four: the directory itself
                     (602, Row(1, 602, "S", 11, "editor")),                    # older than the session
                     (603, Row(77, 603, "S", 3, "shell")),                     # a live parent of its own
                     (604, Row(1, 604, "S", 3, f"other session {ENV}={'e' * 32}")),  # another session's token: no pass
                     (605, Row(1, 605, "S", 3, "above the directory")),
                     (606, Row(1, 606, "S", 3, "a sibling directory with the same prefix")),
                     (607, Row(1, 607, "S", 3, "its directory cannot be read")),
                     (608, Row(1, 608, "S", 3, f"/bin/sh -c sleep 60 {ENV}=")),     # the bare name as an argument
                     (609, Row(1, 609, "S", 3, f"python x OLD_{ENV}=1")))           # a name that merely contains it
        self.assertEqual(scan.decide(rows, TOKEN, WINDOW, RANGE_DIR, cwd_of),
                         {600: BY_CWD, 601: BY_CWD, 604: BY_CWD, 608: BY_CWD, 609: BY_CWD})
        self.assertEqual(asked, [[600, 601, 604, 605, 606, 607, 608, 609]])   # only what rule C still has to place

    def test_C_is_not_asked_without_a_directory_of_the_session_s_own(self):
        rows = table((600, Row(1, 600, "S", 3, "/bin/sleep 60")))
        for cwd in (None, os.sep):
            with self.subTest(cwd=cwd):
                self.assertEqual(scan.decide(rows, TOKEN, WINDOW, cwd, nowhere), {})

    def test_a_child_of_an_escapee_is_an_escapee_through_any_depth(self):
        rows = table((600, Row(1, 600, "S", 3, f"python daemon {ENV}={TOKEN}")),
                     (700, Row(600, 700, "S", 2, "env -i helper")), (701, Row(700, 701, "S", 1, "its child")),
                     (800, Row(77, 800, "S", 1, "someone else's child")))
        self.assertEqual(scan.decide(rows, TOKEN, WINDOW, None, nowhere),
                         {600: BY_TOKEN, 700: "child of escapee 600", 701: "child of escapee 700"})

    def test_the_controller_and_a_zombie_are_never_reported(self):
        mine = f"x {ENV}={TOKEN}"
        rows = {ME: Row(1, ME, "S", 5, mine), 600: Row(1, 600, "Z", 3, mine), 601: Row(1, 601, "Zs", 3, "<defunct>")}
        self.assertEqual(scan.decide(rows, TOKEN, WINDOW, RANGE_DIR, lambda pids: {ME: HERE}), {})

    def test_a_reading_without_this_process_is_refused(self):
        with self.assertRaisesRegex(Unreadable, "did not list this process"):
            scan.decide({600: Row(1, 600, "S", 3, f"x {ENV}={TOKEN}")}, TOKEN, WINDOW, None, nowhere)


class Readings(unittest.TestCase):
    """The parsers and `find`: whole or refused, never partial."""

    def test_ps_rows_are_read_with_every_shape_of_elapsed_time(self):
        raw = (b"    1     0     1 Ss   74-00:34:10 /sbin/launchd\n"
               b"  600     1   600 S       01:02:03 /bin/sleep 60\n"
               b"  601   600   600 R+         00:07 python -c a\\012b A=1 B=two words\n"
               b"  602     1   602 Z          00:00 <defunct>\n"
               b"  603     1   603 S          10:00\n\n")
        self.assertEqual(scan.rows(raw), {
            1: Row(0, 1, "Ss", 74 * 86400 + 34 * 60 + 10, "/sbin/launchd"), 600: Row(1, 600, "S", 3723, "/bin/sleep 60"),
            601: Row(600, 600, "R+", 7, "python -c a\\012b A=1 B=two words"), 602: Row(1, 602, "Z", 0, "<defunct>"),
            603: Row(1, 603, "S", 600, "")})

    def test_a_row_is_cut_at_a_line_feed_only(self):
        raw = "  600     1   600 S  00:07 python -c x   601 1 601 S 00:01 not-a-row \r A=1\n".encode()
        self.assertEqual(list(scan.rows(raw)), [600])

    def test_a_line_that_is_no_row_or_a_pid_listed_twice_refuses_the_reading(self):
        for raw in (b"  600 1 600 S 00:07 x\nps: something went wrong\n", b"600 1 600 S -1:07 x\n",
                    b"600 1 600 S 00:07\n600 1 600 S 00:08\n", b"600 1 S 00:07 x\n"):
            with self.subTest(raw=raw), self.assertRaisesRegex(Unreadable, "not a process row, or a process twice"):
                scan.rows(raw)

    def test_lsof_fields_are_read_and_anything_else_refuses_the_reading(self):
        self.assertEqual(scan.cwds(b"p12\0\nfcwd\0n/a/b c\0\np13\0\nfcwd\0n/\xe2\x80\xa8d\0\n"), {12: "/a/b c", 13: "/ d"})
        self.assertEqual(scan.cwds(b""), {})
        for raw, why in ((b"p12\0\nfcwd\0n/a", "ends inside a field"), (b"x12\0\n", "not p, f or n"),
                         (b"n/a\0\n", "not p, f or n"), (b"pabc\0\n", "not p, f or n")):
            with self.subTest(raw=raw), self.assertRaisesRegex(Unreadable, why):
                scan.cwds(raw)

    def test_a_tool_that_cannot_run_or_fails_or_leaves_this_process_out_refuses_the_reading(self):
        done, w = subprocess.CompletedProcess, Watch(TOKEN, time.time() - WINDOW, None)
        with mock.patch.object(scan.subprocess, "run", side_effect=FileNotFoundError(2, "No such file", "ps")), \
                self.assertRaisesRegex(Unreadable, "^ps could not be run: FileNotFoundError"):
            scan.find(w)
        with mock.patch.object(scan.subprocess, "run", return_value=done([], 1, b"", b"")), \
                self.assertRaisesRegex(Unreadable, r"^ps -E exited 1$"):
            scan.find(w)
        with mock.patch.object(scan.subprocess, "run", return_value=done([], 0, b"", b"")), \
                self.assertRaisesRegex(Unreadable, "did not list this process"):
            scan.find(w)   # an empty reading is not "nothing escaped"
        with mock.patch.object(scan.subprocess, "run", return_value=done([], 1, b"p1\0\nfcwd\0n/\0\n", b"")), \
                self.assertRaisesRegex(Unreadable, "lsof did not list this process's working directory"):
            scan._cwd_of([1])

    def test_a_tool_that_does_not_answer_in_time_refuses_the_reading(self):
        """A hung `ps` or `lsof` (a dead network mount) is no reading: the teardown is refused, not held forever. The
        stand-in is the scan's own child; subprocess.run stops it at the timeout, as for the product's other tools."""
        started = time.monotonic()
        with mock.patch.object(scan, "PS", (PY, "-c", "import time; time.sleep(30)")), \
                mock.patch.object(scan, "READ_TIMEOUT_S", 0.5), \
                self.assertRaisesRegex(Unreadable, "did not answer within 0.5s$"):
            scan.find(Watch(TOKEN, time.time() - WINDOW, None))
        self.assertLess(time.monotonic() - started, 15)   # bounded by the timeout, not by the tool

    def test_find_reads_ps_once_and_asks_lsof_only_about_what_rule_C_has_to_place(self):
        ps = (f"{ME} 1 {ME} S 15:00 python\n600 1 600 S 00:03 daemon {ENV}={TOKEN}\n"
              f"601 1 77 S 00:02 /bin/sleep 60\n602 1 78 S 00:20 older\n").encode()
        lsof = f"p{ME}\0\nfcwd\0n{HERE}\0\np601\0\nfcwd\0n{RANGE_DIR}\0\n".encode()
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0 if argv[0] == "ps" else 1, ps if argv[0] == "ps" else lsof, b"")
        with mock.patch.object(scan.subprocess, "run", run):
            self.assertEqual(scan.find(Watch(TOKEN, time.time() - WINDOW, None)), {600: (1, 600, BY_TOKEN)})
            self.assertEqual(calls, [list(scan.PS)])
            self.assertEqual(scan.find(Watch(TOKEN, time.time() - WINDOW, RANGE_DIR)),
                             {600: (1, 600, BY_TOKEN), 601: (1, 77, BY_CWD)})
        self.assertEqual(calls[1:], [list(scan.PS), [*scan.LSOF, f"{ME},601"]])   # 602: older than the session


class Wiring(unittest.TestCase):
    """How the session uses the scan (the scan itself replaced where it would read the host)."""

    def setUp(self):
        grace, poll = client.ESCAPEE_GRACE_S, client.POLL_S
        client.ESCAPEE_GRACE_S, client.POLL_S = 0.3, 0.05   # a unit test of the teardown; the entry-point test waits 60 s
        self.addCleanup(lambda: setattr(client, "ESCAPEE_GRACE_S", grace))
        self.addCleanup(lambda: setattr(client, "POLL_S", poll))

    def test_a_session_is_watched_on_macos_only_and_its_target_is_given_the_token_on_top_of_its_environment(self):
        self.assertIs(scan.NEEDED, MACOS)   # Linux: the subreaper; Windows: a job has no way out — both unchanged
        self.assertEqual(scan.watch(RANGE_DIR) is not None, MACOS)
        with mock.patch.object(scan, "NEEDED", True):
            before = time.time()
            w, other = scan.watch(pathlib.Path(RANGE_DIR)), scan.watch(None)
        self.assertRegex(w.token, r"^[0-9a-f]{32}$")
        self.assertNotEqual(w.token, other.token)
        self.assertEqual((w.cwd, other.cwd), (RANGE_DIR, None))
        self.assertLessEqual(before, w.since)
        self.assertLessEqual(w.since, time.time())
        self.assertEqual(w.env({"PATH": "/p", ENV: "an outer one"}), {"PATH": "/p", ENV: w.token})
        self.assertEqual(w.env(None), {**os.environ, ENV: w.token})

    def test_the_session_runs_its_target_with_the_token_and_hands_its_teardown_the_watch(self):
        seen = {}

        class Range:        # the stand-in process range of tests/v2/test_v22_client_pin_fence.py
            def __init__(self, name, argv, cwd, env, output):
                seen["env"] = env

            def start(self):
                pass

            def wait(self, timeout):
                return 0

        def teardown(r, w=None):
            seen["watch"] = w
            return []
        with tempfile.TemporaryDirectory() as d:
            tmp = pathlib.Path(d)
            exe = tmp / "opencode"
            exe.write_bytes(b"#!/bin/sh\nexit 0\n")
            for needed in (True, False):
                logs = tmp / f"logs-{needed}"   # a budget of its own: the other session's stream is no spend of this one
                budget = client.Budget({k: 9 for k in client.Budget.KEYS}, {k: 0 for k in client.Budget.KEYS}, logs)
                seen.clear()
                with self.subTest(needed=needed), mock.patch.object(scan, "NEEDED", needed), \
                        mock.patch.object(client, "ProcessRange", Range), \
                        mock.patch.object(client, "_release_session", teardown):
                    s = client.session("developer S1", "p", str(tmp / "wt"), logs / "s.jsonl", 5.0, model="prov/m",
                                       env={"PATH": "/nowhere"}, budget=budget, turn_cap=3, exe=str(exe))
                    self.assertTrue(s["started"], s)
                    if needed:
                        self.assertEqual((seen["watch"].cwd, seen["env"]), (str(tmp / "wt"),
                                                                            {"PATH": "/nowhere", ENV: seen["watch"].token}))
                    else:
                        self.assertEqual((seen["watch"], seen["env"]), (None, {"PATH": "/nowhere"}))   # as before

    def test_without_a_watch_the_teardown_is_what_it_was(self):
        with mock.patch.object(scan, "find", side_effect=AssertionError("no scan without a watch")):
            self.assertEqual(client._release_session(_Range()), [])
            bare = _Range(escaped=True)
            with self.assertRaises(RangeEscaped) as e:
                client._release_session(bare)
            self.assertEqual(str(e.exception), "developer S1: processes left the range and are alive: []")

    def test_an_unreadable_host_refuses_the_session_beside_a_clean_release_and_beside_an_escapee_that_is_gone(self):
        w = Watch(TOKEN, time.time(), RANGE_DIR)
        gone = Proc(4242, 1, 4242, 100.0, "gone")
        blind = "developer S1: the host could not be read (ps -E exited 1): a process that left the range and was " \
                "orphaned cannot be ruled out"
        for r, message in ((_Range(), blind),
                           (_Range([gone], escaped=True),
                            blind + "; developer S1: processes left the range and are alive: [(4242, 'gone')]")):
            with self.subTest(escaped=r._escaped), mock.patch.object(scan, "find", side_effect=Unreadable("ps -E exited 1")), \
                    mock.patch.object(client, "process_table", return_value={}), \
                    mock.patch.object(client, "pid_alive", return_value=False), self.assertRaises(RangeEscaped) as e:
                client._release_session(r, w)   # without the scan's answer, the gone escapee would keep the outcome
            self.assertEqual(str(e.exception), message)

    def test_an_orphan_the_scan_finds_and_that_ends_within_the_grace_is_named_on_the_result(self):
        with mock.patch.object(scan, "find", return_value={4243: (1, 4243, BY_TOKEN)}), \
                mock.patch.object(client, "process_table", return_value={}), \
                mock.patch.object(client, "pid_alive", return_value=False):
            self.assertEqual(client._release_session(_Range(), Watch(TOKEN, time.time(), RANGE_DIR)), [4243])

    def test_the_refusal_says_how_an_orphan_was_identified_and_is_unchanged_without_one(self):
        seen = Proc(4242, 1, 4242, 100.0, "seen by escaped()")
        alive = {4242: seen, 4243: Proc(4243, 1, 4243, None, "found by the scan")}
        said = "developer S1: processes left the range and were not proved gone 0.3s after release: "
        for found, message in (({}, said + "[4242]"),
                               ({4243: (1, 4243, BY_TOKEN), 4242: (1, 4242, BY_CWD)},   # 4242: release() named it first
                                said + f"[4242, 4243]; orphaned, not signalled, identified by: {{4243: {BY_TOKEN!r}}}")):
            with self.subTest(found=found), mock.patch.object(scan, "find", return_value=found), \
                    mock.patch.object(client, "process_table", return_value=alive), self.assertRaises(RangeEscaped) as e:
                client._release_session(_Range([seen], escaped=True), Watch(TOKEN, time.time(), RANGE_DIR))
            self.assertEqual(str(e.exception), message)

    @unittest.skipUnless(POSIX, "reads the live POSIX process table")
    def test_what_the_scan_finds_alive_refuses_the_session_and_is_never_signalled(self):
        bystander = subprocess.Popen([PY, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.stdin.close)   # it ends at end of file: nothing is signalled
        found = {bystander.pid: (1, bystander.pid, BY_CWD), 2_000_000_000: (1, 7, BY_TOKEN)}   # the second: gone
        with mock.patch.object(scan, "find", return_value=found), self.assertRaises(RangeEscaped) as e:
            client._release_session(_Range(), Watch(TOKEN, time.time(), RANGE_DIR))
        self.assertEqual(str(e.exception), f"developer S1: processes left the range and were not proved gone 0.3s after "
                                           f"release: [{bystander.pid}]; orphaned, not signalled, identified by: "
                                           f"{ {bystander.pid: BY_CWD} }")
        self.assertIsNone(bystander.poll())       # the process it named is alive: nothing signalled it


class Real(unittest.TestCase):
    """Real processes: a session-like range with a directory of its own, torn down as `client.session` tears it down
    (`_release_session` with the session's watch), test processes that end by themselves, found by tag."""

    def setUp(self):
        self._d = tempfile.TemporaryDirectory(prefix="aisef2-orphan-")
        self.addCleanup(self._d.cleanup)
        self.dir = pathlib.Path(self._d.name).resolve() / "range"
        self.dir.mkdir()
        self.stop = self.dir.parent / "stop"
        self.mark, self.tags, self.started = "AISEF_ORPHAN_TEST_" + uuid.uuid4().hex, [], []
        self.addCleanup(self.settle)   # before the directory goes: every test process has ended, by itself
        grace, poll = client.ESCAPEE_GRACE_S, client.POLL_S
        client.ESCAPEE_GRACE_S, client.POLL_S = 1.0, 0.1
        self.addCleanup(lambda: setattr(client, "ESCAPEE_GRACE_S", grace))
        self.addCleanup(lambda: setattr(client, "POLL_S", poll))

    def tag(self, role: str) -> str:
        self.tags.append(f"{self.mark}-{role}")
        return self.tags[-1]

    def subject(self, role: str, life: float = 30.0, **spec) -> list[str]:
        """The argv of a test process: `spec` says what it starts and how; it stays `life` seconds or until the stop."""
        return [PY, "-c", SUBJECT, json.dumps({"stop": str(self.stop), "life": life, **spec}), self.tag(role)]

    def sleeper(self) -> list[str]:
        """An Apple platform binary (its environment is hidden from `ps -E`) that ends by itself; its tag is its own
        random duration, the last thing on its command line."""
        self.tags.append(f"5.{uuid.uuid4().int % 10 ** 9:09d}")
        return ["/bin/sleep", self.tags[-1]]

    def pids(self, tag: str) -> list[int]:
        return sorted(p.pid for p in pr.process_table().values() if p.command.endswith(tag))

    def one(self, tag: str, within: float = 15.0) -> int:
        """The pid of the one live process carrying `tag`, once it is there (after its exec) — found by its tag."""
        deadline = time.monotonic() + within
        while True:
            found = self.pids(tag)
            if len(found) == 1:
                return found[0]
            self.assertLess(time.monotonic(), deadline, f"{len(found)} processes carry {tag}, not one")
            time.sleep(0.05)

    def settle(self):
        self.stop.write_text("stop")
        deadline = time.monotonic() + 30
        while any(self.pids(tag) for tag in self.tags):
            self.assertLess(time.monotonic(), deadline, "a test process outlived its test (it is never signalled)")
            time.sleep(0.1)
        for p in self.started:   # what this test started itself: ended on the stop file, reaped here
            p.wait(30)

    def session(self, argv, cwd="the range's"):
        """A range started as `client.session` starts one (its watch taken just before, the token in its target's
        environment); torn down by `teardown`."""
        cwd = str(self.dir) if cwd == "the range's" else cwd
        w = scan.watch(cwd)
        r = ProcessRange("r", argv, cwd=cwd, env=None if w is None else w.env(None), **FAST).start()
        r.watch = w
        self.addCleanup(lambda: r.release() if not r._reaped else None)
        return r

    def teardown(self, r) -> list[int]:
        return client._release_session(r, r.watch)

    def orphaned(self, tag: str) -> int:
        """The pid of the process carrying `tag`, once the test process that started it is gone and something else
        has adopted it: init (macOS: launchd) or, on Linux inside a range, the range's anchor (its subreaper)."""
        pid, deadline = self.one(tag), time.monotonic() + 15
        while True:
            now = pr.process_table()
            parent = now.get(now[pid].ppid)
            if parent is None or self.mark not in parent.command:
                self.assertTrue(not MACOS or now[pid].ppid == 1, now[pid])
                return pid
            self.assertLess(time.monotonic(), deadline, f"{pid} was never orphaned")
            time.sleep(0.05)

    def handoff(self) -> tuple[ProcessRange, int, str]:
        """A session whose target leaves one detached escapee and exits. The escapee hands off when the teardown first
        re-checks it — after the first reading of the host, inside the grace: it starts a successor (its environment
        and directory inherited) and exits. (The range, the escapee's pid, the successor's tag.)"""
        request = self.dir.parent / "handoff"
        successor = self.subject("successor")
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject(
            "escapee", life=0, how="on_request", request=str(request), argv=successor)))
        self.assertEqual(r.wait(20), 0)
        escapee, real = self.orphaned(self.tags[1]), client._is_gone

        def is_gone(pid, proc):
            if pid == escapee and not request.exists():
                request.write_text("go")
                deadline = time.monotonic() + 15
                while self.pids(self.tags[1]):         # until the successor is exec'd and the escapee has exited
                    self.assertLess(time.monotonic(), deadline, "the escapee never handed off")
                    time.sleep(0.05)
            return real(pid, proc)
        patch = mock.patch.object(client, "_is_gone", is_gone)
        patch.start()
        self.addCleanup(patch.stop)
        return r, escapee, self.tags[0]

    def two_sessions(self) -> tuple[ProcessRange, ProcessRange, int]:
        """Sessions A and B in the same directory; B, started during A, leaves an escapee there. (A, B, the escapee.)"""
        a = self.session([PY, "-c", "pass"])           # started first: what B leaves is born during A
        self.assertEqual(a.wait(20), 0)
        b = self.session(self.subject("target", life=0, how="session", argv=self.subject("stay")))
        self.assertEqual(b.wait(20), 0)
        return a, b, self.orphaned(self.tags[0])

    def assert_missed(self, r, pid: int) -> None:
        self.assertEqual(self.teardown(r), [])         # LIMIT: the session ends clean ...
        self.assertIn(pid, pr.process_table())         # ... beside a live process its target caused

    def assert_escaped(self, r, pid: int, by=None) -> RangeEscaped:
        """The teardown refuses the session naming `pid`; the range signalled nothing and the process is alive after.
        `by`: the rules the scan may have found it by (macOS), or None (found by release() itself: nothing said)."""
        with self.assertRaises(RangeEscaped) as e:
            self.teardown(r)
        said = str(e.exception)
        self.assertRegex(said, rf"^r: processes left the range and were not proved gone 1s after release: \[(.*, )?{pid}[],]")
        self.assertEqual(r.ledger, [])               # the range sent no signal at all: the escapee is not its
        self.assertIn(pid, pr.process_table())       # alive after the teardown that named it
        self.assertTrue(r._reaped)
        if by is None:
            self.assertNotIn("identified by", said)  # release() itself named it (Linux: the subreaper)
        else:
            self.assertIn("; orphaned, not signalled, identified by: {", said)
            rules = [rule for rule in (BY_TOKEN, BY_CWD) if f"{pid}: {rule!r}" in said]
            self.assertEqual(len(rules), 1, said)    # named with exactly one rule ...
            self.assertIn(rules[0], by)              # ... one the test expects
        return e.exception


@unittest.skipUnless(POSIX, "a Windows job has no BREAKAWAY_OK: no member can leave it, and escaped() is empty there")
class Escapes(Real):
    """One required outcome on every POSIX host: a process that left the range and was orphaned refuses the session."""

    def escape(self, how: str) -> None:
        stay = self.subject("stay")
        r = self.session(self.subject("target", life=0, how=how, argv=stay))
        self.assertEqual(r.wait(20), 0)                # the target is gone ...
        pid = self.orphaned(self.tags[0])              # ... and what it started is an orphan outside the group
        self.assertNotEqual(pr.process_table()[pid].group, r.group)
        self.assertEqual(r.members(), [])
        if MACOS:
            self.assertEqual(r.escaped(), [])          # launchd adopted it: the range no longer sees it
        self.assert_escaped(r, pid, (BY_TOKEN, BY_CWD) if MACOS else None)

    def test_a_double_forked_daemon_is_found(self):
        self.escape("daemon")

    def test_a_detached_child_whose_parent_exits_is_found(self):
        self.escape("session")

    def test_a_child_in_a_new_process_group_whose_parent_exits_is_found(self):
        self.escape("group")

    def test_a_found_orphan_that_ends_within_the_grace_is_named_and_the_session_keeps_its_outcome(self):
        client.ESCAPEE_GRACE_S = 20.0
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject("ends", life=3.0)))
        self.assertEqual(r.wait(20), 0)
        pid = self.orphaned(self.tags[0])
        self.assertEqual(self.teardown(r), [pid])      # gone within the grace: named, not a refusal (PL-7)

    def test_CONTROL_a_child_that_stays_in_the_group_is_stopped_and_the_session_ends_clean(self):
        r = self.session(self.subject("target", life=0, how="member", argv=self.subject("stay")))
        self.assertEqual(r.wait(20), 0)
        pid = self.one(self.tags[0])
        self.assertEqual([p.pid for p in r.members()], [pid])
        self.assertEqual(self.teardown(r), [])         # no exception, nothing named
        self.assertEqual([s["stage"] for s in r.ledger], ["cooperative"])
        self.assertEqual((self.pids(self.tags[0]), r.left_the_range()), ([], []))

    def test_CONTROL_a_detached_child_whose_parent_is_alive_is_seen_by_the_release_as_before(self):
        r = self.session(self.subject("target", life=30, how="session", argv=self.subject("stay")))
        pid = self.one(self.tags[0])
        deadline = time.monotonic() + 10
        while [p.pid for p in r.escaped()] != [pid]:   # its parent is a live member: escaped() itself sees it
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        with self.assertRaises(RangeEscaped) as e:
            self.teardown(r)
        self.assertEqual(str(e.exception), f"r: processes left the range and were not proved gone 1s after release: [{pid}]")
        self.assertEqual([p.pid for p in r.left_the_range()], [pid])   # release() named it: the message it always was
        self.assertEqual(self.pids(self.tags[0]), [pid])


@unittest.skipUnless(POSIX, "a Windows job has no BREAKAWAY_OK: nothing leaves it, and nothing is scanned for")
class FalsePositives(Real):
    """A process that merely sits in the session's directory is not the session's: the teardown stays clean beside it."""

    def bystander(self, role: str, how: str | None = None) -> int:
        """A process of this TEST, not of the session, with its working directory in the session's: `how` "daemon"
        makes it an orphan (parent 1), None leaves it this test's own child. No session token is in its environment."""
        env = {k: v for k, v in os.environ.items() if k != ENV}
        stay = self.subject(role)
        argv = stay if how is None else self.subject(role + "-starter", life=0, how=how, argv=stay)
        self.started.append(subprocess.Popen(argv, cwd=str(self.dir), env=env, stdin=subprocess.DEVNULL))
        tag = self.tags[-1] if how is None else self.tags[-2]
        return self.one(tag) if how is None else self.orphaned(tag)

    def test_an_orphan_that_was_in_the_directory_before_the_session_started_is_not_reported(self):
        pid = self.bystander("older", how="daemon")    # the operator's own daemon, shell or editor: older, orphaned
        time.sleep(2.1)                                # births are whole seconds: older by at least one of them
        r = self.session([PY, "-c", "pass"])
        self.assertEqual(r.wait(20), 0)
        self.assertEqual(self.teardown(r), [])         # clean
        self.assertEqual(self.pids(self.tags[0]), [pid])

    def test_a_process_started_in_the_directory_during_the_session_by_someone_else_is_not_reported(self):
        r = self.session([PY, "-c", "pass"])
        self.assertEqual(r.wait(20), 0)
        pid = self.bystander("younger")                # born during the session, in its directory: its parent is alive
        self.assertEqual(self.teardown(r), [])         # clean
        self.assertEqual(self.pids(self.tags[0]), [pid])

    @unittest.skipIf(MACOS, "on macOS rule C names it for both sessions: "
                            "DeclaredLimits.test_DECLARED_LIMIT_another_session_s_escapee_in_the_directory_is_reported_by_both")
    def test_another_session_s_escapee_in_the_same_directory_is_reported_by_its_own_session_only(self):
        a, b, pid = self.two_sessions()
        self.assertEqual(self.teardown(a), [])         # clean: B's anchor adopted it, not A's
        self.assert_escaped(b, pid)


def _hidden(pid: int) -> bool:
    """Whether `ps -E` hides this process's environment (an Apple platform binary)."""
    shown = subprocess.run(["ps", "-E", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, check=True)
    return ENV not in shown.stdout.decode("utf-8", "replace")


@unittest.skipUnless(MACOS, "which rule of the scan finds what: the scan runs on macOS only (Linux: the subreaper)")
class Identification(Real):
    """macOS: each rule of the scan with real processes."""

    OWN_ENV = {"PATH": os.environ.get("PATH", "")}     # an environment built from nothing: no token in it

    def leave(self, tag: int = 0, **child) -> tuple[ProcessRange, int]:
        """A session whose target starts one detached child as `child` says and exits; the orphan's pid."""
        r = self.session(self.subject("target", life=0, how="session", **child))
        self.assertEqual(r.wait(20), 0)
        return r, self.orphaned(self.tags[tag])

    def test_T_the_token_finds_a_child_that_changed_directory(self):
        r, pid = self.leave(argv=self.subject("stay"), cwd=os.sep)
        if _hidden(pid):
            self.skipTest(f"{PY} is a binary whose environment ps -E hides: rule T cannot be shown with it")
        self.assert_escaped(r, pid, (BY_TOKEN,))

    def test_T_the_token_finds_a_child_of_a_session_that_was_given_no_directory(self):
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject("stay")), cwd=None)
        self.assertEqual(r.wait(20), 0)
        pid = self.orphaned(self.tags[0])
        if _hidden(pid):
            self.skipTest(f"{PY} is a binary whose environment ps -E hides: rule T cannot be shown with it")
        self.assert_escaped(r, pid, (BY_TOKEN,))

    def test_C_the_directory_finds_a_child_that_was_given_an_environment_of_its_own(self):
        r, pid = self.leave(argv=self.subject("stay"), env=self.OWN_ENV)
        self.assert_escaped(r, pid, (BY_CWD,))

    def test_C_the_directory_finds_a_platform_binary_whose_environment_ps_hides(self):
        r, pid = self.leave(argv=self.sleeper())
        self.assert_escaped(r, pid, (BY_CWD,) if _hidden(pid) else (BY_TOKEN,))   # found either way; by C where hidden

    def test_an_escapee_that_hands_off_to_a_successor_within_the_grace_is_followed_to_it(self):
        """The first reading finds the escapee; it starts a successor and exits before the grace is over. The host is
        read again after each re-check, so the session is refused naming the successor, not kept because the escapee
        it found is gone (measured before this: clean, the successor alive; at `aisef run`: PASS / COMMIT, exit 0)."""
        r, escapee, tag = self.handoff()
        with self.assertRaises(RangeEscaped) as e:
            self.teardown(r)
        successor = self.one(tag)                      # alive after the teardown that named it
        self.assertRegex(str(e.exception), rf"^r: processes left the range and were not proved gone 1s after release: "
                                           rf"\[{successor}\]; orphaned, not signalled, identified by: \{{{successor}: ")
        self.assertEqual((r.ledger, self.pids(self.tags[1])), ([], []))   # nothing signalled; the escapee went itself

    def test_a_child_of_an_escapee_is_found_though_it_has_neither_token_nor_directory(self):
        kid = self.subject("kid")
        r, pid = self.leave(1, argv=self.subject("stay", how="member", argv=kid, env=self.OWN_ENV, cwd=os.sep))
        child = self.one(self.tags[0])                 # the kid: its own environment, another directory, a live parent
        with self.assertRaises(RangeEscaped) as e:
            self.teardown(r)
        rule = BY_CWD if _hidden(pid) else BY_TOKEN
        self.assertIn(f"[{min(pid, child)}, {max(pid, child)}]; orphaned, not signalled, identified by: "
                      f"{dict(sorted({pid: rule, child: f'child of escapee {pid}'}.items()))}", str(e.exception))
        self.assertEqual((r.ledger, self.pids(self.tags[0]), self.pids(self.tags[1])), ([], [child], [pid]))


@unittest.skipUnless(MACOS, "limits of the macOS scan: on Linux the subreaper decides each of these by ancestry")
class DeclaredLimits(Real):
    """DECLARED LIMITS of the macOS scan, measured. Each test documents what the mechanism does NOT do: the teardown is
    wrong here (clean beside a live process the session caused, or a refusal for one it did not start), and the test
    pins that so the limit cannot change unnoticed. None of them is evidence that the finding is closed. Unarmed (this
    test process): at `aisef run` the armed controller's S1 refuses each "is not found" shape here (D-036; the armed
    twins in tests/v2/p4/test_containment.py, the entry shapes 06, 07b, 10a, 12)."""

    OWN_ENV = {"PATH": os.environ.get("PATH", "")}

    def test_DECLARED_LIMIT_a_child_with_its_own_environment_that_changed_directory_is_not_found(self):
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject("stay"), env=self.OWN_ENV,
                                      cwd=os.sep))
        self.assertEqual(r.wait(20), 0)
        self.assert_missed(r, self.orphaned(self.tags[0]))

    def test_DECLARED_LIMIT_a_platform_binary_started_in_another_directory_is_not_found(self):
        r = self.session(self.subject("target", life=0, how="session", argv=self.sleeper(), cwd=os.sep))
        self.assertEqual(r.wait(20), 0)
        pid = self.orphaned(self.tags[0])
        if not _hidden(pid):
            self.skipTest("this host shows a platform binary's environment (the token finds it): no limit here")
        self.assert_missed(r, pid)

    def test_DECLARED_LIMIT_a_session_given_no_directory_does_not_find_a_child_with_its_own_environment(self):
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject("stay"), env=self.OWN_ENV),
                         cwd=None)                     # rule C has no directory to go by: only the token is left
        self.assertEqual(r.wait(20), 0)
        self.assert_missed(r, self.orphaned(self.tags[0]))

    def test_DECLARED_LIMIT_an_unrelated_orphan_born_in_the_session_s_directory_during_the_session_is_reported(self):
        """The false positive rule C cannot exclude: no token, parent 1, born during the session, in its directory —
        exactly what a child with its own environment looks like, though this TEST started it, not the session."""
        r = self.session([PY, "-c", "pass"])
        self.assertEqual(r.wait(20), 0)
        env = {k: v for k, v in os.environ.items() if k != ENV}
        self.started.append(subprocess.Popen(
            self.subject("starter", life=0, how="daemon", argv=self.subject("unrelated")), cwd=str(self.dir), env=env,
            stdin=subprocess.DEVNULL))
        pid = self.orphaned(self.tags[0])
        self.assert_escaped(r, pid, (BY_CWD,))         # LIMIT: reported, though the session never started it

    def test_DECLARED_LIMIT_another_session_s_escapee_in_the_directory_is_reported_by_both(self):
        """The refusing side again: the token B's escapee shows is no pass for A (a process can show any text it
        likes), so A names it by rule C, as B names it by its token (Linux: B's only, by ancestry)."""
        a, b, pid = self.two_sessions()
        self.assert_escaped(a, pid, (BY_CWD,))         # LIMIT: refused, though A never started it
        self.assert_escaped(b, pid, (BY_CWD,) if _hidden(pid) else (BY_TOKEN,))

    def test_DECLARED_LIMIT_a_child_that_rewrites_its_command_line_and_changed_directory_is_not_found(self):
        """`ps -E` reads the argument and environment strings from the process's own memory: overwritten (what
        setproctitle does), they no longer show the token, and away from the directory nothing else ties it to the
        session (in the directory rule C still finds it)."""
        r = self.session(self.subject("target", life=0, how="session", argv=self.subject("stay", rewrite=True),
                                      cwd=os.sep))
        self.assertEqual(r.wait(20), 0)
        pid, deadline = self.orphaned(self.tags[0]), time.monotonic() + 15
        while not _hidden(pid):                        # until it has overwritten its strings: no token shown any more
            self.assertLess(time.monotonic(), deadline, f"{pid} still shows {ENV}")
            time.sleep(0.05)
        self.assert_missed(r, pid)

    def test_DECLARED_LIMIT_a_child_in_the_directory_whose_live_parent_is_not_found_is_not_found(self):
        """Rule C needs parent 1: an escapee with its own environment that changed directory (not found) keeps alive
        a child of its own environment that sits in the session's directory — neither is found."""
        kid = self.subject("kid")
        stay = self.subject("stay", how="member", argv=kid, env=self.OWN_ENV, cwd=str(self.dir))
        r = self.session(self.subject("target", life=0, how="session", argv=stay, env=self.OWN_ENV, cwd=os.sep))
        self.assertEqual(r.wait(20), 0)
        parent, child = self.orphaned(self.tags[1]), self.one(self.tags[0])
        self.assert_missed(r, parent)
        self.assertEqual(self.pids(self.tags[0]), [child])   # in the directory, alive, not named


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux's teardown reads nothing after release(); macOS reads "
                                                        "the host again on every poll (Identification)")
class DeclaredLimitsLinux(Real):
    """A DECLARED LIMIT of the Linux teardown, as in 2.2.0: the PL-7 re-check polls the pids release() named and reads
    nothing else, so an escapee that hands off within the grace keeps the session's outcome. It passing is not a claim
    of closure. Unarmed (this test process): at `aisef run` the armed controller (a child subreaper) keeps the successor
    in its subtree and S1 refuses it (D-036; tests/v2/p4/test_containment.py `SessionTeardownArmed`, the entry shapes
    01b and 09a)."""

    def test_DECLARED_LIMIT_an_escapee_that_hands_off_to_a_successor_within_the_grace_is_not_followed(self):
        r, escapee, tag = self.handoff()
        self.assertEqual(self.teardown(r), [escapee])  # LIMIT: named as gone, the session keeps its outcome ...
        self.assertEqual(len(self.pids(tag)), 1)       # ... beside the live successor it started


@unittest.skipUnless(POSIX, "a Windows job has no BREAKAWAY_OK: nothing leaves it")
class DeclaredLimitsEveryPosixHost(Real):
    """What neither mechanism sees, Linux's subreaper or the macOS scan: what a parent that was already running outside
    the session starts for it is not the session's descendant, carries no token and has a live parent. Measured on every
    POSIX host; it passing is not a claim of closure. The armed controller (D-036) does not close it either: such a
    process is not the run's descendant and carries no mark (the entry shapes C4a, C4b, C4c). Class 4 is NOT an
    accepted limit: an open P1 release blocker (Owner ruling 2026-12-04 B-2)."""

    def test_DECLARED_LIMIT_a_process_a_server_outside_the_session_starts_for_it_is_not_found(self):
        """A parent that was already running (tmux, launchd, `at`, a build daemon) starts it on the session's request:
        no token (the server's environment), a live parent of its own — not the session's, as far as any reading goes."""
        request = self.dir.parent / "request"
        env = {k: v for k, v in os.environ.items() if k != ENV}
        served = self.subject("served")
        server = self.subject("server", how="on_request", request=str(request), argv=served, cwd=str(self.dir))
        self.started.append(subprocess.Popen(server, env=env, stdin=subprocess.DEVNULL))
        self.one(self.tags[1])                         # the server is up, before the session
        r = self.session([PY, "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('go')", str(request)])
        self.assertEqual(r.wait(20), 0)
        self.assert_missed(r, self.one(self.tags[0]))


if __name__ == "__main__":
    unittest.main()
