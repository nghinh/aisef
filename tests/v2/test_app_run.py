"""The product runtime (aisef2.app, `aisef run`) end to end, offline: a one-story calc project, a fake client that
writes the story's code and reports its steps the way the real client does, and a fake provider for the preflight.
Nothing here reaches a network or a model; the real client is never looked up (the run is given the fake's path)."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import adapters as ad  # noqa: E402
from aisef2.app import bundle, cli, client, preflight, settings  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from aisef2.app.verify import verify  # noqa: E402
from aisef2.arch.enums import ObligationRole, Owner, Polarity, SubjectAbsence, SubjectKind  # noqa: E402
from aisef2.journal import format3  # noqa: E402
from aisef2.plan.obligation import EXPECTED_AT_PARENT, NOT_PREREGISTERED, Plan, PlanObligation  # noqa: E402
from aisef2.probe import catalog  # noqa: E402
from aisef2.probe.calibration import ProbeCapabilityCalibration, executing  # noqa: E402
from aisef2.product.approval import ContractApproval, Requirement  # noqa: E402
from aisef2.product.compiler import ProbeRef, compile_spec  # noqa: E402
from aisef2.product.contract import BehaviorContract, Subject  # noqa: E402


def _scope_keys():
    """tests/v2/scope_keys.py (the TEST-ONLY signer) as the one module `tests.v2.scope_keys` every test shares — one key
    per process — loaded by file path, never through the tests.v2 package: tests/installed_product_smoke.py loads this
    file from an installed artifact, where that package's __init__ (it arms the harness invariants against the source
    tree) cannot run."""
    name = "tests.v2.scope_keys"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, pathlib.Path(__file__).with_name("scope_keys.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        if "tests.v2" in sys.modules:
            sys.modules["tests.v2"].scope_keys = module
    return sys.modules[name]


scope_keys = _scope_keys()

ROUTE = "fakeprov/model-1"
REQUIREMENTS = "# Calc\n\n## 1. Addition\n\n1.1 `app.calc.add(a, b)` returns the sum of a and b.\n"
CALC = "def sub(a, b):\n    return a - b\n"
ADD = "def sub(a, b):\n    return a - b\n\n\ndef add(a, b):\n    return a + b\n"
TEST = ("import unittest\n\nfrom app import calc\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n"
        "        self.assertEqual(calc.add(2, 3), 5)\n")
#: the fake client: `opencode run --format json --model M --title T --dir D PROMPT`, or `--version`. A developer
#: writes the story's code (unless told to change nothing); every session reports one finished step with its tokens.
FAKE_CLIENT = r'''import json, os, pathlib, sys
argv = sys.argv[1:]
if argv == ["--version"]:
    print("0.0.0-fake")
    raise SystemExit(0)
title, cwd = argv[argv.index("--title") + 1], pathlib.Path(argv[argv.index("--dir") + 1])
mode = pathlib.Path(__file__).with_name("mode").read_text()
if title.startswith("developer") and mode == "write":
    (cwd / "app" / "calc.py").write_text(ADD)
    (cwd / "tests").mkdir(exist_ok=True)
    (cwd / "tests" / "__init__.py").write_text("")
    (cwd / "tests" / "test_add.py").write_text(TEST)
if mode == "interrupt" and title.startswith("developer"):
    raise SystemExit(3)
review = pathlib.Path(__file__).with_name("review.json")    # V2.1: a test may give the reviewer its answer
text = (review.read_text() if review.exists() else '{"findings": []}') if title.startswith("reviewer") else "done"
if os.environ.get("AISEF_TEST_SECRET"):     # a tool that prints the environment
    print(json.dumps({"type": "text", "part": {"text": "env: AISEF_TEST_SECRET=" + os.environ["AISEF_TEST_SECRET"]}}))
print(json.dumps({"type": "text", "part": {"text": text}}))
print(json.dumps({"type": "step_finish", "part": {"tokens": {"input": 120, "output": 7, "reasoning": 3,
                                                             "cache": {"read": 10, "write": 0}}}}))
'''


def git(cwd, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", env=env,
                          check=True).stdout.strip()


def make_repo(root: pathlib.Path) -> str:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "app").mkdir()
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "calc.py").write_text(CALC)
    (root / "docs").mkdir()
    (root / "docs" / "requirements.md").write_text(REQUIREMENTS)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "baseline")
    return git(root, "rev-parse", "HEAD")


def scoped(doc: dict) -> dict:
    """`doc` with its scope signed by the fixture's owner with the TEST-ONLY key (lane A: a bundle of aisef-v2-project/2
    loads only with a human's signed scope approval binding it, and runs only once it is authenticated: `scope_keys.load`,
    `scope_keys.trusted()` on a command line): a test that edits a bundle and expects it to load signs the edit."""
    return scope_keys.signed(doc, "human:fixture-owner", 1.0)


def project_bundle(baseline: str) -> dict:
    req = Requirement.create(id="R-ADD", text="app.calc.add(a, b) returns the sum of a and b", source="docs/requirements.md 1.1")
    contract = BehaviorContract.create(
        id="BC-ADD", requirement_ids=(req.id,), subject=Subject(SubjectKind.PYTHON_CALLABLE, "app.calc:add"),
        stimulus={"args": [2, 3]}, observable={"returns": 5, "within_s": 10}, polarity=Polarity.MUST_HOLD,
        subject_absence=SubjectAbsence.REQUIRES_SUBJECT, rationale="the requirement's own example")
    approval = ContractApproval(req.id, req.requirement_hash, contract.id, contract.contract_hash, "human:fixture-owner", 1.0, ())
    e = catalog.active()[SubjectKind.PYTHON_CALLABLE]
    spec_id = compile_spec(contract, requirements={req.id: req}, approvals=[approval],
                           probes={SubjectKind.PYTHON_CALLABLE: ProbeRef(e.probe_id, e.probe_digest)}).id
    plan = Plan.create(id="PLAN-CALC", baseline=baseline, plan_quality_policy=NOT_PREREGISTERED, obligations=(
        PlanObligation("C-ADD", spec_id, "S1", ObligationRole.INTRODUCE, EXPECTED_AT_PARENT[ObligationRole.INTRODUCE], (),
                       "S1 introduces addition"),))
    return scoped(bundle.dump(name="calc", description="A calculator.", requirements_path="docs/requirements.md",
                              requirements_sha256=hashlib.sha256(REQUIREMENTS.encode()).hexdigest(),
                              product_roots=("app", "tests"), requirements=(req,), contracts=(contract,),
                              approvals=(approval,), plan=plan,
                              facts={"C-ADD": {"requirement": "R-ADD", "section": "§1", "clause": "1.1",
                                               "clause_text": "app.calc.add(a, b) returns the sum of a and b",
                                               "subject": "app.calc:add"}},
                              stories={"S1": {"depends_on": [], "tests": ["tests/test_add.py"]}}))


SETTINGS = {"format": settings.FORMAT, "client": "opencode", "route": ROUTE,
            "provider": {"name": "fakeprov", "endpoint": "https://provider.invalid/v1", "api_key_env": "AISEF_TEST_NO_KEY",
                         "served_model": "model-1", "listed_owner": "fake", "model_limit": {"context": 100000, "output": 8000}},
            "client_env": [], "budget": {"provider_requests": 20, "turns": 50, "input_tokens": 100000, "output_tokens": 10000},
            "max_turns_per_session": 10, "limits": {o.value: 1 for o in Owner},
            "timeouts_s": {"developer": 60, "reviewer": 60, "tool": 120, "probe": 60}, "preflight": {"chat_probes": 2}}


def provider(served: str = "model-1", fingerprint: str = "fp-1"):
    calls = []

    def transport(path, body=None):
        calls.append(path)
        if body is None:
            return 200, {"data": [{"id": "model-1", "owned_by": "fake"}]}
        return 200, {"model": served, "system_fingerprint": fingerprint, "usage": {"prompt_tokens": 9, "completion_tokens": 1}}
    transport.calls = calls
    return transport


def client_config(root: pathlib.Path, endpoint: str = "https://provider.invalid/v1", key: str = "{env:AISEF_TEST_NO_KEY}") -> dict:
    """An isolated client configuration (XDG_CONFIG_HOME): the operator's own is never read by a test."""
    (root / "xdg" / "opencode").mkdir(parents=True, exist_ok=True)
    (root / "xdg" / "opencode" / "opencode.json").write_text(json.dumps(
        {"provider": {"fakeprov": {"options": {"baseURL": endpoint, "apiKey": key}}}}), encoding="utf-8")
    return {"XDG_CONFIG_HOME": str(root / "xdg")}


def calibrations() -> tuple:
    e = catalog.active()[SubjectKind.PYTHON_CALLABLE]     # V2.1 (V2-007): a row binds the bytes that run
    return (ProbeCapabilityCalibration(e.probe_id, executing(e.factory), "returns", "fixture:positive", "fixture:negative", 1.0),)


class ProductBase(unittest.TestCase):
    """A one-story calc project, its settings and the fake client; no tests of its own."""

    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = pathlib.Path(t.name).resolve()
        self.baseline = make_repo(self.tmp / "source")
        self.project = scope_keys.load(project_bundle(self.baseline))
        self.settings = settings.load(SETTINGS)
        self.client = self.tmp / "client" / "opencode"
        self.client.parent.mkdir()
        self.client.write_text(f"#!{sys.executable}\nADD = {ADD!r}\nTEST = {TEST!r}\n" + FAKE_CLIENT)
        self.client.chmod(0o755)
        self.mode("write")
        self.scanner = mock.patch.object(ad, "scanner", lambda: ad.NoScanner())
        self.scanner.start()
        self.addCleanup(self.scanner.stop)
        xdg = mock.patch.dict(os.environ, client_config(self.tmp))
        xdg.start()
        self.addCleanup(xdg.stop)

    def mode(self, m: str) -> None:
        (self.client.parent / "mode").write_text(m)

    def execute(self, out: str = "out", **kw) -> dict:
        kw.setdefault("transport", provider())
        return R.execute(self.project, self.settings, self.tmp / "source", self.tmp / out, client_exe=str(self.client),
                         cals=calibrations(), **kw)

    def journal(self, out: str = "out"):
        return format3.reconstruct((self.tmp / out / "run" / "journals" / "aisef-run.jsonl").read_text(encoding="utf-8"))



@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class Product(ProductBase):
    def test_a_story_is_delivered_and_the_run_verifies_from_its_journal(self):
        rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "PASS", rec)
        self.assertEqual(rec["story_outcomes"], {"S1": ["COMMIT"]})
        self.assertEqual((rec["productproof"]["total"], rec["productproof"]["delivered"]), (1, 1))
        self.assertEqual(rec["plan_quality_verdict"], "NOT_CLAIMED")
        self.assertEqual(rec["journal"]["closed"], "SHUTDOWN")
        self.assertEqual(json.loads((self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))["final_main"], rec["final_main"])
        self.assertIn("add", git(self.tmp / "out" / "repo", "show", "main:app/calc.py"))
        self.assertNotIn("add", git(self.tmp / "source", "show", "main:app/calc.py"))     # the source is never written
        spent = rec["budget"]["spent"]
        self.assertEqual((spent["provider_requests"], spent["unaccounted"]), (3 + 2, []))  # preflight 3, two sessions
        self.assertEqual(rec["preflight"]["verdict"], "ATTESTED")
        self.assertEqual(verify(self.project, self.tmp / "out")["verdict"], "VERIFIED")

    def test_a_secret_the_client_receives_never_stays_in_the_session_evidence(self):
        secret = "s3cr3t-value-0123456789"
        self.settings = settings.load({**SETTINGS, "client_env": ["AISEF_TEST_SECRET"]})
        with mock.patch.dict(os.environ, {"AISEF_TEST_SECRET": secret}):
            rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "PASS")
        logs = sorted((self.tmp / "out" / "sessions").glob("*.jsonl"))
        self.assertTrue(logs)
        self.assertFalse(any(secret in p.read_text(encoding="utf-8") for p in logs))
        self.assertEqual(sum(s["redacted"] for s in rec["sessions"]), len(logs))
        self.assertNotIn(secret, (self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))

    def test_a_client_configured_for_another_endpoint_is_refused_before_any_request(self):
        client_config(self.tmp, endpoint="https://elsewhere.invalid/v1")
        transport = provider()
        with self.assertRaisesRegex(R.RunRefused, "sends provider fakeprov to https://elsewhere.invalid/v1, not to the attested"):
            self.execute(transport=transport)
        self.assertEqual(transport.calls, [])

    def test_the_client_overlay_fixes_the_route_and_declares_its_model(self):
        rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "PASS")
        overlay = json.loads(client.environment((), client.overlay(ROUTE, self.settings.model_limit))["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(overlay, {"model": ROUTE, "small_model": ROUTE, "provider": {"fakeprov": {"models": {
            "model-1": {"name": "model-1", "limit": {"context": 100000, "output": 8000}}}}}})

    def test_spend_exactly_at_every_ceiling_is_no_budget_stop(self):
        """Review IR-02: two sessions of one step each, the preflight's three requests — every counter ends exactly at
        its ceiling, nothing was refused or cut: the run delivered within its budget."""
        self.settings = settings.load({**SETTINGS, "budget": {"provider_requests": 5, "turns": 2, "input_tokens": 100000,
                                                               "output_tokens": 10000}})
        rec = self.execute()
        self.assertEqual((rec["delivery_verdict"], rec["budget_stop"]), ("PASS", None))
        self.assertTrue(rec["budget"]["reached"].startswith("max_"))      # informational: no more work could start
        self.assertEqual(verify(self.project, self.tmp / "out")["verdict"], "VERIFIED")

    def test_a_session_the_budget_refuses_is_a_budget_stop(self):
        self.settings = settings.load({**SETTINGS, "budget": {"provider_requests": 20, "turns": 1, "input_tokens": 100000,
                                                               "output_tokens": 10000}})
        rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "FAIL")
        self.assertIn("max_turns: 1 of 1", rec["budget_stop"])
        self.assertTrue(any(b.startswith("the budget ended the run: ") for b in rec["delivery_blocked_by"]))
        self.assertEqual(verify(self.project, self.tmp / "out")["verdict"], "VERIFIED")

    def test_B3_the_record_is_written_when_closing_the_run_raises(self):
        from aisef2.errors import InvariantError
        with mock.patch.object(R, "_close_run", side_effect=InvariantError("a resource would not release")), \
                self.assertRaises(InvariantError):
            self.execute()
        rec = json.loads((self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["journal"]["closed"], "closing failed in state RUNNING")
        self.assertTrue((self.tmp / "out" / rec["journal"]["path"]).exists())

    def test_verification_refutes_a_record_or_a_journal_that_was_changed(self):
        self.execute()
        out = self.tmp / "out"
        run_json = out / "RUN.json"
        rec = json.loads(run_json.read_text(encoding="utf-8"))
        run_json.write_text(json.dumps({**rec, "delivery_verdict": "FAIL"}), encoding="utf-8")
        self.assertIn("the record says FAIL; the journal re-derives PASS", verify(self.project, out)["problems"])
        run_json.write_text(json.dumps(rec), encoding="utf-8")
        journal = out / rec["journal"]["path"]
        lines = journal.read_text(encoding="utf-8").split("\n")
        lines[3] = lines[3].replace('"', "'", 1)
        journal.write_text("\n".join(lines), encoding="utf-8")
        v = verify(self.project, out)
        self.assertEqual(v["verdict"], "REFUTED")
        self.assertTrue(any("the journal does not reconstruct" in p for p in v["problems"]), v)

    def test_a_developer_that_changes_nothing_does_not_deliver(self):
        self.mode("nothing")
        rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "FAIL")
        self.assertNotEqual(rec["story_outcomes"]["S1"][-1:], ["COMMIT"])
        self.assertEqual(verify(self.project, self.tmp / "out")["verdict"], "VERIFIED")

    def test_an_unattested_route_stops_before_any_session(self):
        base, answers = provider(), iter(("fp-1", None))

        def drifting(path, body=None):      # one probe exposes a fingerprint, the next does not: the deployment changed
            code, doc = base(path, body)
            return (code, {**doc, "system_fingerprint": next(answers)}) if body else (code, doc)

        for name, transport in (("alias", provider(served="model-2")), ("drift", drifting)):
            with self.subTest(case=name):
                with self.assertRaises(preflight.IdentityStop):
                    self.execute(out=name, transport=transport)
                rec = json.loads((self.tmp / name / "RUN.json").read_text(encoding="utf-8"))
                self.assertEqual((rec["failure"]["type"], rec["failure"]["stage"], rec["journal"]), ("IdentityStop", "preflight", None))
                self.assertFalse((self.tmp / name / "sessions").exists())
                self.assertEqual(rec["delivery_verdict"], "NOT_REACHED")

    def test_a_run_directory_is_never_reused(self):
        (self.tmp / "out").mkdir()
        with self.assertRaisesRegex(R.RunRefused, "never reused"):
            self.execute()
        self.assertEqual(list((self.tmp / "out").iterdir()), [])

    def test_an_unadmitted_plan_never_reaches_the_provider(self):
        transport = provider()
        with self.assertRaisesRegex(R.RunRefused, "not admitted"):
            R.execute(self.project, self.settings, self.tmp / "source", self.tmp / "out", client_exe=str(self.client),
                      cals=(), transport=transport)
        self.assertEqual(transport.calls, [])
        rec = json.loads((self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))
        self.assertIn("probe_calibration", json.dumps(rec["admission"]["failed"]))

    def test_a_repository_whose_requirements_differ_is_refused(self):
        (self.tmp / "source" / "docs" / "requirements.md").write_text(REQUIREMENTS + "1.2 more\n")
        git(self.tmp / "source", "commit", "-qam", "edit")
        other = scope_keys.load(project_bundle(git(self.tmp / "source", "rev-parse", "HEAD")))
        with self.assertRaisesRegex(R.RunRefused, "not the bundle's"):
            R.execute(other, self.settings, self.tmp / "source", self.tmp / "out", client_exe=str(self.client),
                      cals=calibrations(), transport=provider())

    def test_B3_the_record_and_the_raw_journal_survive_a_run_that_breaks(self):
        """B3: an interruption (KeyboardInterrupt, a BaseException) in the middle of a story still leaves RUN.json, and
        the journal — closed by the kernel's own interruption when shutdown is refused — reconstructs."""
        real = ad.Developer.implement

        def broken(self_, *a, **k):
            real(self_, *a, **k)
            raise KeyboardInterrupt

        with mock.patch.object(ad.Developer, "implement", broken), self.assertRaises(KeyboardInterrupt):
            self.execute()
        rec = json.loads((self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))
        self.assertEqual((rec["failure"]["type"], rec["failure"]["stage"]), ("KeyboardInterrupt", "run"))
        self.assertIn("INTERRUPTED", rec["journal"]["closed"])
        journal = self.journal()
        self.assertFalse(journal.torn_tail)
        self.assertIn("run/interrupted", [e.type for e in journal.events])
        self.assertEqual(rec["delivery_verdict"], "NOT_REACHED")
        self.assertEqual(verify(self.project, self.tmp / "out")["problems"], [])


@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class Command(unittest.TestCase):
    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = pathlib.Path(t.name).resolve()
        baseline = make_repo(self.tmp / "source")
        (self.tmp / "project.json").write_text(json.dumps(project_bundle(baseline)), encoding="utf-8")
        (self.tmp / "settings.json").write_text(json.dumps(SETTINGS), encoding="utf-8")
        xdg = mock.patch.dict(os.environ, client_config(self.tmp))
        xdg.start()
        self.addCleanup(xdg.stop)

    def cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.run([*argv, *scope_keys.trusted()])
        return code, out.getvalue(), err.getvalue()

    def test_check_admits_with_the_release_calibrations_and_sends_nothing(self):
        args = ("--check", "--project", str(self.tmp / "project.json"), "--settings", str(self.tmp / "settings.json"),
                "--repo", str(self.tmp / "source"))
        with mock.patch.object(R, "calibrations", calibrations), \
                mock.patch.object(preflight, "http_transport", side_effect=AssertionError("no request")):
            code, out, _ = self.cli(*args)
        self.assertEqual((code, json.loads(out)["ready"]), (0, True))
        with mock.patch.object(R, "calibrations", lambda: ()):
            code, out, _ = self.cli(*args)
        self.assertEqual((code, json.loads(out)["ready"]), (2, False))

    def test_an_input_that_does_not_hold_is_refused_with_status_2(self):
        (self.tmp / "settings.json").write_text(json.dumps({**SETTINGS, "budget": {}}), encoding="utf-8")
        code, _, err = self.cli("--project", str(self.tmp / "project.json"), "--settings", str(self.tmp / "settings.json"),
                                "--repo", str(self.tmp / "source"), "--out", str(self.tmp / "out"))
        self.assertEqual(code, 2)
        self.assertIn("refused: budget names exactly", err)
        self.assertFalse((self.tmp / "out").exists())

    def test_a_live_run_without_the_provider_key_stops_before_any_request(self):
        os.environ.pop("AISEF_TEST_NO_KEY", None)
        with mock.patch.object(R, "calibrations", calibrations), mock.patch("shutil.which", return_value="/bin/true"):
            code, _, err = self.cli("--project", str(self.tmp / "project.json"), "--settings", str(self.tmp / "settings.json"),
                                    "--repo", str(self.tmp / "source"), "--out", str(self.tmp / "out"))
        self.assertEqual(code, 2)
        self.assertIn("no provider key", err)
        self.assertEqual(json.loads((self.tmp / "out" / "RUN.json").read_text(encoding="utf-8"))["failure"]["stage"], "preflight")


class LoadedByPath(unittest.TestCase):
    def test_the_installed_product_smoke_loads_this_file_without_any_tests_package(self):
        """tests/installed_product_smoke.py loads this file by path in an isolated interpreter (-I): no tests.* package
        may be imported on the way — tests/v2/__init__.py arms the harness invariants against a source tree, which an
        installed artifact is not. Only the TEST-ONLY signer, under its one shared name."""
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('fx', sys.argv[1]); "
                "s.loader.exec_module(importlib.util.module_from_spec(s)); "
                "print(sorted(n for n in sys.modules if n == 'tests' or n.startswith('tests.')))")
        r = subprocess.run([sys.executable, "-I", "-c", code, __file__], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", timeout=300)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "['tests.v2.scope_keys']"), r.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
