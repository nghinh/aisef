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
"""

import http.server
import json
import os
import pathlib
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


if __name__ == "__main__":
    unittest.main()
