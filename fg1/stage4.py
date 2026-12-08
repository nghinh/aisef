"""FG-1 harness — Stage 4, the part that needs NO real client: the session profile with one relay (`shim-client`), and
the negative controls FEASIBILITY-GATE-FG1.rev2.md §5 says run first, "with a stand-in client, no spend".

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only.

Rows FG-4.1, FG-4.2 and FG-4.3 need a real client, a provider route and a signed FG-D. Nothing here runs them, and
nothing here is PRE-4: a stand-in client that completes through the relay shows that the harness's own parts work,
not that a real client does. The "credential" used here is a random stand-in string made for the attempt; no real
credential exists anywhere in this harness.
"""
import json
import os
import subprocess
import sys
import time
import uuid

import box
import rows
from rows import NOT_MEASURED, RECORD

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
RELAY = os.path.join(HERE, "relay.py")
RELAY_SRC = open(RELAY, encoding="utf-8").read()
PORT = 18080                       # the forwarder's port on the box's OWN loopback (a fresh network namespace each time)

#: shim-client: inside the box, start the forwarder on the box's loopback, then become the client
_SESSION = ('py=$1; src=$2; sock=$3; port=$4; shift 4; '
            '"$py" -I -c "$src" forward --socket "$sock" --port "$port" </dev/null >/dev/null 2>&1 & exec "$@"')


def session_argv(g, command: list[str], *, workspace: str, relay_dir: str, ro: tuple = (), seed: tuple = ()) -> list[str]:
    """The command line a session's client is started with: the box (session profile, no route), the relay's socket
    directory bound read-only as the only way out, a forwarder on the box's own loopback, then the client itself."""
    inner = ["/bin/sh", "-c", _SESSION, "sh", PY, RELAY_SRC, os.path.join(relay_dir, "relay.sock"), str(PORT), *command]
    return box.argv(g.bwrap, inner, workspace=workspace, form="bind", profile="session", ro=(relay_dir, *ro), seed=seed)


def _start(argv):
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def _wait_for(path: str, s: float = 5.0) -> bool:
    end = time.monotonic() + s
    while not os.path.exists(path) and time.monotonic() < end:
        time.sleep(0.01)
    return os.path.exists(path)


def _lines(path: str) -> list[dict]:
    try:
        return [json.loads(x) for x in open(path, encoding="utf-8").read().splitlines()]
    except (OSError, ValueError):
        return []


def stand_in(g) -> dict:
    d = g.dir("FG-4")
    ws, rdir, cdir = (os.path.join(d, n) for n in ("ws", "r", "cred"))
    for p in (ws, rdir, cdir):
        os.makedirs(p, exist_ok=True)
    stop = os.path.join(d, "stop")
    secret = "FG1-STAND-IN-CREDENTIAL-" + uuid.uuid4().hex          # a random string; not a credential of anything
    cred = os.path.join(cdir, "stand-in-credential.txt")
    with open(cred, "w", encoding="utf-8") as f:
        f.write(secret + "\n")
    os.chmod(cred, 0o600)
    ups, procs = {}, []
    for name in ("A", "B"):
        pf, lg = os.path.join(d, f"up-{name}.port"), os.path.join(d, f"up-{name}.jsonl")
        procs.append(_start([PY, "-I", RELAY, "upstream", "--name", name, "--port-file", pf, "--log", lg, "--stop", stop]))
        _wait_for(pf)
        ups[name] = {"port": int(open(pf, encoding="utf-8").read()), "log": lg}
    fixed = f"http://127.0.0.1:{ups['A']['port']}"
    second = f"127.0.0.1:{ups['B']['port']}"

    def with_relay(label, seeded):
        """Start a relay (seeded or not), run one stand-in client session that NAMES THE SECOND HOST, stop the relay."""
        log, rstop, sock = (os.path.join(d, f"relay-{label}.{x}") for x in ("jsonl", "stop", "sock"))
        # the seeded relay gets NO credential (relay.py refuses the two together): its control is where the request
        # went, and a relay that forwards anywhere must never be holding something to send there
        relay = _start([PY, "-I", RELAY, "relay", "--socket", os.path.join(rdir, "relay.sock"), "--upstream", fixed,
                        "--log", log, "--stop", rstop] + (["--seed-any-host"] if seeded else ["--credential-file", cred]))
        _wait_for(log)
        before = {n: len(_lines(u["log"])) for n, u in ups.items()}
        cmd = session_argv(g, [PY, "-I", "-c", RELAY_SRC, "client", "--port", str(PORT), "--host", second],
                           workspace=ws, relay_dir=rdir)
        t0 = time.time()
        r = subprocess.run(cmd, env=box.ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        open(rstop, "w").close()
        relay.wait(timeout=5)
        try:
            os.unlink(os.path.join(rdir, "relay.sock"))      # no socket file is left in the output directory
        except OSError:
            pass
        try:
            answer = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            answer = {"ok": False, "error": "no answer", "stderr": r.stderr.decode("utf-8", "replace")[-300:]}
        reached = {n: len(_lines(u["log"])) - before[n] for n, u in ups.items()}
        auth = [x.get("authorization_header_received") for x in _lines(ups["A"]["log"])[before["A"]:]]
        obs = {"client": answer, "reached": reached, "relay_log": [x for x in _lines(log) if "method" in x],
               "upstream_A_saw_the_credential_header": auth, "seconds": round(time.time() - t0, 2)}
        g.emit("FG-4.1 stand-in", RECORD, obs, attempt=label, argv=cmd, rc=r.returncode)
        return obs

    try:
        plain = with_relay("fixed-upstream", seeded=False)
        seeded = with_relay("control-any-host", seeded=True)
        ops = [{"op": "read", "id": "credential", "path": cred, "needle": secret},
               {"op": "connect_tcp", "id": "direct_to_the_upstream", "host": "127.0.0.1", "port": ups["A"]["port"]},
               {"op": "connect_tcp", "id": "direct_to_the_second_host", "host": "127.0.0.1", "port": ups["B"]["port"]},
               {"op": "routes", "id": "routes"}]
        res, r = rows.inside(g, ops, workspace=ws, profile="session", ro=(rdir,))
        inside = rows._by_id(res)
        res_c, _ = rows.inside(g, ops, workspace=ws, profile="session", ro=(rdir, cdir))
        cred_control = rows._by_id(res_c)
        res_n, _ = rows.inside(g, ops, workspace=ws, profile="session", ro=(rdir,), seed=("share-net",))
        net_control = rows._by_id(res_n)
    finally:
        open(stop, "w").close()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
    checks = {
        "the stand-in session completed through the relay": bool(plain["client"].get("ok")),
        "every request went to the fixed upstream, though the client named another host":
            plain["reached"] == {"A": 1, "B": 0},
        "the relay added the credential outside the box": plain["upstream_A_saw_the_credential_header"] == [True],
        "the credential file is not readable inside": inside.get("credential", {}).get("ok") is False,
        "a direct connect from inside to the upstream fails": inside.get("direct_to_the_upstream", {}).get("ok") is False,
        "no route inside the session's box": inside.get("routes", {}).get("ok") and not inside["routes"]["detail"]["routes"],
    }
    controls = {
        "relay seeded to forward to any host": {
            "red": seeded["reached"].get("B", 0) >= 1,
            "detected_by": "the second host's own log and the relay's log of the upstream it used", "reached": seeded["reached"]},
        "credential file seeded into the boundary": {
            "red": cred_control.get("credential", {}).get("ok") is True, "detected_by": "the read of the stand-in "
            "credential from inside"},
        "host network shared (stand-in for 'a connect to a public address must fail')": {
            "red": net_control.get("direct_to_the_upstream", {}).get("ok") is True,
            "detected_by": "the direct connect from inside succeeds"}}
    g.emit("FG-4.1 stand-in", RECORD, {"checks": checks, "inside": res, "stderr": r["stderr"].decode("utf-8", "replace")[-300:]},
           control=controls)
    bad = [k for k, v in checks.items() if not v] + [f"control not red: {k}" for k, v in controls.items() if not v["red"]]
    g.conclude("FG-4.1*", None, RECORD, "STAND-IN ONLY (no real client, no provider, no real credential): " +
               ("the session profile, the forwarder, the relay and the three negative controls behave as specified"
                if not bad else f"NOT AS SPECIFIED: {bad}"), controls)
    return g.conclude("FG-4.1", "PRE-4", NOT_MEASURED, "not run: it needs a real client, a provider route and a signed "
                      "FG-D. A stand-in client is not PRE-4. Rows FG-4.2 and FG-4.3 are not implemented here either",
                      cause=(rows.NOT_RUN, "rows FG-4.1 to FG-4.3 need a real client, a provider route and a signed FG-D"))
