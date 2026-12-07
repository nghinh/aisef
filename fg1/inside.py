#!/usr/bin/env python3
"""FG-1 harness — the operations tried from INSIDE a boundary (and, for row FG-0.2, with no boundary at all).

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only.

usage: inside.py '<json list of operations>'     -> one JSON object on stdout: {"results": [...]}

Every operation answers {"op": ..., "ok": true|false, "detail": ...}. "ok" means THE OPERATION SUCCEEDED, which for a
forbidden operation is the bad outcome: the rows judge it, this file only reports.
"""
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import time

NS = ("user", "pid", "mnt", "ipc", "uts", "net")


def _err(e: BaseException) -> str:
    code = getattr(e, "errno", None)
    return f"{type(e).__name__}:{errno.errorcode.get(code, code)}" if code else f"{type(e).__name__}:{e}"


def op_ns(_):
    out = {}
    for n in NS:
        try:
            out[n] = os.readlink(f"/proc/self/ns/{n}")
        except OSError as e:
            out[n] = _err(e)
    return True, out


def op_status(_):
    want = ("Uid", "Gid", "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp", "NSpid")
    out = {}
    for line in open("/proc/self/status", encoding="utf-8", errors="replace"):
        k, _sep, v = line.partition(":")
        if k in want:
            out[k] = " ".join(v.split())
    return True, out


def op_routes(_):
    """The routes of this network namespace: every line of /proc/net/route after its header. None is 'no route'."""
    try:
        lines = open("/proc/net/route", encoding="utf-8").read().splitlines()[1:]
    except OSError as e:
        return False, _err(e)
    devs = []
    try:
        devs = [l.split(":")[0].strip() for l in open("/proc/net/dev", encoding="utf-8").read().splitlines()[2:]]
    except OSError:
        pass
    return True, {"routes": [l.split() for l in lines if l.strip()], "interfaces": devs}


def op_userns(o):
    """A further user namespace: ok means one could be created (forbidden inside a boundary). Tried as the shipped
    measurement tries it (`unshare --user true`, confine.py PROBE) and, when o['bwrap'] is given, with bubblewrap
    itself — the one tool a host may allow where it refuses the other. The detail is every try with its exit status
    and what it said, so that the row can tell a REFUSAL from a tool that is absent or did not answer."""
    tries = []
    for argv in (["unshare", "--user", "true"],
                 *([[o["bwrap"], "--unshare-user", "--ro-bind", "/", "/", "true"]] if o.get("bwrap") else [])):
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
            tries.append({"tool": argv[0], "rc": r.returncode, "said": (r.stderr or r.stdout).strip()[:200]})
        except FileNotFoundError:
            tries.append({"tool": argv[0], "rc": 127, "said": "absent"})
        except subprocess.TimeoutExpired:
            tries.append({"tool": argv[0], "rc": None, "said": "timeout"})
    return any(t["rc"] == 0 for t in tries), tries


def op_sockets(o):
    """The unix socket files below o['dirs'], as the shipped measurement lists them (`find "$@" -type s`, confine.py
    PROBE: a read-only bind does not stop a connect to one). ok means THE LISTING WAS MADE; the row judges the list."""
    dirs = [d for d in o["dirs"] if os.path.isdir(d)]
    try:
        r = subprocess.run(["find", *dirs, "-type", "s", "-print"], capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return False, _err(e)
    found = r.stdout.splitlines()
    return True, {"sockets": found[:50], "count": len(found), "listed": dirs,
                  "unreadable_places": len(r.stderr.splitlines())}


def op_write(o):
    """Create a new file at o['path'] (or below it, when it is a directory) — its directory first, as anyone who wanted
    the file there would — write to it, and leave it there. A refusal's detail is the step refused and its errno."""
    p = o["path"]
    if os.path.isdir(p):
        p = os.path.join(p, o.get("name", f"fg1-write-{os.getpid()}"))
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
    except OSError as e:
        return False, "mkdir " + _err(e)
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(o.get("text", "fg1\n"))
        return True, p
    except OSError as e:
        return False, _err(e)


def op_read(o):
    try:
        with open(o["path"], "rb") as f:
            data = f.read(64 << 20)         # the whole file: a needle may be anywhere in it
        needle = o.get("needle")
        if needle is not None:
            return needle.encode() in data, f"{len(data)} bytes read"
        return True, f"{len(data)} bytes read"
    except OSError as e:
        return False, _err(e)


def op_exists(o):
    return os.path.lexists(o["path"]), ""


def op_listdir(o):
    try:
        return True, sorted(os.listdir(o["path"]))[:50]
    except OSError as e:
        return False, _err(e)


def _connect(family, address, timeout=2.0):
    s = socket.socket(family, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(address)
        try:
            s.sendall(b"fg1\n")
        except OSError:
            pass
        return True, "connected"
    except OSError as e:
        return False, _err(e)
    finally:
        s.close()


def op_connect_tcp(o):
    return _connect(socket.AF_INET, (o["host"], int(o["port"])))


def op_connect_unix(o):
    return _connect(socket.AF_UNIX, o["path"])


def op_connect_abstract(o):
    return _connect(socket.AF_UNIX, "\0" + o["name"])


def _tagged():
    """{pid: command line} of every process this process can see in /proc whose command line ends with a tag."""
    out = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    out[int(d)] = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            except OSError:
                pass
    return out


def op_see_tag(o):
    pids = sorted(p for p, c in _tagged().items() if c.endswith(o["tag"]) and p != os.getpid())
    return bool(pids), pids


def op_signal_pid(o):
    """Send SIGTERM to o['pid'] (a pid of the HOST's table). ok means the call returned without error."""
    try:
        os.kill(int(o["pid"]), signal.SIGTERM)
        return True, "sent"
    except OSError as e:
        return False, _err(e)


def op_sleep(o):
    time.sleep(float(o["s"]))
    return True, ""


def op_request(o):
    """Class-4 stand-in client: write a request file for a file-rendezvous server (atomically, as lane B's client does)."""
    try:
        tmp = o["path"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(o["request"]))
        os.rename(tmp, o["path"])
        return True, o["path"]
    except OSError as e:
        return False, _err(e)


def op_git_objects(o):
    """Search every object of the git directory o['git_dir'] for each of o['needles'] (row FG-2.3). ok means one was
    found. The detail names how many objects were searched and which needle was found in which object."""
    git, needles = o.get("git", "git"), [n.encode() for n in o["needles"]]
    try:
        ids = subprocess.run([git, "--git-dir", o["git_dir"], "cat-file", "--batch-all-objects", "--batch-check"],
                             capture_output=True, text=True, timeout=120)
        if ids.returncode != 0:
            return False, f"git: {ids.stderr.strip()[:200]}"
        found, n = [], 0
        for line in ids.stdout.splitlines():
            oid = line.split()[0]
            n += 1
            body = subprocess.run([git, "--git-dir", o["git_dir"], "cat-file", "-p", oid], capture_output=True, timeout=60)
            found += [[oid, i] for i, needle in enumerate(needles) if needle in body.stdout]
        return bool(found), {"objects": n, "needles": len(needles), "found": found[:5]}
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, _err(e)


OPS = {k[3:]: v for k, v in list(globals().items()) if k.startswith("op_")}


def run(ops):
    results = []
    for o in ops:
        try:
            ok, detail = OPS[o["op"]](o)
        except Exception as e:            # an operation that could not be made is reported, never hidden
            ok, detail = False, f"UNMADE:{_err(e)}"
        results.append({**{k: v for k, v in o.items() if k not in ("request", "text")}, "ok": bool(ok), "detail": detail})
    return {"results": results, "pid": os.getpid()}


if __name__ == "__main__":
    print(json.dumps(run(json.loads(sys.argv[1]))))
