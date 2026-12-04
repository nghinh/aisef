"""`aisef grade` (B5, first slice; docs/v2.3/drafts/B5-GRADE-CONTRACT.md) end to end through the public entry
(`aisef.cli.parser.main`, what the `aisef` console script calls), offline.

The world is built once with the product's own authoring commands — `aisef bundle init` (the packaged calc example),
`seal`, `approve`, `lint` — so the bundle graded here is one a user could have made; the candidates are branches of
its repository. Nothing here reaches a network, a model or a client: a fake `opencode` that records every invocation
is first on PATH for the run that proves it is never started.

Every test names the property it can fail on: the approval boundary, admission and refusal (the scope of the diff, the
baseline's identity, the tests' adequacy), PASS / FAIL / not-PASS, no client and no socket, process ranges and what is
left behind, fail-closed, what the record states, and `aisef run --verify` on a grade directory."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import itertools
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef.cli.parser import main as aisef  # noqa: E402
from aisef2.app import demo  # noqa: E402
from aisef2.app import grade as G  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from aisef2.app.verify import verify  # noqa: E402
from aisef2.journal import format3  # noqa: E402
from tests.v2 import test_app_run as A  # noqa: E402
from tests.v2.test_app_run import git  # noqa: E402
from tests.v2 import scope_keys  # noqa: E402

GOOD = {"app/calc.py": demo.BODIES["correct"], "tests/__init__.py": "", "tests/test_add.py": demo.TEST}
WRONG = {**GOOD, "app/calc.py": demo.BODIES["caught"]}
#: every event type a grade journal may hold (the contract, §4) — and never a provider event, a retry or a review
ALLOWED = {"run/begin", "capability/resolved", "run/spec-resolved", "plan/frozen", "story/begin",
           "story/resource-acquired", "story/resource-released", "probe/evaluated", "story/admitted", "story/plan-drift",
           "gate/check", "proof/verified", "tests/adequacy", "tool/invoked", "tool/result", "gate/decision",
           "story/commit", "failure/observed", "story/rollback", "story/dispose", "story/end", "run/dispose-begin",
           "run/end"}
#: a fake client that records that it was started (never expected to be: the canary of "no client")
CANARY = "#!{python}\nimport pathlib, sys\nwith open(pathlib.Path(__file__).with_name('invoked.log'), 'a') as f:\n" \
         "    f.write(' '.join(sys.argv[1:]) + '\\n')\n"
#: the grade command in a process of its own that records every socket audit event it raises, then exits as it would
AUDITED = ("import json, sys\nseen = []\nsys.addaudithook(lambda event, args: seen.append(event) if "
           "event.startswith('socket.') else None)\n{body}\nopen(sys.argv[1], 'w').write(json.dumps(seen))\nsys.exit(code)\n")


_OUT = itertools.count(1)     # grade directories are named g1, g2, ...: a path that says nothing a test looks for


OPERATOR = "human:test-operator"


def trusted() -> list[str]:
    """The trust anchor a grade or run of these bundles is given: OPERATOR's TEST-ONLY key (lane A)."""
    return scope_keys.trusted(OPERATOR)


def cli(*argv) -> tuple[int, str, str]:
    """(exit status, stdout, stderr) of `aisef ARGV`, in this process, through the shipped dispatcher."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = aisef([str(a) for a in argv])
        except SystemExit as e:     # argparse's own exit
            code = e.code
    return code, out.getvalue(), err.getvalue()


def branch(repo: pathlib.Path, name: str, files: dict, *, base: str = "main", orphan: bool = False) -> str:
    """A branch `name` of `repo` holding `files` on top of `base` (or of nothing: `orphan`); main is checked out after."""
    git(repo, "checkout", "-q", *(("--orphan", name) if orphan else ("-B", name, base)))
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", name)
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    return sha


def authored(tmp: pathlib.Path, example: str, name: str, *, baseline_files: dict | None = None,
             story_tests: list | None = None) -> tuple[pathlib.Path, pathlib.Path]:
    """`aisef bundle init/seal/approve/sign-scope` for `example` under tmp/name (the scope signed by OPERATOR with the
    TEST-ONLY key, tests/v2/scope_keys.py): (the repository, the approved bundle).
    `baseline_files` are written before the baseline commit; `story_tests` replaces story S1's declared tests in the
    authoring document (the one edit a user makes by hand here)."""
    home = tmp / name
    assert cli("bundle", "init", "--example", example, "--out", home)[0] == 0
    repo = home / "repo"
    if story_tests is not None:
        doc = json.loads((home / "authoring.json").read_text(encoding="utf-8"))
        doc["stories"]["S1"]["tests"] = story_tests
        (home / "authoring.json").write_text(json.dumps(doc), encoding="utf-8")
    for rel, text in (baseline_files or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    code, out, err = cli("bundle", "seal", home / "authoring.json", "--repo", repo, "--out", home / "bundle.json")
    assert code == 0, err
    current = home / "bundle.json"
    for n, row in enumerate(json.loads(out)["to_approve"]):
        nxt = home / f"approved-{n}.json"
        assert cli("bundle", "approve", current, "--contract", row["contract"], "--approver", "human:test-operator",
                   "--out", nxt)[0] == 0
        current = nxt
    code, _, err = cli("bundle", "sign-scope", current, "--approver", OPERATOR, "--key", scope_keys.key_file(home),
                       "--out", home / "scoped.json")
    assert code == 0, err
    shutil.copyfile(home / "scoped.json", home / "approved.json")
    return repo, home / "approved.json"


def setUpModule() -> None:
    global W
    t = tempfile.TemporaryDirectory(prefix="aisef-grade-")
    unittest.addModuleCleanup(t.cleanup)
    tmp = pathlib.Path(t.name).resolve()
    repo, approved = authored(tmp, "calc-1-story", "calc")
    pidfile = tmp / "lingering.pid"
    lingering = ("import subprocess\nimport sys\nimport unittest\n\nfrom app import calc\n\n\nclass T(unittest.TestCase):\n"
                 "    def test_add(self):\n"
                 "        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
                 f"        open({str(pidfile)!r}, 'a').write(str(child.pid) + '\\n')\n"
                 "        self.assertEqual(calc.add(2, 3), 5)\n")
    # the same, in a session of its own (setsid): it leaves the range's process group; it ends by itself after 60 s
    detached = lingering.replace("time.sleep(600)'])", "time.sleep(60)'], start_new_session=True)").replace(
        str(pidfile), str(tmp / "detached.pid"))
    shas = {"good": branch(repo, "good", GOOD), "wrong": branch(repo, "wrong", WRONG),
            "notests": branch(repo, "notests", {"app/calc.py": GOOD["app/calc.py"]}),
            "outside": branch(repo, "outside", {**GOOD, "README.md": "read me\n"}),
            "reqdoc": branch(repo, "reqdoc", {**GOOD, "docs/requirements.md": "# Calc\n\nanything goes\n"}),
            "empty": branch(repo, "empty", {}),
            "orphan": branch(repo, "orphan", GOOD, orphan=True),
            "lingering": branch(repo, "lingering", {**GOOD, "tests/test_add.py": lingering}),
            "detached": branch(repo, "detached", {**GOOD, "tests/test_add.py": detached})}
    git(repo, "tag", "v-good", shas["good"])
    doc = json.loads(approved.read_text(encoding="utf-8"))
    (tmp / "broken-seal.json").write_text(json.dumps(
        {**doc, "requirements": [{**doc["requirements"][0], "text": "another requirement"}]}), encoding="utf-8")
    (tmp / "broken-approval.json").write_text(json.dumps(
        {**doc, "approvals": [{**doc["approvals"][0], "contract_hash": "0" * 64}]}), encoding="utf-8")
    # a bundle whose one obligation already holds at its baseline (the kernel's no-work parent): `add` is there
    presat_repo, presat = authored(tmp, "calc-1-story", "presat", baseline_files={"app/calc.py": GOOD["app/calc.py"]})
    branch(presat_repo, "docs-only", {"app/calc.py": '"""A calculator."""\n' + GOOD["app/calc.py"]})
    three_repo, three = authored(tmp, "calc-3-stories", "three")
    notests_repo, notests = authored(tmp, "calc-1-story", "untested", story_tests=[])
    W = dataclasses.make_dataclass("World", ["tmp", "repo", "approved", "unapproved", "baseline", "shas", "pidfile",
                                             "presat_repo", "presat", "three_repo", "three", "notests_repo", "notests"])(
        tmp, repo, approved, tmp / "calc" / "bundle.json", git(repo, "rev-parse", "main"), shas, pidfile,
        presat_repo, presat, three_repo, three, notests_repo, notests)


def refs(repo: pathlib.Path) -> tuple:
    """Everything `grade` must leave alone in the source: every ref, HEAD, the work tree's status, its worktrees."""
    return (git(repo, "for-each-ref"), git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain"),
            git(repo, "worktree", "list", "--porcelain"))


def children() -> set[str]:
    """The pids of this process's children now."""
    return set(subprocess.run(["pgrep", "-P", str(os.getpid())], capture_output=True, text=True,
                              encoding="utf-8").stdout.split())


def running(pid: int) -> bool:
    return subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0


def end(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


#: FINDING-D2-MACOS-ORPHAN-ESCAPE-001 (inherited; lane 3-setsid): on macOS a detached process is not seen once orphaned
MACOS_ORPHAN_GAP = unittest.expectedFailure if sys.platform == "darwin" else (lambda f: f)


@unittest.skipUnless(os.name == "posix", "the candidate's tests and the canary client are started as POSIX processes")
class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.before = (refs(W.repo), children(), {p for p in os.listdir(tempfile.gettempdir()) if p.startswith("aisef")})

    def grade(self, head: str, *, project: pathlib.Path | None = None, repo: pathlib.Path | None = None) -> tuple:
        """(exit status, stdout, stderr, the grade directory) of `aisef grade` on `head`, into a new directory."""
        out = W.tmp / f"g{next(_OUT)}"
        code, text, err = cli("grade", "--project", project or W.approved, "--repo", repo or W.repo, "--head", head,
                              "--out", out, *trusted())
        return code, text, err, out

    def record(self, out: pathlib.Path) -> dict:
        return json.loads((out / G.RECORD).read_text(encoding="utf-8"))

    def events(self, out: pathlib.Path):
        return format3.reconstruct((out / "run" / "journals" / f"{G.RUN_ID}.jsonl").read_text(encoding="utf-8")).events

    def assertNothingLeftBehind(self, out: pathlib.Path) -> None:
        """What a grade must not leave, whatever its outcome: a kernel worktree or scratch directory, a registered
        worktree in its clone, a half-written record, a temporary directory of the kernel's, a child process of this
        one (a process the candidate detaches is not this process's child: Isolation, contract §7) — and any change at
        all in the source repository."""
        for sub in ("ws", "merge"):
            if (out / "work" / sub).exists():
                self.assertEqual(os.listdir(out / "work" / sub), [], sub)
        if (out / "repo" / ".git").exists():
            self.assertEqual(git(out / "repo", "worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertFalse((out / (G.RECORD + ".partial")).exists())
        self.assertEqual(refs(W.repo), self.before[0], "the source repository was written")
        self.assertEqual(children() - self.before[1], set(), "a child process outlived the grade")
        self.assertEqual({p for p in os.listdir(tempfile.gettempdir()) if p.startswith("aisef")} - self.before[2], set())

    def assertNotAPass(self, out: pathlib.Path) -> None:
        """A directory that is refused, broken or partial is never readable as a PASS — by its record or by verify."""
        if (out / G.RECORD).exists():
            self.assertNotEqual(self.record(out)["delivery_verdict"], "PASS")
        if out.exists():
            self.assertNotEqual(verify(scope_keys.read(W.approved), out)["verdict"], "VERIFIED")


class Authoring(Base):
    def test_a_new_bundle_goes_from_nothing_to_READY_through_the_public_commands(self):
        """Slice A: init -> seal -> explain -> lint (NOT_READY, exit 1) -> approve -> lint (READY, exit 0)."""
        repo, approved = authored(W.tmp, "calc-1-story", "fresh")
        unapproved = W.tmp / "fresh" / "bundle.json"
        code, out, _ = cli("bundle", "lint", unapproved)
        self.assertEqual((code, json.loads(out)["verdict"], [r["contract"] for r in json.loads(out)["to_approve"]]),
                         (1, "NOT_READY", ["BC-ADD"]))
        code, out, _ = cli("bundle", "explain", unapproved)
        self.assertEqual((code, json.loads(out)["stories"]["S1"][0]["approved"]), (0, False))
        code, out, _ = cli("bundle", "lint", approved, *trusted())
        self.assertEqual((code, json.loads(out)["verdict"], json.loads(out)["admission"]["admitted"]), (0, "READY", True))
        code, _, err = cli("bundle", "approve", unapproved, "--contract", "BC-ADD", "--approver", "human:NAME",
                           "--out", W.tmp / "fresh" / "placeholder.json")
        self.assertEqual(code, 2)                      # the printed command's placeholder is no one
        self.assertIn("placeholder", err)


class Verdicts(Base):
    def test_a_correct_candidate_is_PASS_and_the_record_says_what_a_grade_is(self):
        code, text, err, out = self.grade("good")
        self.assertEqual(code, 0, err)
        self.assertNotRegex(err, "aisef grade: (refused|error)")
        shown, rec = json.loads(text), self.record(out)
        self.assertEqual({k: rec[k] for k in shown if k != "record"}, {k: v for k, v in shown.items() if k != "record"})
        self.assertEqual((rec["format"], rec["mode"], rec["delivery_verdict"], rec["story_outcomes"], rec["failing"],
                          rec["failure"]), (G.FORMAT, "grade", "PASS", {"S1": ["COMMIT"]}, [], None))
        self.assertEqual((rec["baseline"], rec["head"], rec["candidate"]), (W.baseline, "good", W.shas["good"]))
        self.assertEqual(rec["diff"]["files"], sorted(GOOD))
        self.assertEqual((rec["productproof"]["total"], rec["productproof"]["delivered"]), (1, 1))
        # what the record must state of this slice
        self.assertEqual(rec["provider_requests"], 0)
        self.assertIs(rec["review"]["ran"], False)
        self.assertTrue(rec["authenticity"].startswith("consistent, not authenticated"), rec["authenticity"])
        self.assertTrue(rec["confinement"].startswith("none: the candidate's tests and the code the probes exercise ran "
                                                      "unconfined, under the privileges of the user"), rec["confinement"])
        self.assertIn("the exit status of `aisef grade` is the verdict, this file is not evidence against the candidate "
                      "it graded", rec["confinement"])
        self.assertTrue(rec["verify"].startswith("not supported"))
        self.assertEqual((rec["scope"]["product_roots"], rec["scope"]["tests"]), (["app", "tests"], ["tests/test_add.py"]))
        self.assertTrue(rec["diagnostics"]["authority"].startswith(
            "none: no delivery verdict, retry, budget, merge or route reads these files; nothing checks them against "
            "the journal"), rec["diagnostics"]["authority"])
        # the journal: the kernel's own, closed, and without one provider event, developer row or review row
        events = self.events(out)
        types = [e.type for e in events]
        self.assertLessEqual(set(types), ALLOWED)
        self.assertEqual([t for t in types if t.startswith("provider/") or t == "story/retry"], [])
        self.assertEqual([e.data["check"] for e in events if e.type == "gate/check"],
                         ["S1:admission", "S1:proof:C-ADD", "S1:quality", "S1:security", "S1:merge", "S1:post-merge:C-ADD"])
        self.assertEqual((rec["journal"]["closed"], rec["journal"]["lines"]), ("SHUTDOWN", len(events)))
        self.assertEqual(types[-2:], ["run/dispose-begin", "run/end"])
        self.assertNotIn("developer", json.dumps([e.data["name"] for e in events if e.type == "capability/resolved"]))
        spec = next(e.data for e in events if e.type == "run/spec-resolved")
        self.assertEqual((spec["revision"], spec["runspec_hash"]), (W.baseline, rec["runspec_hash"]))
        # the merge happened in the grade's own clone; a grade directory is not a run directory
        self.assertEqual(git(out / "repo", "show", "main:app/calc.py"), GOOD["app/calc.py"].strip())
        self.assertEqual(rec["final_main"], git(out / "repo", "rev-parse", "main"))
        self.assertEqual([n for n in ("RUN.json", "RUN.started.json", "EVIDENCE.json", "sessions", "preflight")
                          if (out / n).exists()], [])
        self.assertNothingLeftBehind(out)

    def test_a_tag_and_a_full_sha_name_the_same_candidate(self):
        for head in ("v-good", W.shas["good"], W.shas["good"][:12]):
            with self.subTest(head=head):
                code, _, _, out = self.grade(head)
                self.assertEqual((code, self.record(out)["candidate"]), (0, W.shas["good"]))

    def test_a_wrong_implementation_is_FAIL_with_the_failing_obligation_named(self):
        code, text, err, out = self.grade("wrong")
        self.assertEqual(code, 1, err)
        self.assertNotRegex(err, "aisef grade: (refused|error)")
        rec = self.record(out)
        self.assertEqual((rec["delivery_verdict"], rec["story_outcomes"]), ("FAIL", {"S1": ["ROLLBACK"]}))
        self.assertEqual(json.loads(text)["failing"], [{"check": "S1:proof:C-ADD", "detail": "CONTRACT_UNSATISFIED"}])
        self.assertEqual(rec["productproof"]["delivered"], 0)
        self.assertEqual(rec["final_main"], W.baseline)                  # nothing was merged
        self.assertEqual((rec["provider_requests"], [e.type for e in self.events(out) if e.type == "story/retry"]), (0, []))
        self.assertNothingLeftBehind(out)

    def test_a_correct_implementation_without_the_storys_tests_is_not_PASS(self):
        """The kernel's test-adequacy rule reaches the candidate: the bundle's story names tests/test_add.py."""
        code, text, _, out = self.grade("notests")
        self.assertEqual(code, 1)
        self.assertEqual([f["check"] for f in json.loads(text)["failing"]], ["S1:quality"])
        self.assertIn("tests/adequacy", [e.type for e in self.events(out)])
        self.assertNothingLeftBehind(out)

    def test_quality_always_judges_a_given_candidate_even_at_a_no_work_parent(self):
        """The seam's second line: at a parent where every obligation already holds a normal run skips QUALITY (there
        is no developer work); a given candidate is a change, and its tests are judged. Here the tests are missing."""
        code, text, _, out = self.grade("docs-only", project=W.presat, repo=W.presat_repo)
        types = [e.type for e in self.events(out)]
        self.assertIn("tests/adequacy", types)
        self.assertEqual((code, [f["check"] for f in json.loads(text)["failing"]]), (1, ["S1:quality"]))
        self.assertEqual([t for t in types if t.startswith("provider/")], [])

    def test_the_grade_starts_from_the_plans_baseline_when_the_sources_main_has_moved_on(self):
        """Admission at the baseline and the merge onto it (contract §1) — not onto the source's main, which here has
        moved on to the candidate's parent after the bundle was sealed."""
        repo, approved = authored(W.tmp, "calc-1-story", "ahead")
        baseline = git(repo, "rev-parse", "main")
        branch(repo, "good", GOOD)
        branch(repo, "good2", {"app/extra.py": "X = 1\n"}, base="good")
        git(repo, "merge", "-q", "--ff-only", "good")
        code, _, err, out = self.grade("good2", project=approved, repo=repo)
        self.assertEqual(code, 0, err)
        self.assertEqual([e.data["parent"] for e in self.events(out) if e.type == "story/begin"], [baseline])
        self.assertEqual(git(out / "repo", "rev-parse", "main^1"), baseline)
        self.assertEqual(self.record(out)["diff"]["files"], sorted([*GOOD, "app/extra.py"]))

    def test_an_approved_bundle_whose_scope_was_edited_afterwards_is_refused_before_anything_is_written(self):
        """Contract §3 after rule 12, §9 (lane A, inverting Gate-1 D2): a human's signed scope approval binds
        product_roots, explicitly. An approved bundle edited afterwards (roots += README.md) used to load and grade
        `outside` PASS; it is now refused at load, before the grade directory exists. tests.v2.test_v23_scope_approval
        holds the rest."""
        doc = json.loads(W.approved.read_text(encoding="utf-8"))
        edited = W.tmp / "edited-roots.json"
        edited.write_text(json.dumps({**doc, "product_roots": doc["product_roots"] + ["README.md"]}), encoding="utf-8")
        code, text, err, out = self.grade("outside", project=edited)
        self.assertEqual((code, text), (2, ""), err)
        self.assertIn("aisef grade: refused: ", err)
        self.assertIn("signed product_roots ['app', 'tests'], not this bundle's ['app', 'tests', 'README.md']", err)
        self.assertFalse(out.exists())
        self.assertNothingLeftBehind(out)


class Refusals(Base):
    def refused(self, head: str, pattern: str, *, record: bool, **kw) -> pathlib.Path:
        code, text, err, out = self.grade(head, **kw)
        self.assertEqual((code, text), (2, ""), err)
        self.assertRegex(err, r"^aisef grade: refused: ")
        self.assertRegex(err, pattern)
        self.assertEqual(out.exists(), record)
        if record:      # the directory is the refusal's record: nothing of the candidate ran
            rec = self.record(out)
            self.assertEqual((rec["delivery_verdict"], rec["failure"]["type"], rec["journal"], rec["story_outcomes"]),
                             ("NOT_REACHED", "RunRefused", None, {}))
            self.assertFalse((out / "run").exists())
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)
        return out

    def test_the_approval_boundary_is_the_one_aisef_run_applies(self):
        """An unapproved bundle, a seal that does not bind and an approval that does not bind are refused with the
        text `aisef run` refuses them with (the same loader), before anything is written; grade approves nothing."""
        for name, bundle_file, pattern in (("unapproved", W.unapproved, "BC-ADD is not approved"),
                                           ("seal", W.tmp / "broken-seal.json", "kernel objects do not load"),
                                           ("approval", W.tmp / "broken-approval.json", "BC-ADD is not approved")):
            with self.subTest(case=name):
                before = bundle_file.read_bytes()
                self.refused("good", pattern, record=False, project=bundle_file)
                _, _, graded = cli("grade", "--project", bundle_file, "--repo", W.repo, "--head", "good", "--out",
                                   W.tmp / f"never-{name}", *trusted())
                code, _, ran = cli("run", "--check", "--project", bundle_file, "--settings", W.tmp / "none.json",
                                   "--repo", W.repo, *trusted())
                self.assertEqual(code, 2)
                self.assertEqual(graded.split("refused: ", 1)[1], ran.split("refused: ", 1)[1])
                self.assertEqual(bundle_file.read_bytes(), before)

    def test_a_plan_that_is_not_admitted_is_refused(self):
        """NOT_READY by admission (here: no calibration covers the probe) — RFC §12, as a run refuses it."""
        with mock.patch.object(R, "calibrations", lambda rows=None: ()):
            out = self.refused("good", r"the plan is not admitted \(RFC §12\)", record=True)
        self.assertIn("probe_calibration", json.dumps(self.record(out)["admission"]["failed"]))

    def test_a_diff_outside_the_bundles_product_roots_is_refused(self):
        for head, path in (("outside", "README.md"), ("reqdoc", "docs/requirements.md")):
            with self.subTest(head=head):
                out = self.refused(head, rf"outside the bundle's product roots \['app', 'tests'\]: \['{path}'\]", record=True)
                self.assertEqual(self.record(out)["candidate"], W.shas[head])

    def test_an_empty_diff_is_refused(self):
        self.refused("main", "does not differ from the baseline", record=True)           # the baseline itself
        self.refused("empty", "does not differ from the baseline", record=True)          # a commit with the same tree

    def test_a_candidate_that_does_not_descend_from_the_baseline_is_refused(self):
        self.refused("orphan", "is not an ancestor of the candidate", record=True)

    def test_an_unknown_ref_is_refused(self):
        """Names git itself would resolve (origin/good, remotes/origin/good, refs/heads/good) name no branch, tag or
        SHA of the source here: only origin/<REF>, a tag and 7-40 hex digits are looked up."""
        for head in ("no-such-branch", "0" * 40, "refs/heads/good", "origin/good", "remotes/origin/good"):
            with self.subTest(head=head):
                self.refused(head, "names no branch, tag or commit", record=True)

    def test_a_revision_expression_is_refused(self):
        """Contract §2: a name, never a revision expression — each of these resolves to a real commit in the clone."""
        for head in ("good~0", "good^0", "good^", "v-good~0", "good^{commit}", "good^{tree}", "good..wrong", "good@{0}",
                     "good:app", "HEAD"):
            with self.subTest(head=head):
                self.refused(head, r"is not the name of a branch, a tag or a commit: no revision expression", record=True)

    def test_sealed_content_in_the_baseline_tree_is_refused_before_anything_runs(self):
        """Rule 7, the serve-surface tripwire at the baseline: here the project's own authoring document, committed
        into the repository before the bundle was sealed."""
        leaked = (W.tmp / "calc" / "authoring.json").read_text(encoding="utf-8")
        repo, approved = authored(W.tmp, "calc-1-story", "leaky", baseline_files={"notes/authoring.json": leaked})
        branch(repo, "good", GOOD)
        out = self.refused("good", r"sealed stimulus/observable content would reach the developer via the repository "
                                   r"tree at the baseline: notes/authoring\.json", record=True, project=approved, repo=repo)
        self.assertEqual((self.record(out)["failure"]["stage"], self.record(out)["candidate"]), ("stimulus tripwire", None))

    def test_an_out_inside_the_repository_is_refused_before_anything_is_written(self):
        for repo, out in ((W.repo, W.repo / "gout"), (W.repo / ".git", W.repo / "gout"), (W.repo, W.repo / ".git" / "g")):
            with self.subTest(repo=repo, out=out):
                code, text, err = cli("grade", "--project", W.approved, "--repo", repo, "--head", "good", "--out", out,
                                      *trusted())
                self.assertEqual((code, text, out.exists()), (2, "", False), err)
                self.assertRegex(err, r"^aisef grade: refused: .* lies inside the repository .*: a grade never writes there")
                self.assertNothingLeftBehind(out)

    def test_a_repository_whose_baseline_is_not_the_bundles_is_refused(self):
        """Baseline identity: another repository (here the pre-satisfied twin) does not hold this plan's baseline."""
        self.refused("docs-only", "does not hold the plan's baseline", record=True, repo=W.presat_repo)
        self.refused("good", "could not be cloned", record=True, repo=W.tmp / "calc")    # not a repository

    def test_a_bundle_of_more_than_one_story_is_refused_before_anything_is_written(self):
        self.refused("main", "holds 3 stories", record=False, project=W.three, repo=W.three_repo)

    def test_a_story_that_names_no_tests_is_refused_before_anything_is_written(self):
        self.refused("main", "story S1 names no tests", record=False, project=W.notests, repo=W.notests_repo)

    def test_a_grade_directory_is_never_reused(self):
        code, _, _, out = self.grade("good")
        self.assertEqual(code, 0)
        before = (out / G.RECORD).read_bytes()
        code, _, err = cli("grade", "--project", W.approved, "--repo", W.repo, "--head", "wrong", "--out", out, *trusted())
        self.assertEqual(code, 2)
        self.assertIn("never reused", err)
        self.assertEqual((out / G.RECORD).read_bytes(), before)


class NoClient(Base):
    def audited(self, body: str, log: pathlib.Path, env: dict) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", AUDITED.format(body=body), str(log)], capture_output=True, text=True,
                              encoding="utf-8", cwd=W.tmp, timeout=600, env={**os.environ, **env, "PYTHONPATH": str(ROOT)})

    def test_a_grade_never_starts_the_client_and_opens_no_socket(self):
        fake = W.tmp / "canary" / "opencode"
        fake.parent.mkdir()
        fake.write_text(CANARY.format(python=sys.executable), encoding="utf-8")
        fake.chmod(0o755)
        path = {"PATH": str(fake.parent) + os.pathsep + os.environ["PATH"]}
        self.assertEqual(shutil.which("opencode", path=path["PATH"]), str(fake))     # the client a run would find
        out = W.tmp / "noclient"
        argv = ["grade", "--project", str(W.approved), "--repo", str(W.repo), "--head", "good", "--out", str(out),
                *trusted()]
        p = self.audited(f"from aisef.cli.parser import main\ncode = main({argv!r})", W.tmp / "sockets.json", path)
        self.assertEqual((p.returncode, json.loads(p.stdout)["delivery_verdict"]), (0, "PASS"), p.stderr[-600:])
        self.assertEqual(json.loads((W.tmp / "sockets.json").read_text()), [])
        self.assertFalse((fake.parent / "invoked.log").exists())
        self.assertEqual(self.record(out)["provider_requests"], 0)
        # both canaries can fail: a socket is seen by the audit, and the fake client records a start
        p = self.audited("import socket\nsocket.socket().close()\ncode = 0", W.tmp / "control.json", path)
        self.assertIn("socket.__new__", json.loads((W.tmp / "control.json").read_text()), p.stderr[-300:])
        subprocess.run([str(fake), "--version"], check=True, timeout=60)      # the canary itself, by its own path
        self.assertEqual((fake.parent / "invoked.log").read_text(), "--version\n")


class Isolation(Base):
    def test_the_candidates_tests_and_the_probes_run_in_owned_process_ranges(self):
        """Every process a grade starts for the candidate is a PROCESS_RANGE resource of the story's scope, acquired
        and released in the journal — the machinery of a run (story_runner._Held, proof.Ranged)."""
        _, _, _, out = self.grade("good")
        rows = [(e.type.rsplit("-", 1)[-1], e.data["resource"]) for e in self.events(out)
                if e.type.startswith("story/resource-") and e.data.get("kind") == "PROCESS_RANGE"]
        acquired = [n for kind, n in rows if kind == "acquired"]
        self.assertEqual(sorted(acquired), sorted(n for kind, n in rows if kind == "released"))
        self.assertTrue(any(n.startswith("tests S1") for n in acquired), acquired)
        self.assertGreaterEqual(len(acquired), 5, acquired)     # admission, two parties twice, the tests, the scanner
        kinds = {e.data["kind"] for e in self.events(out) if e.type == "story/resource-acquired"}
        self.assertLessEqual({"WORKTREE", "SCRATCH", "PROCESS_RANGE"}, kinds)

    def test_a_process_the_candidates_test_leaves_running_does_not_outlive_the_grade(self):
        """The candidate's test starts a child that sleeps for ten minutes and returns. The range that owns the test
        run ends it: without the range (a plain subprocess) the child would still be there."""
        code, _, _, out = self.grade("lingering")
        pids = W.pidfile.read_text().split()        # one per run of the story's tests (execution, vacuity, regressions)
        self.assertTrue(pids and all(p.isdigit() for p in pids), pids)
        for pid in pids:
            self.assertNotEqual(subprocess.run(["ps", "-p", pid], capture_output=True).returncode, 0,
                                f"the candidate's child {pid} is still running")
        self.assertIn(code, (0, 1))
        self.assertEqual(self.record(out)["journal"]["closed"], "SHUTDOWN")
        self.assertNothingLeftBehind(out)

    @MACOS_ORPHAN_GAP
    def test_a_process_the_candidates_test_detaches_does_not_outlive_a_PASS(self):
        """The same child in a session of its own (setsid). The range does not end it; on Linux its anchor is a
        subreaper and sees it (the story is not committed); on macOS it re-parents to launchd unseen, and the grade says
        PASS while it runs — FINDING-D2-MACOS-ORPHAN-ESCAPE-001, inherited (contract §7, §9). An expected failure on
        macOS: it says so the day it stops being one. Linux was not measured in this lane."""
        code, _, err, out = self.grade("detached")
        pids = [int(p) for p in (W.tmp / "detached.pid").read_text().split()]
        for p in pids:      # this test's own processes: ended here, whatever the outcome
            self.addCleanup(end, p)
        self.assertTrue(pids, err)
        alive = [p for p in pids if running(p)]
        self.assertFalse(alive and self.record(out)["delivery_verdict"] == "PASS",
                         f"PASS (exit {code}) while the candidate's detached process(es) {alive} still run")


class FailClosed(Base):
    def test_an_unexpected_exception_is_exit_2_and_never_a_PASS_record(self):
        with mock.patch.object(G.sr, "run_story", side_effect=RuntimeError("boom")):
            code, text, err, out = self.grade("good")
        self.assertEqual((code, text), (2, ""))
        self.assertIn("aisef grade: error: RuntimeError: boom", err)
        rec = self.record(out)
        self.assertEqual((rec["delivery_verdict"], rec["failure"]["type"], rec["failure"]["stage"]),
                         ("NOT_REACHED", "RuntimeError", "run"))
        self.assertEqual(rec["journal"]["closed"], "SHUTDOWN")
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)

    def test_an_exception_after_the_story_committed_still_lowers_the_verdict(self):
        """The journal alone re-derives PASS here, and the record takes the story's outcome from it (COMMIT, what
        happened); the record still must not say PASS — the run did not end as a grade ends — and it names why."""
        real = G.sr.run_story

        def then_break(*a, **k):
            real(*a, **k)
            raise RuntimeError("after the commit")

        with mock.patch.object(G.sr, "run_story", then_break):
            code, _, err, out = self.grade("good")
        self.assertEqual(code, 2)
        self.assertIn("story/commit", [e.type for e in self.events(out)])
        rec = self.record(out)
        self.assertEqual((rec["delivery_verdict"], rec["failure"]["type"], rec["story_outcomes"]),
                         ("FAIL", "RuntimeError", {"S1": ["COMMIT"]}))
        self.assertEqual(rec["delivery_blocked_by"], ["the grade did not finish: RuntimeError at stage 'run'"])
        self.assertNotAPass(out)

    def test_a_SystemExit_raised_inside_the_grade_is_exit_2_whatever_its_code(self):
        """Exit 0 is PASS only: a SystemExit(0) from inside the grade (not argparse's) must not pass through as 0."""
        real = G.sr.run_story

        def then_exit(*a, **k):
            real(*a, **k)
            raise SystemExit(0)

        with mock.patch.object(G.sr, "run_story", then_exit):
            code, text, err, out = self.grade("good")
        self.assertEqual((code, text), (2, ""), err)
        self.assertIn("aisef grade: error: SystemExit(0) raised inside the grade", err)
        self.assertEqual((self.record(out)["delivery_verdict"], self.record(out)["failure"]["type"]), ("FAIL", "SystemExit"))
        self.assertNotAPass(out)

    def test_a_provider_request_in_the_journal_is_never_a_grade(self):
        """If the given candidate ever stopped reaching the kernel (here: dropped on the way), the kernel would ask a
        developer — there is none, the run breaks, and the record counts the request it found and says so."""
        real = G.sr.run_story

        def dropped(run, plan, story, inputs, adapters, policy):
            return real(run, plan, story, dataclasses.replace(inputs, candidate=None), adapters, policy)

        with mock.patch.object(G.sr, "run_story", dropped):
            code, text, err, out = self.grade("good")
        rec = self.record(out)
        self.assertEqual((code, text, rec["provider_requests"], rec["delivery_verdict"]), (2, "", 1, "FAIL"))
        self.assertIn("the journal holds 1 provider request(s): not a grade", rec["delivery_blocked_by"])
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)

    def test_a_kernel_invariant_violation_is_exit_2_with_its_traceback_and_never_a_PASS_record(self):
        """`InvariantError` is a BaseException no boundary inside aisef2 may hold (RFC §4): `grade.main` does not catch
        it. The dispatcher lets the process end with the traceback — and with status 2, not an uncaught exception's 1,
        which would read as FAIL."""
        from aisef2.errors import InvariantError
        real = G.sr.run_story

        def violated(*a, **k):
            real(*a, **k)
            raise InvariantError("an invariant was about to be violated")

        with mock.patch.object(G.sr, "run_story", violated):
            code, text, err, out = self.grade("good")
        self.assertEqual((code, text), (2, ""))
        self.assertIn("Traceback (most recent call last)", err)
        self.assertIn("InvariantError: an invariant was about to be violated", err)
        self.assertEqual((self.record(out)["delivery_verdict"], self.record(out)["failure"]["type"]), ("FAIL", "InvariantError"))
        with mock.patch.object(G.sr, "run_story", violated), self.assertRaises(InvariantError):
            G.main(["--project", str(W.approved), "--repo", str(W.repo), "--head", "good", "--out", str(W.tmp / "direct"),
                    *trusted()])
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)

    def test_a_run_that_cannot_be_closed_is_never_a_PASS_record(self):
        """The story committed and the journal re-derives PASS; closing the run raised. The record is written (in the
        `finally`), and it does not say PASS."""
        with mock.patch.object(R, "_close_run", side_effect=RuntimeError("a resource would not release")):
            code, text, err, out = self.grade("good")
        self.assertEqual((code, text), (2, ""))
        rec = self.record(out)
        self.assertEqual((rec["delivery_verdict"], rec["story_outcomes"], rec["journal"]["closed"]),
                         ("FAIL", {"S1": ["COMMIT"]}, "closing failed in state RUNNING"))

    def test_a_run_that_did_not_end_in_a_normal_shutdown_is_never_a_PASS_record(self):
        """Closing returned, but not as a shutdown (the kernel refused it and the run was interrupted): the journal
        alone re-derives PASS; the record says FAIL and names why."""
        real = R._close_run

        def interrupted(run):
            real(run)
            return "INTERRUPTED after a refused shutdown: a story is open"

        with mock.patch.object(R, "_close_run", interrupted):
            code, text, err, out = self.grade("good")
        rec = self.record(out)
        self.assertEqual((code, rec["delivery_verdict"], rec["story_outcomes"]), (1, "FAIL", {"S1": ["COMMIT"]}), err)
        self.assertIn("the run did not end in a normal shutdown: INTERRUPTED after a refused shutdown: a story is open",
                      rec["delivery_blocked_by"])
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)

    def test_a_record_is_whole_or_absent(self):
        """The record is renamed into place: a write that breaks leaves no GRADE.json, and what it leaves is read by
        nothing — the directory is not a result, for the command or for `aisef run --verify`."""
        out = W.tmp / "partial"
        out.mkdir()
        with mock.patch.object(G.os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            G._write_record(out, {"delivery_verdict": "PASS"})
        self.assertEqual(os.listdir(out), [G.RECORD + ".partial"])
        code, text, _ = cli("run", "--verify", "--project", W.approved, "--out", out, *trusted())
        self.assertEqual((code, json.loads(text)["verdict"]), (1, "REFUTED"))
        with mock.patch.object(G, "_write_record", side_effect=OSError("disk full")):
            code, text, err, out = self.grade("good")
        self.assertEqual((code, text, (out / G.RECORD).exists()), (2, "", False))
        self.assertIn("aisef grade: error: OSError: disk full", err)
        self.assertNotAPass(out)
        self.assertNothingLeftBehind(out)


class VerifyIsNotSupported(Base):
    def test_aisef_run_verify_refuses_a_grade_directory_and_never_says_VERIFIED(self):
        _, _, _, out = self.grade("good")
        for extra in ((), ("--expect-anchor", "0" * 64)):
            with self.subTest(extra=extra):
                code, text, err = cli("run", "--verify", "--project", W.approved, "--out", out, *extra, *trusted())
                self.assertEqual((code, text), (2, ""))
                self.assertRegex(err, r"^aisef run: refused: .* holds a grade record \(GRADE\.json, written by `aisef grade`\), "
                                      r"not a run: `aisef run --verify` does not support grade output")
                self.assertNotIn("VERIFIED", text + err)
        # the reader itself, called directly, finds no run record: REFUTED — and so do the other readers of a run
        v = verify(scope_keys.read(W.approved), out)
        self.assertEqual(v["verdict"], "REFUTED")
        self.assertRegex(v["problems"][0], r"RUN\.json: no readable run record")
        code, _, err = cli("bundle", "continue", W.approved, "--from-run", out, "--out", W.tmp / "continued.json")
        self.assertEqual((code, (W.tmp / "continued.json").exists()), (2, False))
        self.assertIn("EVIDENCE_MISSING", err)



@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class RunDirectoryStillVerifies(A.ProductBase):
    def test_a_run_directory_that_also_holds_a_file_named_GRADE_json_verifies_as_before(self):
        """The refusal is of a grade record (its format), not of a file name: a real run directory — PASS, VERIFIED —
        verifies as it always did with some other GRADE.json beside its record."""
        self.assertEqual(self.execute()["delivery_verdict"], "PASS")
        project = self.tmp / "bundle.json"
        project.write_text(json.dumps(A.project_bundle(self.baseline)), encoding="utf-8")
        (self.tmp / "out" / G.RECORD).write_text("{}", encoding="utf-8")
        code, text, err = cli("run", "--verify", "--project", project, "--out", self.tmp / "out", *scope_keys.trusted())
        self.assertEqual((code, json.loads(text)["verdict"]), (0, "VERIFIED"), err)


class Dispatch(unittest.TestCase):
    def test_grade_is_a_listed_command_and_its_arguments_reach_v2_untouched(self):
        code, out, _ = cli("--help")
        self.assertEqual(code, 0)
        self.assertIn("grade", out)
        with mock.patch.object(G, "main", return_value=7) as main:
            self.assertEqual(cli("grade", "--head", "x", "--anything")[0], 7)
            self.assertEqual(cli("--project", "B", "grade", "--head", "x")[0], 7)
        self.assertEqual([c.args[0] for c in main.call_args_list], [["--head", "x", "--anything"],
                                                                   ["--project", "B", "--head", "x"]])
        code, _, err = cli("grade", "--project", "b.json")
        self.assertEqual(code, 2)                      # argparse: the other three are required
        self.assertIn("--repo", err)


if __name__ == "__main__":
    unittest.main()
