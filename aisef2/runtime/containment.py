"""What the run's processes leave alive, found at the points of a story where no range is open (D-036): named, never
signalled.

A range's own release sees what left it while the escapee's parent is a member (POSIX) or, on Linux, once it is
orphaned to the range's anchor (a child subreaper) before the anchor is reaped; `orphan_scan` adds, on macOS, what a
developer session's token or directory still shows. None of them sees (measured on 635b5b83, FINDING-D2-MACOS-ORPHAN-
ESCAPE-001): on Linux, a hand-off after the anchor is reaped; on macOS, an orphan with neither the token nor the
directory, and every orphan of a probe, test, tool or OCR range. This module arms the CONTROLLER once, at process entry
(`aisef run`, before any range starts), so that every process the run starts, through any depth and any detachment,
stays recognisable for the controller's life:

* **Linux** — the controller is a child subreaper. An orphan below it re-parents to the nearest live subreaper above
  it — a range's anchor, then the controller — never to init, so every live process the run started stays in the
  controller's subtree (setsid, a double fork, the escapee's own subreaper flag and a pid namespace whose init is its
  descendant do not leave it).
* **macOS** — the controller enters a Seatbelt profile that allows everything, lets `/bin/ps` (setuid: refused inside
  any profile otherwise, measured) run outside it, and denies the mach-lookup of one global name A that holds 128
  random bits; its sibling B stays allowed. The profile is inherited through fork, exec, setsid, posix_spawn (a
  disclaimed one too), chdir, a rebuilt environment and a rewritten argv, and no process can leave it. A process of this
  run is one for which `sandbox_check` reads deny on A and allow on B: an unsandboxed process reads allow on both, an
  app-sandboxed one deny on both (measured). The mark is a name, not a file: there is nothing on disk a process of the
  run could remove or rename to hide from a reading (a file-path mark reads deny for every process once its file is
  gone).
* **Windows** — a range is a job no member can leave: nothing is armed, nothing is read (`strays` is empty).

`settle` reads the host until nothing of the run but the controller is alive, or the PL-7 grace ends: what was found
and went within the grace is returned (named; the outcome is kept); what stays refuses (`RangeEscaped`). Nothing is
signalled, by this module or by its callers (INV-MUTATION-AUTHORITY: what the code under test did never widens
destructive authority; the process is identified by the OS — a subtree under a subreaper, a Seatbelt label the process
cannot drop — never by anything it printed). Fail closed: a controller that cannot be armed refuses the run before it
starts (`ArmFailed`); an armed controller whose own mark does not read as armed, a host listing that fails or is cut, a
check that errors on a live pid, or a `ps` that does not list the controller refuses the story (`Unreadable` becomes
`RangeEscaped`). Not armed (an in-process call: a test, a library use of `execute()`): nothing is found, exactly as
before — the arming is a process entry's, never a library's.

Costs, macOS: code inside the run cannot apply a sandbox of its own (EPERM) nor exec a setuid binary other than
`/bin/ps`; a controller that already runs inside a sandbox refuses to start; `sandbox_check` is a private SPI and
`sandbox_init` deprecated — a change there fails closed (the self-check), never open. Linux: an adopted orphan that
ends stays a zombie of the controller until the controller exits; a process is counted gone only when it has `ended`
(one read of its stat: the leader Z or X and one thread or none). A zombie LEADER is not an ended process: a process
whose main thread ended by the raw exit syscall reads Z in /proc/<pid>/stat while another of its threads goes on writing
(measured, lane B review 2026-12-04), and process_range's table skips it (that table is an EXECUTION_DIGEST source and
stays as it is), so this module reads /proc itself (`_linux_table`) and keeps such a leader, and the parent edges
through it.

A hand-off chain (X1b: each process forks its successor and exits within a few ms) is alive at no reading: a reading
takes the host one pid at a time. **Linux**: each process of it that ends is left behind as the controller's zombie
(nothing of the controller reaps a process it adopted), so `settle` also reads the controller's ended children before
and after each reading (`_ended`). A reading that finds nothing proves nothing of the run alive only when no child of
the controller ended since the last reading (of this settle or the one before) and none was seen: one did — the run was
alive unseen — and settle reads again; what keeps starting and ending past the grace refuses, what ends within it is
named and kept (PL-7). **macOS**: launchd
reaps an orphan, nothing is left to read, and the chain passes (measured PASS / COMMIT): an open P1 release blocker
(Owner ruling 2026-12-04 B-3), not a declared limit (tests/v2/test_v22_orphan_escape_entrypoint.py, BLOCKER shapes).
"""

from __future__ import annotations

import ctypes
import os
import pathlib
import signal
import subprocess
import sys
import time

from aisef2.runtime.process_range import Proc, RangeEscaped, descendants, pid_alive

LINUX = sys.platform.startswith("linux")
MACOS = sys.platform == "darwin"
#: PL-7: the same grace and poll as a session's escapee (client.ESCAPEE_GRACE_S, client.POLL_S); never shortened here
GRACE_S, POLL_S = 60.0, 5.0
#: a `ps` that has not answered by then is no reading (fail closed), as orphan_scan.READ_TIMEOUT_S
READ_TIMEOUT_S = 60.0
BY_TREE = "a live descendant of the controller (the controller is a child subreaper)"
BY_MARK = "carries this run's Seatbelt mark"
_PR_SET_CHILD_SUBREAPER = 36
_SANDBOX_FILTER_GLOBAL_NAME = 2   # enum sandbox_filter_type: NONE 0, PATH 1, GLOBAL_NAME 2
_PID_SLOTS = 32768                # proc_listallpids buffer: a listing that fills it is cut (fail closed)


class Unreadable(Exception):
    """Whether a process of the run is alive cannot be read."""


class ArmFailed(Exception):
    """The controller could not be armed: the run must not start."""


#: Linux "subreaper"; macOS the mark's 128-bit token; None: not armed (Windows, or nobody armed this process)
ARMED: str | None = None
#: set by a process entry (`python3 -m aisef`, the console script, `python3 -m aisef2.app.cli`): only then does
#: `aisef run` arm — an in-process call (a test, a library) never sandboxes or re-parents the process it runs in
ENTRY = False
#: Linux: the controller's ended children accounted for — none at arming, then what the last reading of `settle` read
#: (`_ended`): one that ended after it and before the next settle (a hand-off chain between two points, while a range
#: was open or the PL-7 grace re-checked a named escapee) is new at that settle's first reading
_ACCOUNTED: set[int] = set()


def _sb():
    sb = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    sb.sandbox_check.restype, sb.sandbox_check.argtypes = ctypes.c_int, [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    sb.sandbox_init.restype = ctypes.c_int
    sb.sandbox_init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p)]
    return sb


def _names(token: str) -> tuple[str, str]:
    return f"com.aisef.containment.{token}.a", f"com.aisef.containment.{token}.b"


def _denies(sb, pid: int, name: str) -> int:
    """sandbox_check(pid, "mach-lookup", GLOBAL_NAME | NO_REPORT, name): 1 deny, 0 allow, -1 error. The name is the
    variadic argument: passed beyond argtypes, so ctypes passes it as one (a fixed 4-argument prototype reads -1 on
    arm64, measured)."""
    flags = _SANDBOX_FILTER_GLOBAL_NAME | ctypes.c_int.in_dll(sb, "SANDBOX_CHECK_NO_REPORT").value
    return sb.sandbox_check(pid, b"mach-lookup", flags, ctypes.c_char_p(name.encode()))


def _self_check(sb) -> None:
    a, b = _names(ARMED)
    if (_denies(sb, os.getpid(), a), _denies(sb, os.getpid(), b)) != (1, 0):
        raise Unreadable("the controller's own mark does not read as armed (deny A, allow B)")


def arm() -> None:
    """Arm this process (the controller), once, before any range starts. ArmFailed: the run must not start."""
    global ARMED
    if ARMED is not None or os.name == "nt":
        return
    if LINUX:
        if signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN:   # inherited across exec: the kernel then reaps every
            # child at once, so no adopted process that ends is left to read (`_ended`) and a hand-off chain is unseen
            raise ArmFailed("SIGCHLD is ignored in the controller: an adopted process of the run that ends would leave "
                            "nothing to read (a hand-off chain could not be found)")
        if ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_CHILD_SUBREAPER, ctypes.c_ulong(1), ctypes.c_ulong(0),
                                                    ctypes.c_ulong(0), ctypes.c_ulong(0)) != 0:
            raise ArmFailed(f"the controller could not become a child subreaper (errno {ctypes.get_errno()})")
        ARMED = "subreaper"
        return
    if not MACOS:
        raise ArmFailed(f"no containment for {sys.platform}: a process the run starts could not be told from others")
    sb = _sb()
    if sb.sandbox_check(os.getpid(), None, 0) != 0:
        raise ArmFailed("the controller already runs inside a sandbox: a profile cannot be applied inside another "
                        "(sandbox_apply: EPERM, measured)")
    token = os.urandom(16).hex()
    a, _ = _names(token)
    profile = ('(version 1)(allow default)(allow process-exec (literal "/bin/ps") (with no-sandbox))'
               f'(deny mach-lookup (global-name "{a}"))')
    err = ctypes.c_char_p()
    if sb.sandbox_init(profile.encode(), 0, ctypes.byref(err)) != 0:
        raise ArmFailed(f"sandbox_init: {err.value!r}")
    ARMED = token
    try:
        _self_check(sb)
    except Unreadable as e:
        raise ArmFailed(str(e)) from None


def _live(pids: list[int]) -> dict[int, str]:
    """`pids` without the zombies and the ones already gone, as /bin/ps lists them — asked about the controller too,
    and an answer that does not list it is no answer."""
    me = os.getpid()
    try:
        r = subprocess.run(["/bin/ps", "-o", "pid=,stat=", "-p", ",".join(map(str, [me, *pids]))],
                           capture_output=True, timeout=READ_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unreadable(f"/bin/ps: {type(e).__name__}: {e}") from None
    rows = {}
    for line in r.stdout.decode("utf-8", "replace").split("\n"):
        f = line.split()
        if len(f) == 2 and f[0].isdigit():
            rows[int(f[0])] = f[1]
    if me not in rows:
        raise Unreadable(f"/bin/ps (exit {r.returncode}) did not list the controller")
    # macOS: a process is a zombie (Z) only once every thread of it has gone (a main thread's pthread_exit leaves it S)
    return {pid: BY_MARK for pid in pids if pid in rows and not rows[pid].startswith("Z")}


def _stat(path: str) -> list[bytes]:
    """The fields of a Linux /proc `stat` file after the command name (which may hold ')'): [0] the state, [1] the
    parent, [2] the group, [17] num_threads, [19] the start time."""
    stat = pathlib.Path(path).read_bytes()
    return stat[stat.rindex(b")") + 2:].split()


def _has_ended(f: list[bytes]) -> bool:
    """ONE reading of a pid's stat: its leader reads Z or X and its thread group counts one thread or none. A task that
    has not been released yet still counts, so a zombie leader with a live task reads 2 or more in the same read that
    reads it Z. A walk of /proc/<pid>/task (r2) read the tasks one at a time and missed a relay of threads — a task
    started after the listing, its predecessor read X or Z while it exited — in about 0.4 % of readings (lane B r2
    review, 2026-12-04)."""
    return f[0] in (b"Z", b"X") and int(f[17]) <= 1


def ended(pid: int) -> bool:
    """Linux: the process has ended (`_has_ended`): it holds nothing and cannot write. A leader that reads Z while
    another of its tasks lives (its main thread ended by the raw exit syscall) has NOT ended: it still writes. Read from
    /proc, never a signal. A stat that cannot be read is not an end (fail closed: a wrong "ended" would let a live
    process pass as gone)."""
    try:
        return _has_ended(_stat(f"/proc/{pid}/stat"))
    except (OSError, ValueError, IndexError):
        return False


def _linux_table() -> dict[int, Proc]:
    """/proc, read as process_range's table reads it, but a pid whose leader reads Z or X is skipped only when it has
    ended (`_has_ended`, on the line read here): a zombie leader with a live task stays, and so do its children's parent
    edges through it (process_range's table skips every Z, which hid both from the controller's subtree)."""
    out = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            f = _stat(f"{entry.path}/stat")
        except OSError:
            continue   # it went while the table was read
        if _has_ended(f):
            continue
        pid = int(entry.name)
        out[pid] = Proc(pid, int(f[1]), int(f[2]), float(f[19]))
    return out


def _ended() -> set[int]:
    """Linux, armed: the controller's children that have ended (`_has_ended`). An adopted process of the run that ends
    stays the controller's zombie until the controller exits (nothing of the controller reaps a process it adopted;
    its own subprocesses are reaped by their `wait`), so between two of these readings this set gains exactly what of
    its children ended. set() when not armed or not Linux. A /proc that cannot be read raises Unreadable."""
    if ARMED is None or not LINUX:
        return set()
    me, out = str(os.getpid()).encode(), set()
    try:
        for entry in os.scandir("/proc"):
            if entry.name.isdigit():
                try:
                    f = _stat(f"{entry.path}/stat")
                except OSError:
                    continue   # it went (was reaped) while /proc was read
                if f[1] == me and _has_ended(f):
                    out.add(int(entry.name))
    except Exception as e:   # noqa: BLE001 — any failure to read /proc is no reading
        raise Unreadable(f"/proc: {type(e).__name__}: {e}") from None
    return out


def strays() -> dict[int, str]:
    """{pid: why} for every live process of this run but the controller, read now. {} when not armed."""
    if ARMED is None:
        return {}
    me = os.getpid()
    if LINUX:
        try:
            table = _linux_table()   # an ended process is skipped there; a zombie leader with a live task is not
        except Exception as e:   # noqa: BLE001 — any failure to read the table is no reading
            raise Unreadable(f"/proc: {type(e).__name__}: {e}") from None
        if me not in table:
            raise Unreadable("/proc did not list the controller")
        return {pid: BY_TREE for pid in descendants(table, me)}
    sb = _sb()
    _self_check(sb)
    lp = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lp.proc_listallpids.restype, lp.proc_listallpids.argtypes = ctypes.c_int, [ctypes.c_void_p, ctypes.c_int]
    buf = (ctypes.c_int * _PID_SLOTS)()
    n = lp.proc_listallpids(buf, ctypes.sizeof(buf))
    if n <= 0 or n >= _PID_SLOTS:
        raise Unreadable("proc_listallpids failed or the listing was cut")
    a, b = _names(ARMED)
    found = []
    for pid in buf[:n]:
        if pid <= 0 or pid == me:
            continue
        ra, rb = _denies(sb, pid, a), _denies(sb, pid, b)
        if (ra, rb) == (1, 0):
            found.append(pid)
        elif -1 in (ra, rb) and pid_alive(pid):   # the existing read-only probe: no new signal site
            raise Unreadable(f"sandbox_check could not read live pid {pid}")
    return _live(found) if found else {}


def settle(name: str, grace_s: float = GRACE_S, poll_s: float = POLL_S, find=None, ended=None,
           known=()) -> list[int]:
    """Read the host until nothing of the run but the controller is alive — the pids seen and gone are returned, to be
    named, and the outcome is kept — or until `grace_s` has passed: RangeEscaped (the story is refused). A reading that
    finds nothing settles only if no child of the controller ended unseen since the last reading (`ended`, read after
    each reading; before the first, what the last settle read: `_ACCOUNTED`): one that did was a process of the run
    alive at no reading (Linux, a hand-off chain: X1b), so the host is read again; it is named with what went. `known`:
    pids already named (a session's escapees its release named, re-checked by the PL-7 grace): no unseen ones. macOS
    has no such reading: there a hand-off chain alive at no reading passes (X1b, an open P1 release blocker; see the
    module). A host that cannot be read refuses at once. Never signals.
    Call it only where no range of the run is open: a range's own members would be found."""
    global _ACCOUNTED
    find = strays if find is None else find
    ended = _ended if ended is None else ended
    seen: dict[int, str] = dict.fromkeys(known, "named by its range's release")
    unseen: set[int] = set()
    deadline = time.monotonic() + grace_s
    before = _ACCOUNTED
    try:
        while True:
            now = find()
            after = ended()
            seen.update(now)
            new = after - before - set(seen)
            unseen |= new
            before = _ACCOUNTED = after
            if not now and not new:
                return sorted(set(seen) | unseen)
            if time.monotonic() >= deadline:
                raise RangeEscaped(f"{name}: processes the run started are alive {grace_s:g}s after its ranges were "
                                   f"released, not signalled, identified by: {now}"
                                   + (f"; and {len(new)} more started and ended unseen since the reading before (a "
                                      f"hand-off chain): {sorted(new)[:10]}" if new else ""))
            time.sleep(poll_s)
    except Unreadable as e:
        raise RangeEscaped(f"{name}: the host could not be read ({e}): a process the run started cannot be "
                           f"ruled out") from None
