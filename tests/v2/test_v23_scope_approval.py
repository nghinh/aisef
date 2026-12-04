"""Lane A (owner ruling 2026-12-03, Gate 1 controlled resumption, PRIORITY A): a human's approval of a bundle's scope.

A project bundle of format aisef-v2-project/2 loads only when a ScopeApproval by a named human binds its scope_hash —
the sha256 of the bundle's canonical JSON without its contract approvals and without the scope approval itself — so the
approval authenticates the exact scope (product_roots, each story's tests and depends_on, the plan, the facts, the
requirements document, name and description), and any edit after it is refused at load: by `aisef bundle lint`
(NOT_READY), `aisef grade`, `aisef run` and `--check` alike. A bundle of 2.2.0 (aisef-v2-project/1) carries no such
approval: it is read for identity only (`--verify`, CR-8) and as `migrate`'s input, never admitted.

Every case goes through a public entry: `aisef.cli.parser.main` (the console script's dispatcher, through
test_v23_grade's `cli`), `bundle.read` / `bundle.load`, `bundle_cli.load_for_release`, and test_app_run's ProductBase
for runs. The approvals here are made by test identities on the packaged examples; nothing here is the Owner's. Offline:
no network, no model, no client (ProductBase's client is a fake)."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import itertools
import json
import os
import pathlib
import shlex
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle as B  # noqa: E402
from aisef2.app import bundle_cli as BC  # noqa: E402
from aisef2.app import demo, tripwire  # noqa: E402
from aisef2.app import grade as G  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from aisef2.arch.enums import ObligationRole  # noqa: E402
from aisef2.plan.obligation import EXPECTED_AT_PARENT, Plan  # noqa: E402
from aisef2.product.approval import Requirement  # noqa: E402
from aisef2.product.contract import plain  # noqa: E402
from tests.v2 import test_app_run as A  # noqa: E402
from tests.v2.test_app_run import git  # noqa: E402
from tests.v2.test_v23_grade import branch, cli  # noqa: E402

GOOD = {"app/calc.py": demo.BODIES["correct"], "tests/__init__.py": "", "tests/test_add.py": demo.TEST}
OWNER = "human:owner"
STALE = "its scope changed after it was approved"
UNAPPROVED = "the bundle's scope is not approved"
_N = itertools.count(1)


def authored(tmp: pathlib.Path, example: str) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """(the repository, the bundle with its contracts approved, the bundle with its scope approved too), through the
    public commands: init, seal, approve (human:t), approve-scope (OWNER)."""
    home = tmp / example
    assert cli("bundle", "init", "--example", example, "--out", home)[0] == 0
    repo = home / "repo"
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    code, out, err = cli("bundle", "seal", home / "authoring.json", "--repo", repo, "--out", home / "bundle.json")
    assert code == 0, err
    cur = home / "bundle.json"
    for n, row in enumerate(json.loads(out)["to_approve"]):
        nxt = home / f"approved-{n}.json"
        assert cli("bundle", "approve", cur, "--contract", row["contract"], "--approver", "human:t", "--out", nxt)[0] == 0
        cur = nxt
    code, _, err = cli("bundle", "approve-scope", cur, "--approver", OWNER, "--out", home / "scoped.json")
    assert code == 0, err
    return repo, cur, home / "scoped.json"


def setUpModule() -> None:
    global T, W
    T = tempfile.TemporaryDirectory(prefix="aisef-scope-")
    tmp = pathlib.Path(T.name).resolve()
    W = {ex: authored(tmp, ex) for ex in ("calc-1-story", "calc-3-stories")}
    repo = W["calc-1-story"][0]
    branch(repo, "good", GOOD)
    branch(repo, "outside", {**GOOD, "README.md": "edited by the candidate\n"})


def tearDownModule() -> None:
    T.cleanup()


def doc(example: str = "calc-1-story", which: int = 2) -> dict:
    """A fresh copy of the example's bundle: 1 its contracts approved, 2 its scope approved too."""
    return json.loads(W[example][which].read_text(encoding="utf-8"))


def resealed(d: dict, **change) -> dict:
    """`d`'s plan with `change`, its plan_hash recomputed by the kernel (what anyone can do: it is a self-seal)."""
    p = B._plan(d["plan"])
    return plain(Plan.create(**{"id": p.id, "baseline": p.baseline, "obligations": p.obligations,
                                "plan_quality_policy": p.plan_quality_policy, **change}))


def relabeled(example: str = "calc-1-story") -> dict:
    """The scope-approved bundle downgraded to aisef-v2-project/1: the format relabelled, the scope approval dropped."""
    d = doc(example)
    d["format"] = B.FORMAT_1
    d.pop("scope_approval")
    return d


def out_dir(name: str) -> pathlib.Path:
    return pathlib.Path(T.name) / f"{name}-{next(_N)}"


class Base(unittest.TestCase):
    def write(self, d=None, *, text: str | None = None) -> pathlib.Path:
        p = pathlib.Path(T.name) / f"b{next(_N)}.json"
        p.write_text(json.dumps(d) if text is None else text, encoding="utf-8")
        return p

    def lint(self, d) -> tuple[int, dict | None, str]:
        code, out, err = cli("bundle", "lint", self.write(d))
        return code, (json.loads(out) if out.strip() else None), err

    def assertLintNotReady(self, d, needle: str) -> None:
        code, rep, err = self.lint(d)
        self.assertEqual((code, rep["verdict"]), (1, "NOT_READY"), err)
        self.assertIn(needle, json.dumps(rep["admission"]))

    def assertRefused(self, d, needle: str, cls=B.BundleError) -> B.BundleError:
        with self.assertRaises(cls) as cm:
            B.read(self.write(d))
        self.assertIn(needle, str(cm.exception))
        return cm.exception

    def assertStale(self, d) -> None:
        """Default expectation of an edit after the scope approval: load refuses it (ScopeUnapproved, stale), lint
        says NOT_READY (exit 1) with that refusal as its admission."""
        self.assertRefused(d, STALE, B.ScopeUnapproved)
        self.assertLintNotReady(d, STALE)


class Positive(Base):
    def test_P1_the_scope_approved_bundle_lints_READY_and_names_its_approver(self):
        for ex in W:
            with self.subTest(ex):
                code, out, err = cli("bundle", "lint", W[ex][2])
                rep = json.loads(out)
                self.assertEqual((code, rep["verdict"]), (0, "READY"), err)
                self.assertEqual(rep["scope"]["approval"]["approver"], OWNER)
                self.assertEqual(rep["scope"]["scope_hash"], B.scope_hash(doc(ex)))
                self.assertEqual(B.read(W[ex][2]).scope_approval.approver, OWNER)

    def test_P2_contract_approvals_alone_no_longer_admit(self):
        for ex in W:
            with self.subTest(ex):
                self.assertLintNotReady(doc(ex, 1), UNAPPROVED)
                self.assertRefused(doc(ex, 1), UNAPPROVED, B.ScopeUnapproved)

    def test_P3_grade_PASS_on_the_approved_bundle_and_the_record_names_the_approval(self):
        repo, _, scoped = W["calc-1-story"]
        out = out_dir("g-pass")
        code, _, err = cli("grade", "--project", scoped, "--repo", repo, "--head", "good", "--out", out)
        self.assertEqual(code, 0, err)
        rec = json.loads((out / G.RECORD).read_text(encoding="utf-8"))
        self.assertEqual(rec["delivery_verdict"], "PASS")
        d = doc()
        self.assertEqual(rec["scope"]["scope_hash"], B.scope_hash(d))
        self.assertEqual((rec["scope"]["approved_by"], rec["scope"]["approved_at"]),
                         (OWNER, d["scope_approval"]["approved_at"]))
        self.assertEqual(rec["scope"]["bound"], G.SCOPE_BOUND)

    def test_P4_the_file_s_layout_key_order_line_ends_and_escapes_are_not_the_scope(self):
        d = doc()
        text = json.dumps(dict(reversed(list(d.items()))), indent=4, ensure_ascii=True)
        for t in (text, text.replace("\n", "\r\n")):
            with self.subTest(crlf="\r\n" in t):
                p = self.write(text=t)
                self.assertEqual(B.scope_hash(json.loads(p.read_text(encoding="utf-8"))), d["scope_approval"]["scope_hash"])
                self.assertEqual(B.read(p).scope_approval, B.read(W["calc-1-story"][2]).scope_approval)

    def test_P5_the_scope_hash_is_the_canonical_json_of_all_but_the_approvals(self):
        for ex in W:
            d = doc(ex)
            rest = {k: v for k, v in d.items() if k not in ("approvals", "scope_approval")}
            mine = hashlib.sha256(json.dumps(rest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                                  .encode("utf-8")).hexdigest()
            self.assertEqual(B.scope_hash(d), mine)
            self.assertEqual(d["scope_approval"]["scope_hash"], mine)
            self.assertEqual(set(d) - set(rest), {"approvals", "scope_approval"})

    def test_P6_a_contract_approval_added_after_the_scope_approval_keeps_it(self):
        d = doc()
        d["approvals"].append({**d["approvals"][0], "approver": "human:second", "approved_at": 2.0})
        code, rep, err = self.lint(d)
        self.assertEqual((code, rep["verdict"]), (0, "READY"), err)
        self.assertEqual(len(B.read(self.write(d)).approvals), 2)

    def test_P7_the_demo_approves_its_scope_as_its_named_demo_owner(self):
        with tempfile.TemporaryDirectory(dir=T.name) as t:
            project, _ = demo.build(pathlib.Path(t))
        self.assertEqual(project.scope_approval.approver, demo.APPROVER)


class EveryBoundFieldInvalidates(Base):
    """One edit per part of the scope, made after the scope approval: the default expectation (assertStale)."""

    def test_N1_product_roots_is_refused_by_lint_load_check_and_grade(self):
        d = doc()
        d["product_roots"] = sorted(d["product_roots"] + ["README.md"])
        self.assertStale(d)
        p = self.write(d)
        repo = W["calc-1-story"][0]
        absent = pathlib.Path(T.name) / "absent-settings.json"
        code, out, err = cli("run", "--check", "--project", p, "--settings", absent, "--repo", repo)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("aisef run: refused: ", err)
        self.assertIn(STALE, err)
        self.assertNotIn("absent-settings", err)        # refused at the bundle: the settings were never reached
        g = out_dir("g-roots")
        code, out, err = cli("grade", "--project", p, "--repo", repo, "--head", "outside", "--out", g)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(STALE, err)
        self.assertFalse(g.exists())

    def test_N2_a_story_s_tests(self):
        cases = {"replaced": ["tests/other_test.py"], "emptied": [], "duplicated": ["tests/test_add.py"] * 2,
                 "backslash": ["tests\\test_add.py"]}
        for name, tests in cases.items():
            with self.subTest(name):
                d = doc()
                d["stories"]["S1"]["tests"] = tests
                self.assertStale(d)

    def test_N3_a_story_s_depends_on(self):
        d = doc("calc-3-stories")
        d["stories"]["S3"]["depends_on"] = []
        self.assertStale(d)

    def test_N4_the_baseline_moved_with_its_plan_hash_recomputed(self):
        d = doc()
        d["plan"] = resealed(d, baseline="0" * 40)
        self.assertStale(d)

    def test_N5_a_PRESERVE_obligation_and_its_fact_dropped_plan_hash_recomputed(self):
        d = doc("calc-3-stories")
        d["plan"] = resealed(d, obligations=tuple(o for o in B._plan(d["plan"]).obligations if o.criterion_id != "C-ADD-3"))
        d["facts"].pop("C-ADD-3")
        self.assertStale(d)

    def test_N6_a_role_changed_INTRODUCE_to_VERIFY_plan_hash_recomputed(self):
        d = doc()
        o = B._plan(d["plan"]).obligations[0]
        self.assertEqual(o.role, ObligationRole.INTRODUCE)
        d["plan"] = resealed(d, obligations=(dataclasses.replace(
            o, role=ObligationRole.VERIFY, expected_parent=EXPECTED_AT_PARENT[ObligationRole.VERIFY]),))
        self.assertStale(d)

    def test_N7_an_extra_key_in_the_plan_and_in_an_obligation(self):
        for where in ("plan", "obligation"):
            with self.subTest(where):
                d = doc()
                (d["plan"] if where == "plan" else d["plan"]["obligations"][0])["note"] = "inert today"
                self.assertEqual(B._plan(d["plan"]), B._plan(doc()["plan"]))      # the kernel's Plan does not see it
                self.assertStale(d)

    def test_N8_a_fact_s_text(self):
        returns = str(doc()["contracts"][0]["observable"]["returns"])
        for text in ("edited", f"add(2, 3) returns {returns}"):
            with self.subTest(text):
                d = doc()
                d["facts"]["C-ADD"]["clause_text"] = text
                self.assertStale(d)

    def test_N9_the_name_and_the_description(self):
        for k in ("name", "description"):
            with self.subTest(k):
                d = doc()
                d[k] += " edited"
                self.assertStale(d)

    def test_N10_the_requirements_document(self):
        for k, v in (("path", "app/requirements.md"), ("sha256", "ab" * 32)):
            with self.subTest(k):
                d = doc()
                d["requirements_document"][k] = v
                self.assertStale(d)

    def test_N11_an_uncited_sealed_requirement_appended(self):
        d = doc()
        d["requirements"].append(plain(Requirement.create(id="R-EXTRA", text="something nobody approved",
                                                          source="docs/requirements.md 9.9")))
        self.assertStale(d)

    def test_N13_a_scope_approval_transplanted_from_another_bundle(self):
        d = doc()
        d["scope_approval"] = doc("calc-3-stories")["scope_approval"]
        self.assertStale(d)


class OneSpellingPerScope(Base):
    """The scope is the parsed declaration as written: another order, spelling or duplicate is another scope, refused
    until approved (no normalization); the file's layout is not part of it; text with no UTF-8 form is refused."""

    def test_N12_reorder_and_duplicates_are_another_scope(self):
        cases = {
            "roots reordered": lambda d: d.__setitem__("product_roots", list(reversed(d["product_roots"]))),
            "a root duplicated": lambda d: d["product_roots"].append(d["product_roots"][0]),
            "a contract listed twice": lambda d: d["contracts"].append(copy.deepcopy(d["contracts"][0])),
            "a requirement listed twice": lambda d: d["requirements"].append(copy.deepcopy(d["requirements"][0])),
        }
        for name, edit in cases.items():
            with self.subTest(name):
                d = doc()
                edit(d)
                self.assertNotEqual(d, doc())
                with self.assertRaises(B.BundleError):
                    B.read(self.write(d))
                code, rep, err = self.lint(d)
                self.assertNotEqual(code, 0, err)

    def test_N20_a_duplicate_key_counts_by_its_last_occurrence_for_the_hash_and_the_loader_alike(self):
        d = doc()
        edited = json.dumps(sorted(d["product_roots"] + ["README.md"]))
        body = json.dumps(d)
        with self.assertRaises(B.ScopeUnapproved) as cm:     # the edited roots last: they are what loads, refused
            B.read(self.write(text=body[:-1] + ', "product_roots": ' + edited + "}"))
        self.assertIn(STALE, str(cm.exception))
        p = B.read(self.write(text='{"product_roots": ' + edited + ", " + body[1:]))   # the approved ones last
        self.assertEqual(p.product_roots, tuple(d["product_roots"]))

    def test_N24_text_with_no_UTF_8_form_is_a_bundle_problem_on_every_path(self):
        repo = W["calc-1-story"][0]
        edits = {"facts": lambda d: d["facts"]["C-ADD"].__setitem__("clause_text", "\ud800"),
                 "product_roots": lambda d: d.__setitem__("product_roots", ["app\ud800", "tests"]),
                 "description": lambda d: d.__setitem__("description", "a \udfff calculator")}
        for name, edit in edits.items():
            with self.subTest(name):
                d = doc()
                edit(d)
                p = self.write(d)                       # json.dumps escapes it: the file itself is ASCII
                with self.assertRaises(B.BundleError) as cm:
                    B.read(p)
                self.assertNotIsInstance(cm.exception, UnicodeError)
                self.assertIn("no UTF-8 form", str(cm.exception))
                code, out, err = cli("run", "--check", "--project", p, "--settings", pathlib.Path(T.name) / "none.json",
                                     "--repo", repo)
                self.assertEqual((code, out), (2, ""), err)
                self.assertNotIn("Traceback", err)
                g = out_dir("g-surrogate")
                self.assertEqual(cli("grade", "--project", p, "--repo", repo, "--head", "good", "--out", g)[0], 2)
                self.assertFalse(g.exists())
                self.assertEqual(cli("bundle", "lint", p)[0], 2)


class TheApproval(Base):
    def test_N14_a_null_approval_is_not_approved_and_a_missing_key_is_not_a_bundle(self):
        d = doc()
        d["scope_approval"] = None
        self.assertRefused(d, UNAPPROVED, B.ScopeUnapproved)
        self.assertLintNotReady(d, UNAPPROVED)
        d.pop("scope_approval")
        e = self.assertRefused(d, "holds exactly")
        self.assertNotIsInstance(e, B.ScopeUnapproved)

    # fix round (review-boundary D4): a padded, invisible or multi-line name, and the placeholder in any case, are no one
    BAD_APPROVERS = ("model:gpt", "agent:dev", "human:", "human:   ", "human:NAME", "Human:alice", "gpt",
                     "human:NAME ", "human:name", "human:alice ", " human:alice", "human:\u200b", "human:a\u200bb",
                     "human:a\nb", "human:a\u2028b", "human:\u00a0", "human:a\tb")

    def test_N15_only_a_named_human_approves_the_scope(self):
        for who in self.BAD_APPROVERS:
            with self.subTest(who):
                out = out_dir("scope-by")
                code, text, err = cli("bundle", "approve-scope", W["calc-1-story"][1], "--approver", who, "--out", out)
                self.assertEqual((code, text), (2, ""), err)
                self.assertFalse(out.exists())

    def test_N16_the_same_approvers_written_into_the_file_are_refused_as_a_bundle_problem(self):
        repo = W["calc-1-story"][0]
        for who in self.BAD_APPROVERS:
            with self.subTest(who):
                d = doc()
                d["scope_approval"]["approver"] = who
                e = self.assertRefused(d, "scope approval belongs to a human identity")
                self.assertNotIsInstance(e, B.ScopeUnapproved)
                self.assertNotEqual(self.lint(d)[0], 0)
                g = out_dir("g-approver")
                self.assertEqual(cli("grade", "--project", self.write(d), "--repo", repo, "--head", "good", "--out", g)[0], 2)
                self.assertFalse(g.exists())

    def test_N17_a_malformed_approval_is_refused_as_a_bundle_problem(self):
        cases = {"approved_at true": ("approved_at", True), "approved_at a string": ("approved_at", "1"),
                 "approved_at infinite": ("approved_at", float("inf")), "approved_at NaN": ("approved_at", float("nan")),
                 "scope_hash uppercase": ("scope_hash", None), "scope_hash 63": ("scope_hash", None)}
        for name, (k, v) in cases.items():
            with self.subTest(name):
                d = doc()
                h = d["scope_approval"]["scope_hash"]
                d["scope_approval"][k] = (h.upper() if name.endswith("uppercase") else h[:63]) if v is None else v
                e = self.assertRefused(d, "$.scope_approval")
                self.assertNotIsInstance(e, B.ScopeUnapproved)
        text = json.dumps(doc()).replace('"approved_at": ' + json.dumps(doc()["scope_approval"]["approved_at"]),
                                         '"approved_at": 1e999')
        self.assertIn("1e999", text)
        with self.assertRaises(B.BundleError) as cm:        # 1e999 reads as infinity
            B.read(self.write(text=text))
        self.assertNotIsInstance(cm.exception, B.ScopeUnapproved)
        for name, edit in (("extra", lambda sa: sa.__setitem__("note", "x")), ("missing", lambda sa: sa.pop("approved_at"))):
            with self.subTest(name):
                d = doc()
                edit(d["scope_approval"])
                e = self.assertRefused(d, "$.scope_approval: null, or an object of exactly")
                self.assertNotIsInstance(e, B.ScopeUnapproved)

    def test_N18_approve_scope_after_the_contracts_once_and_only_on_this_format(self):
        home = W["calc-1-story"][0].parent
        code, text, err = cli("bundle", "approve-scope", home / "bundle.json", "--approver", OWNER, "--out", out_dir("early"))
        self.assertEqual((code, text), (2, ""))
        self.assertIn("does not compile", err)
        code, text, err = cli("bundle", "approve-scope", W["calc-1-story"][2], "--approver", "human:other",
                              "--out", out_dir("twice"))
        self.assertEqual((code, text), (2, ""))
        self.assertIn("already approved", err)
        code, text, err = cli("bundle", "approve-scope", self.write(relabeled()), "--approver", OWNER, "--out", out_dir("v1"))
        self.assertEqual((code, text), (2, ""))
        self.assertIn("migrate", err)

    def test_the_command_prints_what_was_approved(self):
        out = out_dir("printed")
        code, text, err = cli("bundle", "approve-scope", W["calc-3-stories"][1], "--approver", OWNER, "--out", out)
        self.assertEqual(code, 0, err)
        printed, d = json.loads(text), json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((printed["written"], printed["by"]), (str(out), OWNER))
        scope = printed["approved_scope"]
        self.assertEqual(scope["scope_hash"], d["scope_approval"]["scope_hash"])
        self.assertEqual(scope["scope_hash"], B.scope_hash(d))
        for k in ("name", "description", "requirements_document", "product_roots", "stories"):
            self.assertEqual(scope[k], d[k], k)
        self.assertEqual(scope["plan"], {"id": d["plan"]["id"], "baseline": d["plan"]["baseline"],
                                         "plan_hash": d["plan"]["plan_hash"], "obligations": len(d["plan"]["obligations"])})
        self.assertIsNone(printed["replaced"])      # nothing was approved before

    def test_N29_a_name_with_a_line_break_cannot_forge_a_line_of_the_refusal(self):
        d = doc()
        d["product_roots"] = sorted(d["product_roots"] + ["docs"])
        d["scope_approval"]["approver"] = "human:owner\naisef run: check passed (READY)"
        code, out, err = cli("run", "--check", "--project", self.write(d), "--settings", pathlib.Path(T.name) / "none.json",
                             "--repo", W["calc-1-story"][0])
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("scope approval belongs to a human identity", err)
        d["scope_approval"]["approver"] = OWNER     # a stale approval's refusal quotes its approver
        self.assertIn(f"by {OWNER!r} binds", str(self.assertRefused(d, STALE, B.ScopeUnapproved)))

    def test_N30_approving_over_a_stale_approval_says_which_one_it_replaced(self):
        d = doc()
        old = d["scope_approval"]
        d["product_roots"] = sorted(d["product_roots"] + ["docs"])
        out = out_dir("replaced")
        code, text, err = cli("bundle", "approve-scope", self.write(d), "--approver", "human:other", "--out", out)
        self.assertEqual(code, 0, err)
        printed = json.loads(text)
        self.assertEqual(printed["replaced"], old)
        self.assertEqual(printed["approved_scope"]["scope_hash"], B.scope_hash(d))
        self.assertNotEqual(printed["approved_scope"]["scope_hash"], old["scope_hash"])
        self.assertEqual(B.read(out).scope_approval.approver, "human:other")


class ResealAndMigrate(Base):
    def test_N19_seal_never_carries_the_scope_approval_and_an_old_one_does_not_bind_a_moved_baseline(self):
        repo, _, scoped = W["calc-1-story"]
        with tempfile.TemporaryDirectory(dir=T.name) as t:
            clone = pathlib.Path(t) / "repo"
            git(t, "clone", "-q", str(repo), str(clone))
            (clone / "NOTE.txt").write_text("moved\n", encoding="utf-8")
            git(clone, "add", "-A")
            git(clone, "commit", "-q", "-m", "moved")
            out = pathlib.Path(t) / "resealed.json"
            code, _, err = cli("bundle", "seal", repo.parent / "authoring.json", "--repo", clone,
                               "--keep-approvals-from", scoped, "--out", out)
            self.assertEqual(code, 0, err)
            d = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((d["format"], d["scope_approval"]), (B.FORMAT, None))
        self.assertEqual(d["approvals"], doc()["approvals"])      # the contract approvals still bind: kept
        self.assertRefused(d, UNAPPROVED, B.ScopeUnapproved)
        d["scope_approval"] = doc()["scope_approval"]
        self.assertRefused(d, STALE, B.ScopeUnapproved)

    @unittest.skipUnless(os.name == "posix", "the printed commands are split as a POSIX shell splits them")
    def test_N23_migrate_writes_a_candidate_whose_scope_no_one_approved_and_its_printed_chain_approves_it(self):
        for name, src in (("approved /2", W["calc-1-story"][2]), ("relabelled /1", self.write(relabeled()))):
            with self.subTest(name):
                before = src.read_bytes()
                out = out_dir("migrated") / "candidate.json"
                out.parent.mkdir()
                code, text, err = cli("bundle", "migrate", src, "--out", out)
                self.assertEqual(code, 0, err)
                self.assertEqual(src.read_bytes(), before)
                report, d = json.loads(text), json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual((d["format"], d["scope_approval"]), (B.FORMAT, None))
                self.assertFalse(report["candidate"]["loads"])
                self.assertEqual(report["needs_owner_scope_approval"]["scope_hash"], B.scope_hash(d))
                with self.assertRaises(B.ScopeUnapproved):
                    B.read(out)
                rows = (report["needs_owner_reapproval"] or {}).get("contracts", [])
                scope = report["needs_owner_scope_approval"]
                self.assertIn(f"--approver {BC.PLACEHOLDER}", scope["command"])
                for command in [r["command"] for r in rows] + [scope["command"]]:
                    argv = [OWNER if w == BC.PLACEHOLDER else w for w in shlex.split(command)]
                    self.assertEqual(argv[0], "aisef")
                    code, _, err = cli(*argv[1:])
                    self.assertEqual(code, 0, err)
                self.assertEqual(scope["then"], f"aisef bundle lint {BC._shell_word(scope['writes'])}")
                code, text, err = cli(*shlex.split(scope["then"])[1:])
                self.assertEqual((code, json.loads(text)["verdict"]), (0, "READY"), err)


class Versioning(Base):
    def test_N21_a_downgrade_to_format_1_is_read_for_identity_only(self):
        d = relabeled()
        self.assertRefused(d, "carries no human approval of its scope")
        p, repo = self.write(d), W["calc-1-story"][0]
        for command in ("lint", "explain"):
            code, _, err = cli("bundle", command, p)
            self.assertEqual(code, 2, (command, err))
            self.assertIn("migrate", err)
        g = out_dir("g-downgrade")
        self.assertEqual(cli("grade", "--project", p, "--repo", repo, "--head", "good", "--out", g)[0], 2)
        self.assertFalse(g.exists())
        code, _, err = cli("run", "--check", "--project", p, "--settings", pathlib.Path(T.name) / "none.json", "--repo", repo)
        self.assertEqual(code, 2, err)
        self.assertIn("carries no human approval of its scope", err)
        cont = out_dir("continued")
        code, _, err = cli("bundle", "continue", p, "--from-run", out_dir("no-run"), "--out", cont)
        self.assertEqual(code, 2, err)
        self.assertIn("carries no human approval of its scope", err)
        self.assertFalse(cont.exists())
        project = BC.load_for_release(d, "2.2.0")
        self.assertIsNone(project.scope_approval)
        self.assertNotEqual(project.digest, B.read(W["calc-1-story"][2]).digest)

    def test_N22_a_format_1_document_relabelled_format_2_is_refused(self):
        d = relabeled()
        d["format"] = B.FORMAT
        for approval, needle in ((None, UNAPPROVED),
                                 ({"scope_hash": "ab" * 32, "approver": OWNER, "approved_at": 1.0}, STALE)):
            with self.subTest(approval=approval):
                self.assertRefused({**d, "scope_approval": approval}, needle, B.ScopeUnapproved)

    def test_the_2_2_0_bundle_still_loads_for_identity_and_is_never_admitted(self):
        data = json.loads((ROOT / "tests/v2/fixtures/historical_v22/process_effect/project.json").read_text(encoding="utf-8"))
        self.assertEqual(data["format"], B.FORMAT_1)
        project = BC.load_for_release(data, "2.2.0")
        self.assertEqual((project.digest[:12], project.scope_approval), ("a716967a1360", None))
        with self.assertRaises(B.BundleError):
            B.load(data)

    def test_N25_the_tripwire_knows_a_bundle_of_this_format(self):
        project = B.read(W["calc-1-story"][2])
        self.assertTrue(tripwire._bundle_hit(W["calc-1-story"][2].read_text(encoding="utf-8"), project))


@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class Runs(A.ProductBase):
    def run_cli(self, *argv) -> tuple[int, dict | None, str]:
        code, out, err = cli("run", *argv)
        return code, (json.loads(out) if out.strip() else None), err

    def test_P8_a_run_of_the_approved_bundle_verifies(self):
        self.assertEqual(self.execute()["delivery_verdict"], "PASS")
        p = self.tmp / "project.json"
        p.write_text(json.dumps(A.project_bundle(self.baseline)), encoding="utf-8")
        self.assertEqual(B.read(p).digest, self.project.digest)
        code, v, err = self.run_cli("--verify", "--project", p, "--out", self.tmp / "out")
        self.assertEqual((code, v["verdict"]), (0, "VERIFIED"), err)

    def test_N26_a_project_with_no_scope_approval_is_never_run_or_graded(self):
        d = A.project_bundle(self.baseline)
        d["format"] = B.FORMAT_1
        d.pop("scope_approval")
        project = BC.load_for_release(d, "2.2.0")
        self.assertIsNone(project.scope_approval)
        out = self.tmp / "n26-run"
        with self.assertRaisesRegex(R.RunRefused, "no human approval of its scope"):
            R.execute(project, self.settings, self.tmp / "source", out, client_exe=str(self.client),
                      cals=A.calibrations(), transport=A.provider())
        self.assertFalse(out.exists())
        out = self.tmp / "n26-grade"
        with self.assertRaisesRegex(R.RunRefused, "no human approval of its scope"):
            G.grade(project, self.tmp / "source", "main", out)
        self.assertFalse(out.exists())

    def test_N27_verify_against_an_edited_or_downgraded_bundle_never_says_VERIFIED(self):
        self.assertEqual(self.execute()["delivery_verdict"], "PASS")
        d = A.project_bundle(self.baseline)
        edited = self.tmp / "edited.json"
        edited.write_text(json.dumps({**d, "product_roots": sorted(d["product_roots"] + ["README.md"])}), encoding="utf-8")
        code, v, err = self.run_cli("--verify", "--project", edited, "--out", self.tmp / "out")
        self.assertEqual((code, v), (2, None), err)
        self.assertIn(STALE, err)
        down = {k: v for k, v in d.items() if k != "scope_approval"} | {"format": B.FORMAT_1}
        p = self.tmp / "down.json"
        p.write_text(json.dumps(down), encoding="utf-8")
        code, v, err = self.run_cli("--verify", "--project", p, "--out", self.tmp / "out")
        self.assertNotEqual(code, 0, err)
        self.assertNotEqual(v["verdict"], "VERIFIED")
        note = [n for n in v["notes"] if "carries no human approval of its product scope" in n]
        self.assertEqual(len(note), 1, v["notes"])
        self.assertNotIn("VERIFIED", note[0])       # fix round (review-boundary D5): on any verdict, the note claims none
        self.assertTrue(any("CR-8" in n and "release 2.2.0" in n for n in v["notes"]), v["notes"])


if __name__ == "__main__":
    unittest.main()
