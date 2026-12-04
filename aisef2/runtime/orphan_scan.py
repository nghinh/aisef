"""Orphaned escapees of a model session on a host with no child subreaper (macOS): found and named, never signalled.

On Linux the anchor of a process range is a child subreaper: a process that left the range (`setsid`, `setpgid`) and
then lost its parent re-parents to the anchor, where `ProcessRange.release()` sees it and raises `RangeEscaped`. macOS
has no subreaper. The orphan re-parents to launchd, nothing in the process table ties it to the range any more, and the
release returned clean beside a live writer (FINDING-D2-MACOS-ORPHAN-ESCAPE-001, measured on 2.2.0: `aisef run` said
PASS / COMMIT). The session teardown (`client._release_session`) asks this module instead, once the session's range is
disposed and again on every poll of the grace, and re-checks what it names exactly as it re-checks what the release
named: an escapee that starts a successor and exits within the grace is followed to that successor. A process is an
escapee when:

* **T** — its environment, as `ps -E` prints it, carries the session's own token: `ENV=<128 random bits>`, which the
  session adds to its target's environment and every child inherits. Sufficient by itself.
* **C** — it does not show this session's token, its parent is 1 (it was orphaned), it was born after the session
  started (`ps` elapsed time against the controller's clock, both in whole seconds: one born up to about a second
  before the session can count as born during it), and its working directory (`lsof -d cwd`) is the session's `cwd` or
  below. This is the child that was given an environment of its own, and the Apple platform binary whose environment
  `ps -E` hides (measured 2026-12-03: `/bin/sleep`, `/bin/sh`): both still have the directory they inherited. All four
  conditions, never one alone — a process that merely sits in the directory (the operator's shell or editor: older
  than the session, or with a live parent of its own) is not reported. Another session's token, or any text naming
  the variable, is no exemption: what it shows is the process's own to write, and an orphan writing in this session's
  directory is reported whoever started it. ("Born during the run, now parent 1" alone was rejected for the mutation
  runner because of launchd jobs, docs/v2.1/MUTATION-RUNNER-V2.md §2.4; those have no working directory in the
  session's.)
* **child** — its parent is a process found here: what an escapee starts left the range with it.

Detection only (INV-MUTATION-AUTHORITY: what the code under test did never widens destructive authority). Nothing
found here is signalled, by this module or by its caller — it is not the range's. It is named, with the rule that found
it, and the session is refused while it is alive. (The one process this module can stop is its own `ps` or `lsof` that
did not answer within READ_TIMEOUT_S: `subprocess.run` ends the child it started.)

Fail closed: a reading that cannot be taken as the tool printed it — `ps` or `lsof` missing, failing or not answering
within READ_TIMEOUT_S, a line that is no row, a reading that does not list this process — raises `Unreadable`; no
partial reading is used, and the session is refused: an orphaned escapee cannot be ruled out.

What stays invisible, each pinned as a DECLARED LIMIT in tests/v2/p4/test_orphan_scan.py. On macOS: a process with
neither the token as `ps -E` shows it nor the directory (its own environment and a `chdir` away; a platform binary
started elsewhere; one that overwrote its command line and environment strings, as setproctitle does — `ps -E` reads
them from the process's own memory — and changed directory; any child with its own environment of a session given no
`cwd`, which has rule T only), and a process inside the directory whose parent is alive and itself not found (rule C
needs parent 1). On every POSIX host: a process a parent outside the session starts for it (a server that was already
running, launchd, `at`): no token, not the session's descendant. That one (class 4) is not an accepted limit: it is an
open P1 release blocker (Owner ruling 2026-12-04 B-2). On Linux, where nothing here runs: an escapee the
release named that starts a successor and exits within the grace (the re-check polls the named pids only). Read, not
tested: a process of another user, `sudo` and setuid binaries included (neither reading shows it); one started after
the last reading by a process the scan does not see; and rule C after a wall-clock step back of d seconds during the
session (it misses what was born in the first d seconds). And rule C reports any orphan that was born during the
session inside the session's directory, whoever started it — another session's escapee included (a DECLARED LIMIT
too, on the side of refusing).

Stdlib only; imports nothing of the kernel. macOS `ps` and `lsof`; nothing is asked on Linux (the subreaper) or on
Windows (a job has no way out): `watch` is None there.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from typing import Callable, Mapping, NamedTuple, Sequence

ENV = "AISEF_RANGE_TOKEN"
NEEDED = sys.platform == "darwin"   # the one supported host with no child subreaper
PS = ("ps", "-E", "-ww", "-A", "-o", "pid=,ppid=,pgid=,stat=,etime=,command=")
LSOF = ("lsof", "-nP", "-w", "-a", "-d", "cwd", "-F0pn", "-p")
BY_TOKEN = "its environment carries the session's token"
BY_CWD = ("orphaned (parent 1), born during the session, its working directory in the session's, "
          "without the session's token")
#: a `ps` or `lsof` that has not answered by then is no reading (fail closed), not a teardown that never ends
READ_TIMEOUT_S = 60.0
#: one `ps` row: pid ppid pgid stat etime [command and environment]; etime is [[dd-]hh:]mm:ss
_ROW = re.compile(r" *([0-9]+) +([0-9]+) +([0-9]+) +([^ ]+) +(?:(?:([0-9]+)-)?([0-9]+):)?([0-9]+):([0-9]+)(?: +(.*))?")


class Unreadable(Exception):
    """The host could not be read as the tool printed it: whether an orphaned escapee is alive is not known."""


class Row(NamedTuple):
    ppid: int
    pgid: int
    stat: str
    age: int   # `etime`: whole seconds, the second it was read minus the second it started
    shown: str  # the command AND the environment, as printed: searched, never stored or reported (secrets)


class Watch(NamedTuple):
    """What a session's teardown finds its orphans by: the token its target was given, when it started, its directory."""
    token: str
    since: float       # time.time() just before the range started
    cwd: str | None

    def env(self, env: Mapping[str, str] | None) -> dict:
        """The target's environment — the one given, or this process's — with the token on top."""
        return {**(os.environ if env is None else env), ENV: self.token}


def watch(cwd) -> Watch | None:
    """A watch for a session about to start, where one is needed (macOS); None elsewhere. Take it just before the
    range starts: its clock dates rule C."""
    return Watch(os.urandom(16).hex(), time.time(), None if cwd is None else str(cwd)) if NEEDED else None


def rows(raw: bytes) -> dict[int, Row]:
    """Every line of the `ps` reading is a row, or the reading is refused. A row ends at "\\n" and nowhere else (`ps`
    escapes a line feed inside what it prints, and prints U+2028 and the like raw), so bytes are split, then decoded."""
    out: dict[int, Row] = {}
    for line in raw.decode("utf-8", "replace").split("\n"):
        if not line.strip(" "):
            continue
        m = _ROW.fullmatch(line)
        if m is None or int(m[1]) in out:
            raise Unreadable(f"ps printed a line that is not a process row, or a process twice: {line[:80]!r}")
        age = ((int(m[5] or 0) * 24 + int(m[6] or 0)) * 60 + int(m[7])) * 60 + int(m[8])
        out[int(m[1])] = Row(int(m[2]), int(m[3]), m[4], age, m[9] or "")
    return out


def cwds(raw: bytes) -> dict[int, str]:
    """`lsof -F0pn` -> {pid: working directory}: each field ends at NUL, which no path holds, each set at a line feed.
    A field that is not `p<digits>`, `f...` or `n...`, or output that stops inside a field, refuses the reading."""
    *fields, tail = raw.split(b"\0")
    if tail not in (b"", b"\n"):
        raise Unreadable(f"lsof output ends inside a field: {tail[:80]!r}")
    out: dict[int, str] = {}
    pid = None
    for field in fields:
        field = field[1:] if field[:1] == b"\n" else field
        kind, value = field[:1], field[1:].decode("utf-8", "replace")
        if kind == b"p" and re.fullmatch("[0-9]+", value):
            pid = int(value)
        elif kind == b"n" and pid is not None:
            out[pid] = value
        elif kind != b"f":
            raise Unreadable(f"lsof printed a field that is not p, f or n of a process: {field[:80]!r}")
    return out


def _read(argv: Sequence[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(list(argv), capture_output=True, timeout=READ_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise Unreadable(f"{argv[0]} did not answer within {READ_TIMEOUT_S:g}s") from None
    except OSError as e:
        raise Unreadable(f"{argv[0]} could not be run: {type(e).__name__}: {e}") from None


def _cwd_of(pids: Sequence[int]) -> dict[int, str]:
    """The working directories of `pids`. lsof exits 1 when one of them is gone or is not this user's, so its status
    says nothing; it is always asked about this process too, and an answer without it is no answer."""
    out = cwds(_read([*LSOF, ",".join(map(str, [os.getpid(), *pids]))]).stdout)
    if os.getpid() not in out:
        raise Unreadable("lsof did not list this process's working directory")
    return out


def decide(table: Mapping[int, Row], token: str, window: int, cwd: str | None,
           cwd_of: Callable[[Sequence[int]], Mapping[int, str]] = _cwd_of) -> dict[int, str]:
    """{pid: the rule that found it} over one reading taken `window` whole seconds after the session started — the module's
    rule, pure but for `cwd_of`, which is asked only about the processes rule C still has to place (often none), never
    about the whole host."""
    me = os.getpid()
    if me not in table:
        raise Unreadable("ps did not list this process")
    mine = f"{ENV}={token}"
    live = {pid: r for pid, r in table.items() if pid != me and not r.stat.startswith("Z")}
    found = {pid: BY_TOKEN for pid, r in live.items() if mine in r.shown}
    root = None if cwd is None else os.path.realpath(cwd)
    ask = [] if root in (None, os.path.realpath(os.sep)) else sorted(
        pid for pid, r in live.items() if pid not in found and r.ppid == 1 and r.age <= window)
    if ask:
        marks = tuple({m.rstrip(os.sep) + os.sep for m in (str(cwd), root)})
        found.update({pid: BY_CWD for pid, d in cwd_of(ask).items() if pid in ask and (d + os.sep).startswith(marks)})
    while True:
        more = {pid: f"child of escapee {r.ppid}" for pid, r in live.items() if pid not in found and r.ppid in found}
        if not more:
            return found
        found.update(more)


def find(w: Watch) -> dict[int, tuple[int, int, str]]:
    """{pid: (ppid, pgid, the rule that found it)} for the session `w` watches, read now (once its range is disposed)."""
    ps = _read(PS)
    # `etime` is now and the start, each truncated to the second, subtracted (measured: 00:01 at a true age of 0.10 s);
    # the window is taken the same way after the reading, so a process born after `since` is never older than it
    window = int(time.time()) - int(w.since)
    if ps.returncode != 0:
        raise Unreadable(f"ps -E exited {ps.returncode}")
    table = rows(ps.stdout)
    return {pid: (table[pid].ppid, table[pid].pgid, how) for pid, how in decide(table, w.token, window, w.cwd).items()}
