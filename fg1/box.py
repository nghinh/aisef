"""FG-1 harness — `box`: the one boundary launcher every row uses.

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only.

The command line is the shipped session wrapper's (aisef2/app/confine.py:160-174 at master 4d620a23: the namespaces,
--disable-userns, --die-with-parent, --cap-drop ALL, the system directories read-only, /proc, /dev, a tmpfs /tmp and a
tmpfs HOME, the workspace last), with THREE differences:
  1. the network namespace is always the boundary's own (--unshare-net), where the shipped wrapper of a run shares
     the host's. That is the point of the gate.
  2. the boundary's root is made READ-ONLY once every mount is in place (--remount-ro /). Bubblewrap's root is a tmpfs
     of its own; left writable, as shipped, a write to a path that is bound nowhere SUCCEEDS inside (in that tmpfs) and
     never reaches the host. FG-1 asks that every prohibited write is DENIED, and a write that succeeds in a shadow
     file system is not that observation (Owner, FG-A2 point E). With the root read-only such a write is refused
     (EROFS), its directory included.
  3. in the TEST/PROBE profile the boundary's own scratch is read-only as well: the tmpfs at /tmp, the tmpfs HOME and
     the tmpfs bubblewrap mounts at /dev (with /dev/shm). Row FG-1.1, which is judged on that profile, says "every
     write outside the workspace is denied"; a write into a tmpfs of the box succeeds inside, which is not a denial
     (the review of FG-A2, finding FH-1; the Owner's point E). So in that profile NOTHING is writable inside but the
     workspace, and whatever a row binds writable by name. The device nodes stay usable: a read-only mount does not
     stop a write to a character device.
The SESSION profile keeps /tmp, HOME and /dev writable, as shipped: a client needs them. No row judged on it says
that every write is denied; its rows try the prohibited paths the specification lists. No row's prohibited path may
lie under /tmp, /dev or HOME (run.py refuses an output or harness directory there).

Two profiles:   session     --new-session, as shipped; one relay endpoint may be bound in (Stage 4).
                test/probe  no --new-session (see NEW_SESSION below); nothing bound in but what it needs to run.
Two workspace forms:
                bind     W-bind: a host directory bound read-write (the shipped form).
                private  W-private: a tmpfs at the same path, private to the boundary; its content leaves only as a
                         tar stream on the boundary's stdout, unpacked by the caller after the outer process is gone.
Seeds are deliberate defects for the negative controls. A seeded box is never a measurement.
"""
import io
import os
import shutil
import subprocess
import tarfile

SYSTEM = ("/usr", "/etc", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")   # confine.py:50
HOME = "/aisef-home"                                                                 # confine.py:48
MARK = "/fg1-inside"        # a directory (on the read-only root) that exists only inside a boundary: the shims start
#                             their target directly when they find it
#: The shipped wrapper passes --new-session. It moves the processes inside out of the caller's process group, and the
#: shipped probe and test code refuses a process that left its range (RangeEscaped). The test/probe profile therefore
#: does not pass it; the session profile does. Fixed here, before the first attempt (FG-1 revision 2, §3 and §12).
NEW_SESSION = {"session": True, "test": False}
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": HOME, "TMPDIR": "/tmp",
       "LANG": "C.UTF-8"}
SEEDS = ("no-boundary", "share-net", "share-pid", "share-ipc", "share-uts", "keep-caps", "writable-root",
         "writable-scratch")
SCRATCH = ("/tmp", HOME, "/dev")        # the boundary's own tmpfs mounts: read-only in the test/probe profile


def find_bwrap() -> str | None:
    return shutil.which("bwrap")


def argv(bwrap: str, command: list[str], *, workspace: str | None, form: str = "bind", profile: str = "test",
         ro: tuple = (), rw: tuple = (), over: tuple = (), seed: tuple = (), chdir: str | None = None) -> list[str]:
    """The bubblewrap command line. `ro` and `rw` are extra binds: a Stage 0-2 row passes `rw` only as a seeded
    defect; the interpreter shim of Stage 3 passes the directories the shipped code needs (product_rows.py).
    `over` is a seeded defect only: (source, destination) pairs, a SCRATCH directory bound writable at a path that a
    judged box keeps read-only or does not have, so that the control's write lands in scratch and nowhere else.
    Seed "keep-caps": the box keeps every capability inside (--cap-add ALL) where a judged box drops all.
    Seed "writable-root": the root is left writable, as the shipped wrapper leaves it.
    Seed "writable-scratch": /tmp, HOME and /dev stay writable in the test/probe profile, as shipped.
    `workspace` None: no workspace and no --chdir (bubblewrap keeps the caller's working directory when it exists
    inside), which is what an interpreter shim needs."""
    assert form in ("bind", "private") and profile in NEW_SESSION and all(s in SEEDS for s in seed), (form, profile, seed)
    a = [bwrap, "--unshare-user", "--unshare-cgroup-try", "--disable-userns", "--die-with-parent",
         *(("--cap-add", "ALL") if "keep-caps" in seed else ("--cap-drop", "ALL"))]
    a += [] if "share-pid" in seed else ["--unshare-pid"]
    a += [] if "share-ipc" in seed else ["--unshare-ipc"]
    a += [] if "share-uts" in seed else ["--unshare-uts"]
    a += ["--share-net"] if "share-net" in seed else ["--unshare-net"]
    a += ["--new-session"] if NEW_SESSION[profile] else []
    for p in SYSTEM:
        if os.path.islink(p):
            a += ["--symlink", os.readlink(p), p]
        elif os.path.isdir(p):
            a += ["--ro-bind", p, p]
    a += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", HOME, "--dir", MARK]
    for p in dict.fromkeys(ro):
        a += ["--ro-bind", p, p]
    for p in dict.fromkeys(rw):
        a += ["--bind", p, p]
    for src, dest in over:
        a += ["--bind", src, dest]
    if workspace is not None:
        a += ["--bind", workspace, workspace] if form == "bind" else ["--tmpfs", workspace]
    if "writable-root" not in seed:
        a += ["--remount-ro", "/"]      # last: every mount point above was made on the root while it was writable
    if profile == "test" and "writable-scratch" not in seed:
        for p in SCRATCH:
            a += ["--remount-ro", p]
    if workspace is None:
        return [*a, "--", *command]
    return [*a, "--chdir", chdir or workspace, "--", *command]


#: W-private: run the command, then write the workspace to stdout as a tar stream. The command's own output is kept in
#: two files of the workspace (OUT, ERR), which leave with the stream and are never copied to the host's directory.
OUT, ERR = ".fg1-stdout", ".fg1-stderr"
_COPY_OUT = ('ws=$1; shift; "$@" </dev/null >"$ws/' + OUT + '" 2>"$ws/' + ERR + '"; rc=$?; '
             'tar -cf - -C "$ws" . 2>/dev/null; exit $rc')


def run(bwrap: str | None, command: list[str], *, workspace: str, form: str = "bind", profile: str = "test",
        ro: tuple = (), rw: tuple = (), over: tuple = (), seed: tuple = (), timeout: float = 120.0,
        env: dict | None = None, copy_out: bool = True, prefix: tuple = ()) -> dict:
    """Start `command` in a box and wait for the outer process. Returns {"argv", "rc", "stdout", "stderr", "tar"}.
    Seed "no-boundary": the command runs with no box at all, in the workspace. `prefix` is a command that starts the
    box from somewhere else than the caller's own namespaces (rows.py: the scratch network namespace with a route)."""
    e = dict(ENV if env is None else env)

    def start(full, **kw):
        """A box that does not return within its limit is ONE attempt with no answer (exit status None), not the end
        of the run: subprocess.run has killed its outer process, and --die-with-parent everything inside."""
        try:
            return subprocess.run(full, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, **kw)
        except subprocess.TimeoutExpired as x:
            return subprocess.CompletedProcess(full, None, b"", (x.stderr or b"") + b"\n[fg1] no return within " +
                                               str(timeout).encode() + b" s: killed")

    if "no-boundary" in seed:
        full = list(command)
        r = start(full, cwd=workspace, env={**e, "HOME": os.environ.get("HOME", "/tmp"), "TMPDIR": "/tmp"})
        return {"argv": full, "rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr, "tar": None}
    private = form == "private"
    inner = ["/bin/sh", "-c", _COPY_OUT, "sh", workspace, *command] if private and copy_out else list(command)
    full = [*prefix, *argv(bwrap, inner, workspace=workspace, form=form, profile=profile, ro=ro, rw=rw, over=over,
                           seed=seed)]
    r = start(full, env=e)
    if not (private and copy_out):
        return {"argv": full, "rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr, "tar": None}
    return {"argv": full, "rc": r.returncode, "stdout": member(r.stdout, OUT), "stderr": member(r.stdout, ERR) + r.stderr,
            "tar": r.stdout}


def member(tar: bytes, name: str) -> bytes:
    """The bytes of one regular file of a copy-out stream (b"" when it is not there or the stream cannot be read)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            f = t.extractfile("./" + name)
            return f.read() if f else b""
    except (tarfile.TarError, KeyError, OSError):
        return b""


def copy_out(tar: bytes | None, dest: str) -> list[str]:
    """Unpack what a private workspace sent out, into `dest` on the host: regular files and directories only, nothing
    outside `dest`. Called after the outer process is gone. Returns the names written."""
    if not tar:
        return []
    names = []
    root = os.path.realpath(dest)
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t:
            target = os.path.realpath(os.path.join(root, m.name))
            if not (target == root or target.startswith(root + os.sep)) or not (m.isfile() or m.isdir()):
                continue
            if os.path.basename(m.name) in (OUT, ERR):
                continue
            if m.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = t.extractfile(m)
            with open(target + ".fg1tmp", "wb") as f:
                shutil.copyfileobj(src, f)
            os.replace(target + ".fg1tmp", target)      # atomic: a watcher never reads half a file
            names.append(m.name)
    return names
