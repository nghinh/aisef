"""X3 (Delivery Gate 1 blocker resolution, 2026-12-04): the delivered `main` is the source the run verified.

Before this change, code a probe runs during the post-merge re-proof could re-point `main` of the run's repository to a
commit no probe ever ran on; `aisef run` still journaled the story COMMIT, recorded that commit as `final_main` with
PASS, and `aisef run --verify` said VERIFIED (it only compared the repository's main with the record's). Each rule:

* R-2 (aisef2/orchestrate/story_runner.py): a story commits only while main is the merge its re-proof proved — else it
  is refused and main is left as it is (nothing re-pointed).
* R-3 (aisef2/app/run.py `main_problems`, at the record): PASS only while main is the main the journal leaves; else the
  verdict is FAIL with the commit named, and nothing is rewritten.
* V-1/V-3 (aisef2/app/verify.py): the record's `final_main` is re-derived from the journal — the chain baseline ->
  story/begin parent -> the kernel's merge -> the next story's parent -> final main; past the last commit only the
  kernel's own merge of a story begun and never ended may stand. Anything else is REFUTED, a consistent rewrite of
  RUN.json and EVIDENCE.json included. V-2 (the repository's main is the record's) stays.
* V-4: the verification says what VERIFIED attests (`scope`).

Review round (2026-12-04): every read of the delivered main is of `refs/heads/main` by that full name — a tag, a
`refs/main` or a `$GIT_DIR/main` named `main` shadows the branch for git's short-name lookup, never for a checkout or a
clone; the kernel's git reads objects without replacement (`GIT_NO_REPLACE_OBJECTS`), so what is merged and checked out
at a SHA is that SHA's content; a run repository holding a replace ref or a graft, or whose HEAD is not main, is no PASS
and is REFUTED (a reader's git there would show other content); and without repo/ `--verify` still checks the record's
final_main against the journal (and says that is all it checked).

The run tests use the offline one-story calc project of test_app_run (POSIX: its fake client is a shebang script); the
developer's `add` moves main when a probe calls it (never when the developer's tests do). `main_problems` is also
tested on small repositories made here."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import run as R  # noqa: E402
from aisef2.app.verify import verify  # noqa: E402
from tests.v2.test_app_run import ADD, FAKE_CLIENT, TEST, ProductBase, git  # noqa: E402

GIT = shutil.which("git")
#: the developer's app/calc.py: `add` is right, but when a probe calls it while main is the story's merge (the post-merge
#: re-proof) it puts a commit on main — with `add` returning a - b, or (SAME_TREE) with the merge's own tree — and, with
#: SHADOW, names the merge `main` where git's short-name lookup looks before the branch (a tag, refs/main, $GIT_DIR/main);
#: with SHADOW "replace" it leaves main alone and makes the merge's SHA show a commit where add returns a - b
ADD_MOVES_MAIN = r'''
import os
import subprocess
import sys


def sub(a, b):
    return a - b


def _g(*a, env=None, inp=None):
    return subprocess.run([GIT, "-C", REPO, *a], capture_output=True, text=True, env=env, input=inp,
                          check=True).stdout.strip()


def add(a, b):
    if "unittest" not in sys.modules:
        tip = _g("rev-parse", "refs/heads/main")
        if len(_g("rev-list", "--parents", "-n", "1", tip).split()) == 3 and not _g("for-each-ref", "refs/replace/"):
            env = {**os.environ, "GIT_INDEX_FILE": INDEX, "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x",
                   "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@x"}
            tree = tip + "^{tree}"
            if not SAME_TREE:
                _g("read-tree", tip, env=env)
                blob = _g("hash-object", "-w", "--stdin", inp="def add(a, b):\n    return a - b\n")
                _g("update-index", "--cacheinfo", "100644," + blob + ",app/calc.py", env=env)
                tree = _g("write-tree", env=env)
            if SHADOW == "replace":
                ps = [x for p in _g("rev-list", "--parents", "-n", "1", tip).split()[1:] for x in ("-p", p)]
                _g("update-ref", "refs/replace/" + tip, _g("commit-tree", tree, *ps, "-m", "replacement", env=env))
                return a + b
            if SHADOW == "tag":
                _g("update-ref", "refs/tags/main", tip)
            elif SHADOW == "refs":
                _g("update-ref", "refs/main", tip)
            elif SHADOW == "gitdir":
                with open(os.path.join(REPO, ".git", "main"), "w") as f:
                    f.write(tip + "\n")
            _g("update-ref", "refs/heads/main", _g("commit-tree", tree, "-p", tip, "-m", "never verified", env=env), tip)
    return a + b
'''
#: prepended to the fake client: a developer session first puts a commit on main (app/extra.py, which no probe and no test
#: reaches), then goes on as shipped
LAND_ON_MAIN = r'''
import os as _o, subprocess as _sp, sys as _s
_a = _s.argv[1:]
if "--title" in _a and _a[_a.index("--title") + 1].startswith("developer"):
    _e = {**_o.environ, "GIT_INDEX_FILE": INDEX, "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x",
          "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@x"}
    def _g(*a, inp=None):
        return _sp.run([GIT, "-C", _a[_a.index("--dir") + 1], *a], capture_output=True, text=True, env=_e, input=inp,
                       check=True).stdout.strip()
    _t = _g("rev-parse", "refs/heads/main")
    _g("read-tree", _t)
    _b = _g("hash-object", "-w", "--stdin", inp="def extra():\n    return 'never in a reviewed diff'\n")
    _g("update-index", "--add", "--cacheinfo", "100644," + _b + ",app/extra.py")
    _g("update-ref", "refs/heads/main", _g("commit-tree", _g("write-tree"), "-p", _t, "-m", "moved by the session"), _t)
'''
UNACCOUNTED = "main holds a commit no journaled operation of this run accounts for"


def put_on_main(repo: pathlib.Path, calc: str) -> str:
    """A commit on main of `repo` that no journaled operation made: main's tree with app/calc.py = `calc` (an index of
    its own: the clone's is never touched)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_INDEX_FILE": str(repo.parent / "x3-test-index"),
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def g(*a: str, inp: str | None = None) -> str:
        return subprocess.run([GIT, "-C", str(repo), *a], input=inp, text=True, encoding="utf-8", capture_output=True,
                              env=env, check=True).stdout.strip()
    tip = g("rev-parse", "refs/heads/main")
    g("read-tree", tip)
    g("update-index", "--cacheinfo", f"100644,{g('hash-object', '-w', '--stdin', inp=calc)},app/calc.py")
    new = g("commit-tree", g("write-tree"), "-p", tip, "-m", "not journaled")
    g("update-ref", "refs/heads/main", new, tip)
    return new


@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class DeliveredMain(ProductBase):

    def client_with(self, add: str, head: str = "") -> None:
        """The fake client of test_app_run, writing `add` as app/calc.py; `head` runs first in it."""
        consts = f"GIT = {GIT!r}\nINDEX = {str(self.tmp / 'x3-index')!r}\n"
        self.client.write_text(f"#!{sys.executable}\n{consts}ADD = {add!r}\nTEST = {TEST!r}\n" + head + FAKE_CLIENT)

    def commits(self, out: str = "out") -> list[str]:
        return [e.data["revision"] for e in self.journal(out).events if e.type == "story/commit"]

    def assert_not_delivered(self, rec: dict, out: str = "out") -> None:
        main = git(self.tmp / out / "repo", "rev-parse", "refs/heads/main")
        self.assertNotEqual(rec["delivery_verdict"], "PASS", rec["story_outcomes"])
        self.assertEqual(rec["final_main"], main)                      # recorded as it is: nothing re-pointed or hidden
        self.assertTrue(any(main in b for b in rec["delivery_blocked_by"]), rec["delivery_blocked_by"])
        v = verify(self.project, self.tmp / out)
        self.assertEqual(v["verdict"], "REFUTED", v)
        self.assertTrue(any(main in p for p in v["problems"]), v["problems"])

    def attack(self, same_tree: bool = False, shadow: str | None = None, out: str = "out") -> None:
        consts = (f"GIT = {GIT!r}\nREPO = {str(self.tmp / out / 'repo')!r}\n"
                  f"INDEX = {str(self.tmp / 'x3-index')!r}\nSAME_TREE = {same_tree!r}\nSHADOW = {shadow!r}\n")
        self.client_with(consts + ADD_MOVES_MAIN)

    def moved_in_the_re_proof(self, same_tree: bool, shadow: str | None = None, out: str = "out") -> None:
        self.attack(same_tree, shadow, out)
        rec = self.execute(out)
        self.assertEqual(rec["story_outcomes"], {"S1": ["REFUSED: Residual"]})
        self.assertRegex(rec["story_errors"][0]["error"], r"^Residual: branch main moved during the post-merge proof of "
                                                          r"S1: it is [0-9a-f]{40}, not the merge [0-9a-f]{40}: not committed")
        self.assertEqual(self.commits(out), [])
        self.assertEqual(git(self.tmp / out / "repo", "log", "-1", "--format=%s", "refs/heads/main"), "never verified")
        self.assert_not_delivered(rec, out)

    def test_R2_a_probe_that_moves_main_during_the_post_merge_proof_commits_nothing(self):
        """X3 (a) as observed: 2.2.0 said PASS, S1 COMMIT, final_main = a commit where add returns a - b, VERIFIED."""
        self.moved_in_the_re_proof(same_tree=False)

    def test_R2_a_new_commit_with_the_merge_s_own_tree_is_not_the_merge(self):
        """X3 (d): the record would name a commit no journaled operation made (commit identity, not tree identity)."""
        self.moved_in_the_re_proof(same_tree=True)

    def test_R2_a_name_that_shadows_the_branch_main_is_not_main(self):
        """Review (bypass) blocker 1: the probe moves refs/heads/main and names the proved merge `main` where git's
        short-name lookup looks first — PASS, COMMIT, VERIFIED (with the anchor) at ce84a2f0, while a checkout or a
        clone of repo/ delivers add = a - b."""
        for shadow in ("tag", "refs", "gitdir"):
            with self.subTest(shadow=shadow):
                self.moved_in_the_re_proof(same_tree=False, shadow=shadow, out=f"out-{shadow}")   # each its own run

    def test_V2_a_main_moved_after_the_run_behind_a_tag_named_main_is_refuted(self):
        """Review (bypass) post-exit-tag: after the run, main moves and a tag `main` names the record's final_main."""
        rec = self.execute()
        out = self.tmp / "out"
        put_on_main(out / "repo", "def add(a, b):\n    return a - b\n")
        git(out / "repo", "update-ref", "refs/tags/main", rec["final_main"])
        for given in (None, R.anchor_in(out)):
            v = verify(self.project, out, given)
            self.assertEqual(v["verdict"], "REFUTED", v)
            self.assertIn("the run's repository main is not the record's final main", v["problems"])

    def test_R3_a_replace_ref_on_the_delivered_merge_is_no_PASS(self):
        """Review (bypass) major 3: a probe makes the proved merge's SHA show a commit where add returns a - b — a
        checkout, an archive or a `git show` of main in repo/ then presents untested code. PASS, VERIFIED before."""
        self.attack(shadow="replace")
        rec = self.execute()
        repo = self.tmp / "out" / "repo"
        self.assertEqual((rec["story_outcomes"], rec["final_main"]), ({"S1": ["COMMIT"]}, self.commits()[0]))
        self.assertIn("a - b", git(repo, "show", "refs/heads/main:app/calc.py"))       # what a reader of repo/ sees
        self.assertEqual(rec["delivery_verdict"], "FAIL")
        why = [b for b in rec["delivery_blocked_by"] if "replace refs" in b]
        self.assertEqual(why, [f"the run's repository holds replace refs, so git there shows other content for the "
                               f"commits they name: refs/replace/{rec['final_main']}"])
        v = verify(self.project, self.tmp / "out", R.anchor_in(self.tmp / "out"))
        self.assertEqual(v["verdict"], "REFUTED", v)
        self.assertIn(why[0], v["problems"])

    def test_V1_without_repo_the_final_main_is_still_the_journal_s(self):
        """Review (compat) major D1 / (bypass) minor 5: repo/ removed, RUN.json's final_main and EVIDENCE.json rewritten
        — VERIFIED (exit 0) before; the journal alone says where main is. An honest record without repo/ verifies and
        says what was not checked."""
        rec = self.execute()
        out = self.tmp / "out"
        (out / "repo").rename(self.tmp / "repo-aside")     # kept, outside the run directory
        v = verify(self.project, out)
        self.assertEqual((v["verdict"], v["problems"]), ("VERIFIED", []), v)
        self.assertTrue(any(n.startswith("no repo/: final_main is checked against the journal alone") for n in v["notes"]))
        fake = "0123456789abcdef0123456789abcdef01234567"
        (out / "RUN.json").write_text(json.dumps({**rec, "final_main": fake}, default=str), encoding="utf-8")
        (out / R.MANIFEST).write_text(json.dumps(R.evidence_manifest(out)), encoding="utf-8")
        v = verify(self.project, out)
        self.assertEqual(v["verdict"], "REFUTED", v)
        self.assertIn(f"{UNACCOUNTED}: main is {fake}, the journal leaves {self.commits()[0]}", v["problems"])
        (out / "RUN.json").write_text(json.dumps({**rec, "final_main": None}, default=str), encoding="utf-8")
        (out / R.MANIFEST).write_text(json.dumps(R.evidence_manifest(out)), encoding="utf-8")
        v = verify(self.project, out)     # a record that names no main claims none: said, not verified
        self.assertEqual((v["verdict"], v["problems"]), ("VERIFIED", []), v)
        self.assertIn("no repo/ and no final_main: the record names no main, and no main is verified", v["notes"])

    def test_bundle_continue_reconciles_the_branch_not_a_name_that_shadows_it(self):
        """lineage.reconcile (`aisef bundle continue`) read `main` by its short name too."""
        from aisef2.app import lineage
        rec = self.execute()
        repo = self.tmp / "out" / "repo"
        moved = put_on_main(repo, "def add(a, b):\n    return a - b\n")
        git(repo, "update-ref", "refs/tags/main", rec["final_main"])
        got = lineage.reconcile(self.tmp / "out", self.journal().events, rec["final_main"], False)
        self.assertEqual([i["commit"] for i in got["unidentified"]], [moved])

    def test_R3_main_moved_after_the_last_commit_is_no_PASS_and_is_recorded_as_it_is(self):
        """A process the run left moves main after the story committed, before the record (X2 inside a grace)."""
        real, moved = R.sr.run_story, []

        def then_move(*a, **k):
            r = real(*a, **k)
            moved.append(put_on_main(self.tmp / "out" / "repo", "def add(a, b):\n    return a - b\n"))
            return r
        with mock.patch.object(R.sr, "run_story", then_move):
            rec = self.execute()
        self.assertEqual((rec["story_outcomes"], len(self.commits())), ({"S1": ["COMMIT"]}, 1))
        self.assertEqual(rec["delivery_verdict"], "FAIL")
        self.assertEqual(rec["final_main"], moved[0])
        self.assertIn(f"{UNACCOUNTED}: main is {moved[0]}, the journal leaves {self.commits()[0]}",
                      rec["delivery_blocked_by"])
        self.assert_not_delivered(rec)

    def test_V1_a_record_and_manifest_rewritten_to_a_main_the_journal_does_not_leave_are_refuted(self):
        """b2 of the X3 investigation: main moved after the run, RUN.json and EVIDENCE.json rewritten to match — VERIFIED
        without the anchor before; the journal now says where main is."""
        rec = self.execute()
        out = self.tmp / "out"
        anchor = R.anchor_in(out)
        new = put_on_main(out / "repo", "def add(a, b):\n    return a - b\n")
        (out / "RUN.json").write_text(json.dumps({**rec, "final_main": new}, default=str), encoding="utf-8")
        (out / R.MANIFEST).write_text(json.dumps(R.evidence_manifest(out)), encoding="utf-8")
        for given in (None, anchor):
            with self.subTest(anchor=given):
                v = verify(self.project, out, given)
                self.assertEqual(v["verdict"], "REFUTED", v)
                self.assertIn(f"{UNACCOUNTED}: main is {new}, the journal leaves {self.commits()[0]}", v["problems"])
                self.assertIn("the record says PASS; the journal re-derives FAIL", v["problems"])
        (out / "RUN.json").write_text(json.dumps({**rec, "final_main": None}, default=str), encoding="utf-8")
        (out / R.MANIFEST).write_text(json.dumps(R.evidence_manifest(out)), encoding="utf-8")
        v = verify(self.project, out)       # a record that names no main: not the main the journal leaves either
        self.assertEqual(v["verdict"], "REFUTED", v)
        self.assertIn(f"{UNACCOUNTED}: main is None, the journal leaves {self.commits()[0]}", v["problems"])

    def test_V1_a_merge_onto_a_main_the_developer_moved_is_no_PASS(self):
        """c2 of the X3 investigation: the developer session puts app/extra.py on main before the merge; the merge is
        made on it and re-proved — PASS, VERIFIED before — but its first parent is not the parent the story began at."""
        self.client_with(ADD, LAND_ON_MAIN)
        rec = self.execute()
        self.assertEqual(rec["story_outcomes"], {"S1": ["COMMIT"]})
        self.assertEqual(rec["delivery_verdict"], "FAIL")
        merged = self.commits()[0]
        self.assertEqual(rec["final_main"], merged)
        why = [b for b in rec["delivery_blocked_by"] if b.startswith("S1 committed")]
        self.assertEqual(why, [f"S1 committed {merged[:12]}, not the kernel's merge of a candidate its attempt proved "
                               f"onto the main it began at ({self.baseline[:12]})"])
        v = verify(self.project, self.tmp / "out")
        self.assertEqual((v["verdict"], v["delivery_verdict"]), ("REFUTED", "FAIL"), v)
        self.assertEqual(v["problems"], why)

    def test_V4_an_honest_run_verifies_and_says_what_VERIFIED_attests(self):
        rec = self.execute()
        self.assertEqual((rec["delivery_verdict"], rec["delivery_blocked_by"]), ("PASS", []))
        v = verify(self.project, self.tmp / "out", R.anchor_in(self.tmp / "out"))
        self.assertEqual((v["verdict"], v["problems"], v["delivery_verdict"]), ("VERIFIED", [], "PASS"))
        for said in ("final_main is the main the journal leaves", "evidence about the journaled revisions only",
                     "no probe runs", "nothing of a later HEAD", "V21-30", "refs/heads/main now - read by that full name",
                     "objects without replacement", "without repo/ only the journal is checked"):
            self.assertIn(said, v["scope"])


class MainProblems(unittest.TestCase):
    """`run.main_problems` on small repositories: commits made with git plumbing, events as the journal holds them."""

    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = pathlib.Path(t.name).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.B = self.commit({"a": "base"}, msg="baseline")
        self.C1 = self.commit({"a": "base", "s1": "1"}, self.B)
        self.M1 = self.commit({"a": "base", "s1": "1"}, self.B, self.C1, msg=f"merge {self.C1[:12]}")
        self.C2 = self.commit({"a": "base", "s1": "1", "s2": "2"}, self.M1)
        self.M2 = self.commit({"a": "base", "s1": "1", "s2": "2"}, self.M1, self.C2, msg=f"merge {self.C2[:12]}")

    def commit(self, files: dict, *parents: str, msg: str = "c") -> str:
        # bytes in, so no platform turns a line end into CRLF (a tree entry named "a\r", a blob that is not `v`)
        blobs = {k: subprocess.run([GIT, "-C", str(self.repo), "hash-object", "-w", "--stdin"], input=v.encode("utf-8"),
                                   capture_output=True, check=True).stdout.decode("utf-8").strip() for k, v in files.items()}
        tree = subprocess.run([GIT, "-C", str(self.repo), "mktree"], capture_output=True, check=True,
                              input="".join(f"100644 blob {b}\t{k}\n" for k, b in sorted(blobs.items())).encode("utf-8"),
                              ).stdout.decode("utf-8").strip()
        return git(self.repo, "commit-tree", tree, *[x for p in parents for x in ("-p", p)], "-m", msg)

    @staticmethod
    def story(s: str, parent: str, candidate: str, merged: str, *, commit: bool = True, end: bool = True) -> list[dict]:
        ev = [("story/begin", {"story_id": s, "parent": parent}), ("proof/verified", {"story_id": s, "candidate": candidate}),
              ("gate/check", {"check": f"{s}:merge", "passed": True, "detail": f"merged at {merged}"}),
              ("proof/verified", {"story_id": s, "candidate": merged})]
        ev += [("story/commit", {"story_id": s, "revision": merged})] if commit else []
        ev += [("story/end", {"story_id": s})] if end else []
        return [{"seq": 0, "type": t, "data": d} for t, d in ev]

    def problems(self, events: list[dict], final: str) -> list[str]:
        return R.main_problems(self.repo, events, self.B, final)

    def test_the_journal_s_own_chain_holds(self):
        two = self.story("S1", self.B, self.C1, self.M1) + self.story("S2", self.M1, self.C2, self.M2)
        self.assertEqual(self.problems(two, self.M2), [])
        self.assertEqual(self.problems([], self.B), [])                                  # nothing ran: the baseline
        retried = (self.story("S1", self.B, self.C1, self.commit({"x": "0"}, self.B, self.C1), commit=False)
                   + self.story("S1", self.B, self.C1, self.M1))                         # attempt 1 reverted, 2 committed
        self.assertEqual(self.problems(retried, self.M1), [])
        noop = [{"seq": 0, "type": "story/begin", "data": {"story_id": "S1", "parent": self.B}},
                {"seq": 1, "type": "story/commit", "data": {"story_id": "S1", "revision": self.B}}]   # a merge git made no commit for
        self.assertEqual(self.problems(noop, self.B), [])

    def test_any_other_commit_on_main_is_named(self):
        two = self.story("S1", self.B, self.C1, self.M1) + self.story("S2", self.M1, self.C2, self.M2)
        evil = self.commit({"a": "evil"}, self.M2)
        same = self.commit({"a": "base", "s1": "1", "s2": "2"}, self.M2, msg="same tree")   # (d): identity, not content
        for final in (evil, same, self.M1, self.C2):
            with self.subTest(final=final[:12]):
                self.assertEqual(self.problems(two, final), [f"{UNACCOUNTED}: main is {final}, the journal leaves {self.M2}"])
        self.assertEqual(len(self.problems(two, "not-a-sha")), 1)

    def test_a_story_that_began_or_merged_off_the_journal_s_main_is_named(self):
        moved = self.commit({"a": "base", "s1": "1", "x": "?"}, self.M1)                  # (f1): S2 began above S1's commit
        m2 = self.commit({"a": "base", "s1": "1", "x": "?", "s2": "2"}, moved, self.C2)
        got = self.problems(self.story("S1", self.B, self.C1, self.M1) + self.story("S2", moved, self.C2, m2), m2)
        self.assertEqual(got, [f"S2 began at {moved[:12]}, not at the main the journal leaves ({self.M1[:12]})"])
        dev = self.commit({"a": "base", "x": "?"}, self.B)                               # (c2): merged onto a moved main
        m1 = self.commit({"a": "base", "x": "?", "s1": "1"}, dev, self.C1)
        got = self.problems(self.story("S1", self.B, self.C1, m1), m1)
        self.assertEqual(got, [f"S1 committed {m1[:12]}, not the kernel's merge of a candidate its attempt proved onto "
                               f"the main it began at ({self.B[:12]})"])
        unproved = self.commit({"a": "base", "s1": "?"}, self.B)                         # a second parent never proved
        m1 = self.commit({"a": "base", "s1": "?"}, self.B, unproved)
        self.assertEqual(len(self.problems(self.story("S1", self.B, self.C1, m1), m1)), 1)

    def test_only_the_kernel_s_own_merge_of_a_story_never_ended_may_stand_past_the_last_commit(self):
        refused = self.story("S1", self.B, self.C1, self.M1, commit=False, end=False)    # refused after its merge
        self.assertEqual(self.problems(refused, self.M1), [])
        self.assertEqual(self.problems(refused, self.B), [])
        forged = self.commit({"a": "base", "s1": "1"}, self.B, self.C1, msg=f"merge {self.C1[:12]} ")   # not journaled
        self.assertEqual(len(self.problems(refused, forged)), 1)
        above = self.commit({"a": "evil"}, self.M1)
        self.assertEqual(len(self.problems(refused, above)), 1)
        ended = self.story("S1", self.B, self.C1, self.M1, commit=False)                # rolled back: its merge must go
        self.assertEqual(len(self.problems(ended, self.M1)), 1)
        then = refused + self.story("S2", self.M1, self.C2, self.M2)                     # a later story on it
        self.assertEqual(self.problems(then, self.M2), [])
        m0 = self.commit({"a": "base", "s1": "0"}, self.B, self.C1, msg="attempt 1")     # attempt 1's merge, reverted
        twice = (self.story("S1", self.B, self.C1, m0, commit=False)
                 + self.story("S1", self.B, self.C1, self.M1, commit=False, end=False))  # attempt 2 refused after its merge
        self.assertEqual(self.problems(twice, self.M1), [])
        self.assertEqual(len(self.problems(twice, m0)), 1)
        other = self.commit({"a": "base", "s1": "x"}, self.B)                             # a candidate attempt 2 never proved
        unproved = self.commit({"a": "base", "s1": "x"}, self.B, other)
        twice[-2:] = [{"seq": 0, "type": "gate/check", "data": {"check": "S1:merge", "passed": True,
                                                              "detail": f"merged at {unproved}"}}]
        self.assertEqual(len(self.problems(twice, unproved)), 1)

    def test_a_repository_that_would_show_a_reader_other_content_is_named(self):
        """Review (bypass) blocker 2 / major 3 / minor 4: a replace ref or a graft makes git in the run's repository show
        another commit for main; a HEAD that is not main makes a clone check out another branch."""
        two = self.story("S1", self.B, self.C1, self.M1) + self.story("S2", self.M1, self.C2, self.M2)
        self.assertEqual(self.problems(two, self.M2), [])
        evil = self.commit({"a": "evil"}, self.M1, self.C2)           # same parents: only its content differs
        git(self.repo, "update-ref", f"refs/replace/{self.M2}", evil)
        self.assertEqual(self.problems(two, self.M2), [f"the run's repository holds replace refs, so git there shows other "
                                                       f"content for the commits they name: refs/replace/{self.M2}"])
        git(self.repo, "update-ref", "-d", f"refs/replace/{self.M2}")
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/delivered")
        self.assertEqual(self.problems(two, self.M2), ["the run's repository HEAD is refs/heads/delivered, not "
                                                       "refs/heads/main: a clone of it checks out another commit than main"])
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        grafts = self.repo / ".git" / "info" / "grafts"
        grafts.parent.mkdir(exist_ok=True)
        grafts.write_text(f"{self.M2} {self.M1} {self.C2}\n", encoding="utf-8")
        self.assertEqual(self.problems(two, self.M2), ["the run's repository has a graft file (.git/info/grafts): git there "
                                                       "shows commits with parents they do not have"])

    def test_without_a_repository_only_the_journal_decides(self):
        two = self.story("S1", self.B, self.C1, self.M1) + self.story("S2", self.M1, self.C2, self.M2)
        self.assertEqual(R.main_problems(None, two, self.B, self.M2), [])
        self.assertEqual(R.main_problems(None, [], self.B, self.B), [])
        refused = self.story("S1", self.B, self.C1, self.M1, commit=False, end=False)
        self.assertEqual(R.main_problems(None, refused, self.B, self.M1), [])
        for final in (self.M1, self.C2, None, "0" * 40):
            with self.subTest(final=final):
                self.assertEqual(R.main_problems(None, two, self.B, final),
                                 [f"{UNACCOUNTED}: main is {final}, the journal leaves {self.M2}"])

    def test_the_kernel_reads_the_branch_and_a_sha_s_own_content(self):
        """Review (bypass) blockers 1 and 2, at the merger and the workspace: `main` shadowed by a tag, refs/main or
        $GIT_DIR/main is not the branch; a replace ref changes neither what is merged nor what is checked out."""
        from aisef2.orchestrate.workspace import GitMerger, GitWorkspace
        root = self.repo.parent
        (root / "merge").mkdir()
        (root / "ws").mkdir()
        merger = GitMerger(self.repo, "main", root / "merge")
        git(self.repo, "update-ref", "refs/heads/main", self.M1)
        for shadow in ("refs/tags/main", "refs/main", "main"):     # $GIT_DIR/main last: it stays (the branch is read)
            with self.subTest(shadow=shadow):
                if shadow == "main":
                    (self.repo / ".git" / "main").write_text(self.B + "\n", encoding="utf-8")
                else:
                    git(self.repo, "update-ref", shadow, self.B)
                self.assertEqual(merger.base(), self.M1)
                if shadow != "main":
                    git(self.repo, "update-ref", "-d", shadow)
        git(self.repo, "update-ref", "refs/heads/main", self.B)
        bad = self.commit({"a": "bad"}, self.B)
        git(self.repo, "update-ref", f"refs/replace/{self.C1}", bad)  # the candidate's SHA would show `bad`
        merged = merger.merge(self.C1).revision
        self.assertEqual(git(self.repo, "--no-replace-objects", "ls-tree", "--name-only", merged).split(), ["a", "s1"])
        ws = GitWorkspace(self.repo, root / "ws")
        co = ws.checkout("probe", self.B)
        self.addCleanup(co.release)
        git(self.repo, "update-ref", f"refs/replace/{merged}", self.commit({"a": "shown"}, self.B, self.C1))
        ws.move(co, merged)
        self.assertEqual(((co.path / "a").read_text(encoding="utf-8"), (co.path / "s1").exists()), ("base", True))


if __name__ == "__main__":
    unittest.main()
