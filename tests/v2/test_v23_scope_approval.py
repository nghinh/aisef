"""Lane A (Owner ruling 2026-12-04 §3, A-Q4: cryptographic signatures): a human's SIGNED approval of a bundle's scope.

A project bundle of format aisef-v2-project/2 loads only when a scope approval binds it — its payload names the bundle
format, the bundle_hash (the sha256 of the canonical JSON of every key but the approval, contract approvals included),
the product_roots explicitly, the approver and the fingerprint of the key that signed — and runs, grades, lints READY
or VERIFIES only once that approval's Ed25519 signature is authenticated against the trust anchor the operator gives as
values (`--trusted-approver human:<name>=<public key>`). A self-declared `human:` string is no longer an approval; a
bundle of 2.2.0 (aisef-v2-project/1) is read for identity only (`--verify`, CR-8) and as `migrate`'s input.

Every case goes through a public entry: `aisef.cli.parser.main` (through test_v23_grade's `cli`), `scope_signature`,
`bundle.read` / `bundle.load`, `bundle_cli.load_for_release`, `run.execute`, `grade.grade`, `verify`, and
test_app_run's ProductBase for runs. Every key here is TEST-ONLY (tests/v2/scope_keys.py: drawn per process; the
"attacker" keys are drawn here); nothing is the Owner's. Offline: no network, no model, no client.

Backend: what signs needs `cryptography` (skipped without it, and `BackendPolicy` fails under CI then). The refusals of
trust values, of shapes, of a missing backend and the static custody scan run everywhere, on documents whose approval
is fabricated with the stdlib (a random key and signature: they bind, they never authenticate)."""

from __future__ import annotations

import ast
import base64
import copy
import hashlib
import io
import itertools
import json
import os
import pathlib
import secrets
import shlex
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle as B  # noqa: E402
from aisef2.app import bundle_cli as BC  # noqa: E402
from aisef2.app import cli as RC  # noqa: E402
from aisef2.app import demo, tripwire  # noqa: E402
from aisef2.app import grade as G  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from aisef2.app import scope_signature as SS  # noqa: E402
from aisef2.app.verify import verify  # noqa: E402
from aisef2.journal import sign  # noqa: E402
from aisef2.plan.obligation import Plan  # noqa: E402
from aisef2.product.approval import Requirement  # noqa: E402
from aisef2.product.contract import plain  # noqa: E402
from tests.v2 import scope_keys  # noqa: E402
from tests.v2 import test_app_run as A  # noqa: E402
from tests.v2.test_app_run import git  # noqa: E402
from tests.v2.test_v23_grade import branch, cli  # noqa: E402

try:
    from cryptography.hazmat.primitives.asymmetric import ed25519
    HAVE_BACKEND = True
except ImportError:
    HAVE_BACKEND = False
needs_backend = unittest.skipUnless(HAVE_BACKEND, "signing needs the 'cryptography' package")
#: every module of the backend's import chain, so a sys.modules=None patch defeats the from-import's cache
_CHAIN = {name: None for name in (
    "cryptography", "cryptography.hazmat", "cryptography.hazmat.primitives",
    "cryptography.hazmat.primitives.asymmetric", "cryptography.hazmat.primitives.asymmetric.ed25519")}

GOOD = {"app/calc.py": demo.BODIES["correct"], "tests/__init__.py": "", "tests/test_add.py": demo.TEST}
OWNER = "human:owner"
STALE = "the bundle changed after it was signed"
UNAPPROVED = "the bundle's scope is not approved"
UNAUTH = "not authenticated"
_N = itertools.count(1)
#: the 7 small-order y encodings (libsodium's list), each also with the x sign bit set: 14 keys anyone can forge under
SMALL_ORDER = sorted(SS._SMALL_ORDER) + [e[:62] + format(int(e[62:], 16) | 0x80, "02x") for e in sorted(SS._SMALL_ORDER)]
#: the approver-name rule: no `human:` prefix, a padded, blank, invisible or multi-line name, and the placeholder in any
#: case, are no one (7a964f76's N15/N16 list, ported to the signed approval: fix round of the compat review, 2026-12-04)
BAD_APPROVERS = ("model:gpt", "agent:dev", "human:", "human:   ", "human:NAME", "Human:alice", "gpt",
                 "human:NAME ", "human:name", "human:alice ", " human:alice", "human:\u200b", "human:a\u200bb",
                 "human:a\nb", "human:a\u2028b", "human:\u00a0", "human:a\tb")
NO_ONE = "scope approval belongs to a human identity"


def owner_trust() -> list[str]:
    return scope_keys.trusted(OWNER)


def owner_anchor() -> SS.Trust:
    """The owner's trust anchor: the TEST-ONLY key; without the backend (no key can be derived), any well-formed key —
    what is refused then is refused before any signature is checked."""
    return scope_keys.trust(OWNER) if HAVE_BACKEND else SS.trust_of([f"{OWNER}={'ab' * 32}"])


def authored(tmp: pathlib.Path, example: str) -> tuple[pathlib.Path, pathlib.Path]:
    """(the repository, the bundle with its contracts approved) through the public commands: init, seal, approve."""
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
    return repo, cur


def setUpModule() -> None:
    global T, W, KEY
    T = tempfile.TemporaryDirectory(prefix="aisef-scope-")
    tmp = pathlib.Path(T.name).resolve()
    W = {}
    KEY = None
    for ex in ("calc-1-story", "calc-3-stories"):
        repo, approved = authored(tmp, ex)
        signed = None
        if HAVE_BACKEND:
            KEY = KEY or scope_keys.key_file(tmp)
            signed = tmp / ex / "signed.json"
            code, _, err = cli("bundle", "sign-scope", approved, "--approver", OWNER, "--key", KEY, "--out", signed)
            assert code == 0, err
        W[ex] = (repo, approved, signed)
    branch(W["calc-1-story"][0], "good", GOOD)
    branch(W["calc-1-story"][0], "outside", {**GOOD, "README.md": "edited by the candidate\n"})


def tearDownModule() -> None:
    T.cleanup()


def doc(example: str = "calc-1-story", which: int = 2) -> dict:
    """A fresh copy of the example's bundle: 1 its contracts approved, 2 its scope signed too (needs the backend)."""
    return json.loads(W[example][which].read_text(encoding="utf-8"))


def fabricated(d: dict, approver: str = OWNER, pub: str | None = None) -> dict:
    """`d` (unsigned) with an approval that BINDS it — the stdlib computes its bundle_hash — under the key `pub` (or a
    random one) and a random signature: it loads, and never authenticates. No backend needed."""
    d = {**d, "scope_approval": None}
    payload = {"format": B.SCOPE_FORMAT, "bundle_format": B.FORMAT, "bundle_hash": B.bundle_hash(d),
               "product_roots": list(d["product_roots"]), "approver": approver,
               "key_fingerprint": sign.fingerprint(pub or secrets.token_hex(32)), "approved_at": 1}
    s = secrets.randbelow(2 ** 252).to_bytes(32, "little")     # s < L: reaches the curve (s >= L is refused before it)
    return {**d, "scope_approval": {"payload": payload, "signature": secrets.token_hex(32) + s.hex()}}


def resealed(d: dict, **change) -> dict:
    p = B._plan(d["plan"])
    return plain(Plan.create(**{"id": p.id, "baseline": p.baseline, "obligations": p.obligations,
                                "plan_quality_policy": p.plan_quality_policy, **change}))


def relabeled(d: dict) -> dict:
    """`d` downgraded to aisef-v2-project/1: the format relabelled, the scope approval dropped."""
    return {k: v for k, v in d.items() if k != "scope_approval"} | {"format": B.FORMAT_1}


def attacker() -> sign.Keypair:
    return sign.generate()      # TEST-ONLY: a key the operator never trusts


def out_dir(name: str) -> pathlib.Path:
    return pathlib.Path(T.name) / f"{name}-{next(_N)}"


class Base(unittest.TestCase):
    def write(self, d=None, *, text: str | None = None) -> pathlib.Path:
        p = pathlib.Path(T.name) / f"b{next(_N)}.json"
        p.write_text(json.dumps(d) if text is None else text, encoding="utf-8")
        return p

    def lint(self, d, *trust) -> tuple[int, dict | None, str]:
        code, out, err = cli("bundle", "lint", self.write(d), *trust)
        return code, (json.loads(out) if out.strip() else None), err

    def assertLintNotReady(self, d, needle: str, *trust) -> None:
        code, rep, err = self.lint(d, *trust)
        self.assertEqual((code, rep["verdict"]), (1, "NOT_READY"), err)
        self.assertIn(needle, json.dumps(rep["admission"]))

    def assertRefused(self, d, needle: str, cls=B.BundleError, *, trust=None) -> B.BundleError:
        with self.assertRaises(cls) as cm:
            SS.read(self.write(d), trust or owner_anchor())
        self.assertIn(needle, str(cm.exception))
        return cm.exception

    def assertNeverAdmitted(self, d, needle: str) -> None:
        """Refused on every admission path with the owner's trust: load+authenticate, lint, run --check, grade."""
        p, repo = self.write(d), W["calc-1-story"][0]
        with self.assertRaises(B.BundleError) as cm:
            SS.read(p, scope_keys.trust(OWNER))
        self.assertIn(needle, str(cm.exception))
        code, rep, err = self.lint(d, *owner_trust())
        self.assertNotEqual(code, 0, err)
        code, out, err = cli("run", "--check", "--project", p, "--settings", pathlib.Path(T.name) / "none.json",
                             "--repo", repo, *owner_trust())
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(needle, err)
        self.assertNotIn("Traceback", err)
        g = out_dir("g")
        code, out, err = cli("grade", "--project", p, "--repo", repo, "--head", "good", "--out", g, *owner_trust())
        self.assertEqual((code, out, g.exists()), (2, "", False), err)
        self.assertIn(needle, err)


class BackendPolicy(unittest.TestCase):
    def test_ci_never_skips_the_signed_scope_tests(self):
        if os.environ.get("CI") and not HAVE_BACKEND:
            self.fail("CI must install the signing backend: the signed scope tests were about to be skipped")


@needs_backend
class Positive(Base):
    def test_SP1_sign_scope_writes_a_bundle_that_lints_READY_under_the_owner_s_key_and_never_echoes_the_key(self):
        out = out_dir("sp1")
        code, text, err = cli("bundle", "sign-scope", W["calc-3-stories"][1], "--approver", OWNER, "--key", KEY,
                              "--out", out)
        self.assertEqual(code, 0, err)
        printed = json.loads(text)
        self.assertEqual((printed["written"], printed["approver"], printed["public_key"]),
                         (str(out), OWNER, scope_keys.public_key()))
        self.assertEqual(printed["key_fingerprint"], sign.fingerprint(scope_keys.public_key()))
        self.assertIsNone(printed["replaced"])
        self.assertIn("review policy", printed["not_bound"])
        d = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(printed["signed_scope"]["bundle_hash"], B.bundle_hash(d))
        for line in KEY.read_text(encoding="ascii").splitlines()[1:-1]:
            self.assertNotIn(line, text + err)
        code, rep, err = self.lint(d, *owner_trust())
        self.assertEqual((code, rep["verdict"]), (0, "READY"), err)
        self.assertIn(OWNER, rep["scope"]["trusted_by"])
        self.assertEqual(SS.read(out, scope_keys.trust(OWNER)).scope_approval.approver, OWNER)

    def test_SP2_grade_PASS_and_the_record_names_the_signature_and_the_anchor(self):
        repo, _, signed = W["calc-1-story"]
        out = out_dir("g-pass")
        code, text, err = cli("grade", "--project", signed, "--repo", repo, "--head", "good", "--out", out, *owner_trust())
        self.assertEqual(code, 0, err)
        rec = json.loads((out / G.RECORD).read_text(encoding="utf-8"))
        self.assertEqual(rec["delivery_verdict"], "PASS")
        # fix round (attack review F2, F3): the printed verdict names the signer, the key and the anchor too, and what
        # the record states never passes an invoker's anchor off as the Owner's check
        self.assertEqual(json.loads(text)["scope"], rec["scope"])
        self.assertIn("it is the Owner's only when the Owner runs `aisef grade` with its own --trusted-approver value",
                      rec["scope"]["bound"])
        d, fpr = doc(), sign.fingerprint(scope_keys.public_key())
        self.assertEqual((rec["scope"]["bundle_hash"], rec["scope"]["approved_by"], rec["scope"]["key_fingerprint"]),
                         (B.bundle_hash(d), OWNER, fpr))
        self.assertIn(fpr[:16], rec["scope"]["trusted_by"])
        self.assertEqual((rec["scope"]["bound"], rec["authenticity"]), (G.SCOPE_BOUND, G.AUTHENTICITY))

    def test_SP4_the_file_s_layout_key_order_line_ends_and_escapes_are_not_what_is_signed(self):
        d = doc()
        text = json.dumps(dict(reversed(list(d.items()))), indent=4, ensure_ascii=True)
        for t in (text, text.replace("\n", "\r\n")):
            with self.subTest(crlf="\r\n" in t):
                p = SS.read(self.write(text=t), scope_keys.trust(OWNER))
                self.assertEqual(p.scope_approval, SS.read(W["calc-1-story"][2], scope_keys.trust(OWNER)).scope_approval)

    def test_SP5_the_signed_bytes_are_the_stdlib_formulas_and_an_independent_verifier_accepts_them(self):
        for ex in W:
            d = doc(ex)
            rest = {k: v for k, v in d.items() if k != "scope_approval"}
            mine = hashlib.sha256(json.dumps(rest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                                  .encode("utf-8")).hexdigest()
            payload = d["scope_approval"]["payload"]
            self.assertEqual((B.bundle_hash(d), payload["bundle_hash"]), (mine, mine))
            self.assertIn("approvals", rest)        # contract approvals are inside what is signed
            message = b"aisef-v2-scope-approval/1\n" + json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.assertEqual(SS.message(payload), message)
            ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(scope_keys.public_key())).verify(
                bytes.fromhex(d["scope_approval"]["signature"]), message)       # raises if it does not verify

    def test_SP6_show_prints_the_whole_bundle_that_would_be_signed_and_writes_nothing(self):
        before = set(os.listdir(T.name))
        code, text, err = cli("bundle", "sign-scope", W["calc-1-story"][1], "--approver", OWNER, "--show")
        self.assertEqual(code, 0, err)
        shown, d = json.loads(text), doc(which=1)
        self.assertEqual(shown["signs"], {k: v for k, v in d.items() if k != "scope_approval"})
        self.assertEqual(shown["bundle_hash"], B.bundle_hash(d))
        self.assertEqual(set(os.listdir(T.name)), before)
        for extra in (("--key", KEY), ("--out", out_dir("show"))):
            with self.subTest(extra=extra[0]):
                code, _, err = cli("bundle", "sign-scope", W["calc-1-story"][1], "--approver", OWNER, "--show", *extra)
                self.assertEqual(code, 2, err)

    def test_SP7_the_demo_signs_with_a_throwaway_key_it_trusts_alone_and_says_so(self):
        with tempfile.TemporaryDirectory(dir=T.name) as t:
            project, _ = demo.build(pathlib.Path(t))
        self.assertEqual((project.scope_approval.approver, project.scope_trusted_by), (demo.APPROVER, demo.DEMO_TRUST))
        self.assertNotEqual(project.scope_approval.key_fingerprint, sign.fingerprint(scope_keys.public_key()))
        out = io.StringIO()
        with mock.patch.object(demo, "run_demo", return_value=[{"project": "calc"}]), mock.patch("sys.stdout", out):
            self.assertEqual(demo.main([]), 0)
        self.assertIn(demo.DISCLOSURE, out.getvalue())

    def test_SP8_of_several_trusted_approvers_the_one_whose_key_signed_is_used(self):
        other = attacker().pubkey_hex
        code, rep, err = self.lint(doc(), "--trusted-approver", f"human:alice={other}", *owner_trust())
        self.assertEqual((code, rep["verdict"]), (0, "READY"), err)


class TrustValues(unittest.TestCase):
    """The anchor is values on the command line, each refused unless it names one human and one real key. No backend."""

    def test_SN16_each_malformed_or_ambiguous_trusted_approver_value_is_refused(self):
        k1, k2 = "ab" * 32, "cd" * 32
        cases = {"no value": [], "no =": ["human:owner"], "short key": [f"{OWNER}={k1[:62]}"],
                 "uppercase key": [f"{OWNER}={k1.upper()}"], "a fingerprint-length non-hex": [f"{OWNER}={'zz' * 32}"],
                 "not human": [f"model:x={k1}"], "the placeholder name": [f"human:NAME={k1}"],
                 "the placeholder key": [BC.PLACEHOLDER_TRUST], "padded name": [f"human:owner ={k1}"],
                 "one key, two names": [f"{OWNER}={k1}", f"human:alice={k1}"],
                 "one name, two keys": [f"{OWNER}={k1}", f"{OWNER}={k2}"]}
        cases |= {f"small-order {e[:8]}..{e[-2:]}": [f"{OWNER}={e}"] for e in SMALL_ORDER}
        for name, values in cases.items():
            with self.subTest(name):
                with self.assertRaises(B.BundleError):
                    SS.trust_of(values)
                argv = [x for v in values for x in ("--trusted-approver", v)]
                code, out, err = cli("run", "--check", "--project", pathlib.Path(T.name) / "none.json", "--settings",
                                     pathlib.Path(T.name) / "none.json", "--repo", T.name, *argv)
                self.assertEqual((code, out), (2, ""), err)
                self.assertNotIn("Traceback", err)
        self.assertIn("=", SS.trust_of([f"human:a=b={k1}"]).keys[sign.fingerprint(k1)][0])     # split at the last "="
        self.assertEqual(len(SMALL_ORDER), 14)

    @needs_backend
    def test_SN16b_the_small_order_blocklist_is_exactly_the_keys_a_forgery_from_public_data_verifies_under(self):
        identity_r, forged = (1).to_bytes(32, "little"), bytes(32)
        for e in SMALL_ORDER:
            with self.subTest(e[:8]):
                hits = sum(sign.verify(e, b"m%d" % i, (identity_r + forged).hex()) for i in range(32))
                self.assertGreater(hits, 0, "a small-order key nobody can forge under is blocked for no reason")
        self.assertEqual(sum(sign.verify(scope_keys.public_key(), b"m%d" % i, (identity_r + forged).hex())
                             for i in range(32)), 0)


class Shapes(Base):
    """What `load` refuses before any signature is checked: no backend needed (fabricated approvals)."""

    def test_SN11_fields_of_the_approval_are_exact_and_the_unsigned_shape_is_gone(self):
        base = fabricated(doc(which=1))
        cases = {"payload extra key": lambda sa: sa["payload"].__setitem__("public_key", "ab" * 32),
                 "payload missing key": lambda sa: sa["payload"].pop("approved_at"),
                 "approval extra key": lambda sa: sa.__setitem__("public_key", "ab" * 32),
                 "approval missing signature": lambda sa: sa.pop("signature")}
        for name, edit in cases.items():
            with self.subTest(name):
                d = copy.deepcopy(base)
                edit(d["scope_approval"])
                e = self.assertRefused(d, "$.scope_approval")
                self.assertNotIsInstance(e, B.ScopeUnapproved)
        old = {**base, "scope_approval": {"scope_hash": "ab" * 32, "approver": OWNER, "approved_at": 1.0}}     # 7a964f76's
        self.assertNotIsInstance(self.assertRefused(old, "exactly payload and signature"), B.ScopeUnapproved)
        self.assertIsNone(B.load(base).scope_trusted_by)        # it binds: load admits it, nothing authenticated it

    def test_SN10_SN12_SN13_malformed_values_are_bundle_problems(self):
        base = fabricated(doc(which=1))
        cases = {"signature uppercase": ("signature", lambda s: s.upper()), "signature 127": ("signature", lambda s: s[:127]),
                 "signature 129": ("signature", lambda s: s + "0"), "signature non-hex": ("signature", lambda s: "g" + s[1:]),
                 "fingerprint uppercase": ("key_fingerprint", str.upper), "bundle_hash 63": ("bundle_hash", lambda s: s[:63]),
                 "approved_at float": ("approved_at", lambda _: 1.0), "approved_at bool": ("approved_at", lambda _: True),
                 "approved_at string": ("approved_at", lambda _: "1"), "approved_at null": ("approved_at", lambda _: None),
                 "payload format /2": ("format", lambda _: "aisef-v2-scope-approval/2")}
        for name, (k, f) in cases.items():
            with self.subTest(name):
                d = copy.deepcopy(base)
                where = d["scope_approval"] if k == "signature" else d["scope_approval"]["payload"]
                where[k] = f(where[k])
                self.assertNotIsInstance(self.assertRefused(d, "$.scope_approval"), B.ScopeUnapproved)
        d = copy.deepcopy(base)
        d["scope_approval"]["payload"]["bundle_format"] = B.FORMAT_1
        self.assertRefused(d, f"signed a bundle of format {B.FORMAT_1!r}", B.ScopeUnapproved)

    def test_SN15_a_key_written_twice_in_the_file_is_refused_wherever_a_bundle_is_read(self):
        d = fabricated(doc(which=1))
        body = json.dumps(d)
        texts = {"top-level description": body[:-1] + ', "description": "AGENT-CHOSEN"}',
                 "facts, first value shown": '{"facts": {}, ' + body[1:],
                 "nested object": body.replace('"approver": ', '"approver": "human:x", "approver": ', 1)}
        for name, text in texts.items():
            with self.subTest(name):
                p = self.write(text=text)
                with self.assertRaises(B.BundleError) as cm:
                    B.read(p)
                self.assertIn("twice", str(cm.exception))
                for argv in (("bundle", "lint", p), ("bundle", "explain", p),
                             ("bundle", "sign-scope", p, "--approver", OWNER, "--show"),
                             ("run", "--check", "--project", p, "--settings", p, "--repo", T.name,
                              "--trusted-approver", f"{OWNER}={'ab' * 32}"),
                             ("run", "--verify", "--project", p, "--out", T.name)):
                    code, out, err = cli(*argv)
                    self.assertEqual(code, 2, (argv[:2], err))
                    self.assertIn("twice", err)

    def test_SN25_an_untrusted_signature_is_never_mistaken_for_every_other_check_held(self):
        self.assertFalse(issubclass(SS.ScopeUnauthenticated, B.ScopeUnapproved))
        self.assertTrue(issubclass(SS.ScopeUnauthenticated, B.BundleError))

    def test_SN23_text_with_no_UTF_8_form_is_a_bundle_problem_never_a_traceback(self):
        repo = W["calc-1-story"][0]
        for name, edit in (("approver", lambda d: d["scope_approval"]["payload"].__setitem__("approver", "human:a\ud800")),
                           ("description", lambda d: d.__setitem__("description", "a \udfff calculator"))):
            with self.subTest(name):
                d = fabricated(doc(which=1))
                edit(d)
                p = self.write(d)       # json.dumps escapes it: the file itself is ASCII
                with self.assertRaises(B.BundleError):
                    B.read(p)
                code, out, err = cli("run", "--check", "--project", p, "--settings", p, "--repo", repo, *[
                    "--trusted-approver", f"{OWNER}={'ab' * 32}"])
                self.assertEqual((code, out), (2, ""), err)
                self.assertNotIn("Traceback", err)

    def test_SN14_without_the_backend_nothing_is_ever_accepted(self):
        """The signing backend hidden: each path that must check a signature refuses (exit 2, NOT_READY), with the
        fix named and no traceback; sign-scope and the demo refuse too. Runs with or without the real backend."""
        k = "ab" * 32
        d = fabricated(doc(which=1), pub=k)
        p, repo = self.write(d), W["calc-1-story"][0]
        trust = ["--trusted-approver", f"{OWNER}={k}"]
        with mock.patch.dict(sys.modules, _CHAIN):
            with self.assertRaises(SS.ScopeUnauthenticated) as cm:
                SS.read(p, SS.trust_of([f"{OWNER}={k}"]))
            self.assertIn("cryptography", str(cm.exception))
            for argv in (("run", "--check", "--project", p, "--settings", p, "--repo", repo, *trust),
                         ("grade", "--project", p, "--repo", repo, "--head", "good", "--out", out_dir("nb"), *trust),
                         ("run", "--verify", "--project", p, "--out", T.name, *trust)):
                with self.subTest(argv[0] + (" --verify" if "--verify" in argv else "")):
                    code, out, err = cli(*argv)
                    self.assertEqual((code, out), (2, ""), err)
                    self.assertIn("cryptography", err)
                    self.assertNotIn("Traceback", err)
            code, out, err = cli("bundle", "lint", p, *trust)
            self.assertEqual((code, json.loads(out)["verdict"]), (1, "NOT_READY"), err)
            self.assertIn("cryptography", out)
            key = pathlib.Path(T.name) / f"nb-key-{next(_N)}.pem"
            key.write_text("-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(
                SS._PKCS8_ED25519 + bytes(32)).decode() + "\n-----END PRIVATE KEY-----\n", encoding="ascii")
            key.chmod(0o600)
            out_file = out_dir("nb-signed")
            code, out, err = cli("bundle", "sign-scope", W["calc-1-story"][1], "--approver", OWNER, "--key", key,
                                 "--out", out_file)
            self.assertEqual((code, out, out_file.exists()), (2, "", False), err)
            self.assertIn("cryptography", err)
            err_io = io.StringIO()
            with mock.patch("sys.stderr", err_io):
                self.assertEqual(demo.main([]), 2)
            self.assertIn("cryptography", err_io.getvalue())

    def test_SN18_only_sign_scope_reads_a_key_and_only_it_and_the_demo_sign(self):
        """An AST scan of aisef2/: `read_key` is named only by bundle_cli.main; `signed` only by bundle_cli.main and
        demo.build; run, grade and cli name neither."""
        named: dict[str, set] = {"read_key": set(), "signed": set()}

        class Scan(ast.NodeVisitor):
            def __init__(self, rel):
                self.rel, self.where = rel, ["<module>"]

            def visit_FunctionDef(self, node):
                self.where.append(node.name)
                self.generic_visit(node)
                self.where.pop()
            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Attribute(self, node):
                if node.attr in named and isinstance(node.value, ast.Name) and node.value.id == "scope_signature":
                    named[node.attr].add((self.rel, self.where[-1]))
                self.generic_visit(node)
        for path in sorted((ROOT / "aisef2").rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel != "aisef2/app/scope_signature.py":
                Scan(rel).visit(ast.parse(path.read_text(encoding="utf-8")))
            if rel in ("aisef2/app/cli.py", "aisef2/app/grade.py", "aisef2/app/run.py"):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"\b(read_key|signed)\(", rel)
        self.assertEqual(named["read_key"], {("aisef2/app/bundle_cli.py", "main")})
        self.assertEqual(named["signed"], {("aisef2/app/bundle_cli.py", "main"), ("aisef2/app/demo.py", "build")})

    def test_SN22_approve_scope_is_gone(self):
        code, out, err = cli("bundle", "approve-scope", W["calc-1-story"][1], "--approver", OWNER, "--out", out_dir("as"))
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("invalid choice", err)
        self.assertFalse(hasattr(BC, "approve_scope"))

    def test_SN20_an_unauthenticated_project_is_never_run_graded_or_verified(self):
        """`bundle.load` binds and checks no signature: the Project it gives is refused by execute, grade and verify.
        Source and out lie outside each other, so no later check can refuse first; nothing is written."""
        project = B.load(fabricated(doc(which=1)))
        self.assertIsNone(project.scope_trusted_by)
        source, base = W["calc-1-story"][0], pathlib.Path(T.name) / f"sn20-{next(_N)}"
        out = base / "run"
        with self.assertRaises(R.RunRefused) as cm:
            R.execute(project, mock.Mock(), source, out)
        self.assertIn(UNAUTH, str(cm.exception))
        out = base / "grade"
        with self.assertRaises(R.RunRefused) as cm:
            G.grade(project, source, "good", out)
        self.assertIn(UNAUTH, str(cm.exception))
        self.assertFalse(base.exists())
        v = verify(project, pathlib.Path(T.name))
        self.assertEqual(v["verdict"], "REFUTED")
        self.assertIn(UNAUTH, v["problems"][0])

    def test_SN24_the_tripwire_knows_a_bundle_of_this_format(self):
        d = fabricated(doc(which=1))
        self.assertTrue(tripwire._bundle_hit(json.dumps(d), B.load(d)))

    def test_SN28_no_one_but_a_named_human_approves_in_the_file_or_in_the_anchor(self):
        """Each BAD_APPROVERS name: in a bundle's approval it is a bundle problem (never ScopeUnapproved) at load, lint
        and grade; as a `--trusted-approver` name it is no anchor."""
        repo, k = W["calc-1-story"][0], "ab" * 32
        for who in BAD_APPROVERS:
            with self.subTest(who):
                d = fabricated(doc(which=1), approver=who)
                self.assertNotIsInstance(self.assertRefused(d, NO_ONE), B.ScopeUnapproved)
                self.assertNotEqual(self.lint(d)[0], 0)
                g = out_dir("g-approver")
                code, out, err = cli("grade", "--project", self.write(d), "--repo", repo, "--head", "good", "--out", g,
                                     "--trusted-approver", f"{OWNER}={k}")
                self.assertEqual((code, out, g.exists()), (2, "", False), err)
                self.assertIn(NO_ONE, err)
                with self.assertRaises(B.BundleError) as cm:
                    SS.trust_of([f"{who}={k}"])
                self.assertIn(NO_ONE, str(cm.exception))

    def test_SN29_a_name_with_a_line_break_cannot_forge_a_line_of_a_refusal(self):
        forged, k = "human:owner\naisef run: check passed (READY)", "ab" * 32
        repo, none = W["calc-1-story"][0], pathlib.Path(T.name) / "none.json"
        in_file, anchored = self.write(fabricated(doc(which=1), approver=forged)), self.write(fabricated(doc(which=1)))
        for name, argv in (
                ("the file's approver, run --check", ("run", "--check", "--project", in_file, "--settings", none,
                                                      "--repo", repo, "--trusted-approver", f"{OWNER}={k}")),
                ("the file's approver, grade", ("grade", "--project", in_file, "--repo", repo, "--head", "good",
                                                "--out", out_dir("n29"), "--trusted-approver", f"{OWNER}={k}")),
                ("the anchor's name, run --check", ("run", "--check", "--project", anchored, "--settings", none,
                                                    "--repo", repo, "--trusted-approver", f"{forged}={k}"))):
            with self.subTest(name):
                code, out, err = cli(*argv)
                self.assertEqual((code, out), (2, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(NO_ONE, err)

    def test_SN31_show_prints_no_bidi_or_control_character_raw(self):
        """fix round (attack review F5): what the Owner reads before signing is escaped, as the signing output is."""
        d = doc(which=1)
        d["description"] += " \u202e\u0085 reversed"
        code, text, err = cli("bundle", "sign-scope", self.write(d), "--approver", OWNER, "--show")
        self.assertEqual(code, 0, err)
        self.assertTrue(text.isascii(), text)
        self.assertIn("\\u202e", text)
        self.assertEqual(json.loads(text)["signs"]["description"], d["description"])


@needs_backend
class TrustAndSignature(Base):
    """What authentication refuses: a key the anchor does not hold, a name it does not give that key, a signature
    that does not verify."""

    def test_SN01_no_trust_anchor_admits_nothing(self):
        p, repo = W["calc-1-story"][2], W["calc-1-story"][0]
        code, out, err = cli("run", "--check", "--project", p, "--settings", p, "--repo", repo)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("no trust anchor", err)
        g = out_dir("g-notrust")
        code, out, err = cli("grade", "--project", p, "--repo", repo, "--head", "good", "--out", g)
        self.assertEqual((code, out, g.exists()), (2, "", False), err)
        self.assertIn("no trust anchor", err)
        code, rep, err = self.lint(doc())
        self.assertEqual((code, rep["verdict"]), (1, "NOT_READY"), err)
        self.assertEqual(rep["admission"]["failed"][0]["check"], "scope signature")
        code, out, err = cli("run", "--verify", "--project", p, "--out", T.name)
        self.assertEqual((code, out), (2, ""), err)
        self.assertNotIn("VERIFIED", out + err)

    def test_SN02_SN03_a_key_or_a_name_the_anchor_does_not_hold(self):
        other = attacker().pubkey_hex
        for name, trust in (("another key", [f"{OWNER}={other}"]),
                            ("the key under another name", [f"human:alice={scope_keys.public_key()}"])):
            with self.subTest(name):
                argv = [x for v in trust for x in ("--trusted-approver", v)]
                with self.assertRaises(SS.ScopeUnauthenticated):
                    SS.read(W["calc-1-story"][2], SS.trust_of(trust))
                code, rep, err = self.lint(doc(), *argv)
                self.assertEqual((code, rep["admission"]["failed"][0]["check"]), (1, "scope signature"), err)
                g = out_dir("g-untrusted")
                code, out, err = cli("grade", "--project", W["calc-1-story"][2], "--repo", W["calc-1-story"][0],
                                     "--head", "good", "--out", g, *argv)
                self.assertEqual((code, g.exists()), (2, False), err)

    def test_SN04_the_approver_renamed_after_signing(self):
        d = doc()
        d["scope_approval"]["payload"]["approver"] = "human:mallory"
        self.assertRefused(d, "claims 'human:mallory'", SS.ScopeUnauthenticated)
        self.assertRefused(d, "does not verify", SS.ScopeUnauthenticated, trust=scope_keys.trust("human:mallory"))
        d["scope_approval"]["payload"]["approver"] = "human:οwner"     # a Greek omicron: another name
        self.assertRefused(d, "claims", SS.ScopeUnauthenticated)

    def test_SN05_product_roots_edited_after_signing(self):
        d = doc()
        d["product_roots"] = sorted(d["product_roots"] + ["README.md"])
        self.assertNeverAdmitted(d, "signed product_roots")
        self.assertRefused(d, "signed product_roots", B.ScopeUnapproved)

    def test_SN06_roots_payload_and_hash_forged_together_fail_on_the_signature(self):
        d = doc()
        d["product_roots"] = sorted(d["product_roots"] + ["README.md"])
        d["scope_approval"]["payload"]["product_roots"] = list(d["product_roots"])
        d["scope_approval"]["payload"]["bundle_hash"] = B.bundle_hash(d)
        self.assertIsNotNone(B.load(d).scope_approval)      # it binds
        self.assertNeverAdmitted(d, "does not verify")

    def test_SN07_a_signature_replayed_onto_another_bundle(self):
        d = doc()
        d["scope_approval"] = doc("calc-3-stories")["scope_approval"]
        self.assertRefused(d, "the scope approval by", B.ScopeUnapproved)
        e = doc()
        e["description"] += " edited"
        self.assertNeverAdmitted(e, STALE)

    def test_SN08_any_key_edited_after_signing_is_refused(self):
        def append_approval(d):
            d["approvals"].append({**d["approvals"][0], "approver": "human:second", "approved_at": 2.0})

        def rename_approval(d):
            d["approvals"][0]["approver"] = "human:someone-else"
        cases = {
            "plan baseline (resealed)": ("calc-1-story", lambda d: d.__setitem__("plan", resealed(d, baseline="0" * 40))),
            "a PRESERVE obligation dropped": ("calc-3-stories", lambda d: (d.__setitem__("plan", resealed(d, obligations=tuple(
                o for o in B._plan(d["plan"]).obligations if o.criterion_id != "C-ADD-3"))), d["facts"].pop("C-ADD-3"))),
            "a plan extra key": ("calc-1-story", lambda d: d["plan"].__setitem__("note", "inert today")),
            "a fact's text": ("calc-1-story", lambda d: d["facts"]["C-ADD"].__setitem__("clause_text", "edited")),
            "a story's tests": ("calc-1-story", lambda d: d["stories"]["S1"].__setitem__("tests", ["tests/other.py"])),
            "a story's depends_on": ("calc-3-stories", lambda d: d["stories"]["S3"].__setitem__("depends_on", [])),
            "the requirements document": ("calc-1-story", lambda d: d["requirements_document"].__setitem__("sha256", "ab" * 32)),
            "the name": ("calc-1-story", lambda d: d.__setitem__("name", d["name"] + " edited")),
            "a contract approval appended": ("calc-1-story", append_approval),
            "a contract approval renamed": ("calc-1-story", rename_approval),
            "an uncited sealed requirement": ("calc-1-story", lambda d: d["requirements"].append(plain(Requirement.create(
                id="R-EXTRA", text="something nobody approved", source="docs/requirements.md 9.9"))))}
        for name, (ex, edit) in cases.items():
            with self.subTest(name):
                d = doc(ex)
                edit(d)
                self.assertRefused(d, STALE, B.ScopeUnapproved)
                self.assertLintNotReady(d, STALE, *owner_trust())

    def test_SN09_a_self_signed_edit_and_an_embedded_key_are_refused(self):
        d = doc()
        d["description"] += " EDITED BY AGENT, NEVER SIGNED BY THE OWNER"
        forged = SS.signed(d, OWNER, attacker(), 1)
        self.assertIsNotNone(B.load(forged).scope_approval)     # it binds; the Owner never signed it
        self.assertNeverAdmitted(forged, "which the trust anchor")
        embedded = doc()
        embedded["scope_approval"]["payload"]["public_key"] = attacker().pubkey_hex
        self.assertNotIsInstance(self.assertRefused(embedded, "$.scope_approval.payload"), B.ScopeUnapproved)

    def test_SN10b_a_bit_flip_or_a_malleable_s_does_not_verify(self):
        L = 2 ** 252 + 27742317777372353535851937790883648493
        sig = bytes.fromhex(doc()["scope_approval"]["signature"])
        flipped = bytes([sig[0] ^ 1]) + sig[1:]
        malleable = sig[:32] + (int.from_bytes(sig[32:], "little") + L).to_bytes(32, "little")
        for name, s in (("bit flip", flipped), ("s + L", malleable)):
            with self.subTest(name):
                d = doc()
                d["scope_approval"]["signature"] = s.hex()
                self.assertRefused(d, "does not verify", SS.ScopeUnauthenticated)

    def test_SN19_verify_identity_fallback_is_for_format_1_only(self):
        repo, _, signed = W["calc-1-story"]
        for name, argv in (("signed /2, no trust", ("--project", signed)),
                           ("signed /2, another key", ("--project", signed, "--trusted-approver",
                                                       f"{OWNER}={attacker().pubkey_hex}"))):
            with self.subTest(name):
                code, out, err = cli("run", "--verify", *argv, "--out", T.name)
                self.assertEqual((code, out), (2, ""), err)
        p = self.write(relabeled(doc()))
        code, out, err = cli("run", "--verify", "--project", p, "--out", T.name, *owner_trust())
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("without --trusted-approver", err)
        code, out, err = cli("run", "--verify", "--project", p, "--out", T.name)
        v = json.loads(out)
        self.assertEqual((code, v["verdict"]), (1, "REFUTED"), err)
        self.assertEqual(v["scope"], {"authenticated": False, "approver": None, "key_fingerprint": None, "trusted_by": None})
        self.assertNotIn(RC.ROOTS_NOT_CHECKED, v["notes"])
        self.assertTrue(any("carries no human approval of its product scope" in n for n in v["notes"]), v["notes"])

    def test_SN26_signing_over_an_approval_by_another_key_replaces_it_and_says_so(self):
        planted = SS.signed(doc(which=1), OWNER, attacker(), 1)       # an agent's approval, under the Owner's name
        out = out_dir("resign")
        code, text, err = cli("bundle", "sign-scope", self.write(planted), "--approver", OWNER, "--key", KEY, "--out", out)
        self.assertEqual(code, 0, err)
        replaced = json.loads(text)["replaced"]
        self.assertEqual((replaced["approver"], replaced["binds"], replaced["signature_checked"]), (OWNER, True, False))
        self.assertEqual(replaced["key_fingerprint"], planted["scope_approval"]["payload"]["key_fingerprint"])
        self.assertEqual(SS.read(out, scope_keys.trust(OWNER)).scope_approval.key_fingerprint,
                         sign.fingerprint(scope_keys.public_key()))


@needs_backend
class KeyCustody(Base):
    def test_SN17_sign_scope_refuses_a_key_or_an_input_that_does_not_hold(self):
        src = W["calc-1-story"][1]
        body = KEY.read_text(encoding="ascii").splitlines()[1]
        cases = {}
        if os.name == "posix":
            shared = pathlib.Path(T.name) / "shared-key.pem"
            shared.write_text(KEY.read_text(encoding="ascii"), encoding="ascii")
            shared.chmod(0o644)
            cases["group-readable key"] = (shared, "group or others")
        for name, text, needle in (
                ("encrypted", "-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAAA\n-----END ENCRYPTED PRIVATE KEY-----\n",
                 "not an unencrypted PKCS#8"),
                ("RSA-shaped", "-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(b"\x30\x82" + bytes(46))
                 .decode() + "\n-----END PRIVATE KEY-----\n", "not an Ed25519 private key"),
                ("not PEM", "just text\n", "not an unencrypted PKCS#8")):
            k = pathlib.Path(T.name) / f"key-{next(_N)}.pem"
            k.write_text(text, encoding="ascii")
            k.chmod(0o600)
            cases[name] = (k, needle)
        cases["no such file"] = (pathlib.Path(T.name) / "absent.pem", "cannot be read")
        for name, (key, needle) in cases.items():
            with self.subTest(name):
                out = out_dir("custody")
                code, text, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--key", key, "--out", out)
                self.assertEqual((code, text, out.exists()), (2, "", False), err)
                self.assertIn(needle, err)
                self.assertNotIn(body, err)
        for name, (argv, needle) in {
                "contracts unapproved": ((W["calc-1-story"][1].parent / "bundle.json", "--approver", OWNER), "does not compile"),
                "a /1 bundle": ((self.write(relabeled(doc())), "--approver", OWNER), "migrate"),
                "the placeholder approver": ((src, "--approver", "human:NAME"), "placeholder"),
                "a non-human approver": ((src, "--approver", "model:gpt"), "human identity")}.items():
            with self.subTest(name):
                out = out_dir("refused")
                code, text, err = cli("bundle", "sign-scope", *argv, "--key", KEY, "--out", out)
                self.assertEqual((code, text, out.exists()), (2, "", False), err)
                self.assertIn(needle, err)
        exists = out_dir("exists")
        exists.write_text("{}", encoding="utf-8")
        code, _, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--key", KEY, "--out", exists)
        self.assertEqual((code, exists.read_text(encoding="utf-8")), (2, "{}"), err)
        code, _, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--key", KEY)
        self.assertEqual(code, 2, err)

    def test_SN28b_sign_scope_signs_as_no_one_but_a_named_human(self):
        for who in BAD_APPROVERS:
            with self.subTest(who):
                out = out_dir("scope-by")
                code, text, err = cli("bundle", "sign-scope", W["calc-1-story"][1], "--approver", who, "--key", KEY,
                                      "--out", out)
                self.assertEqual((code, text, out.exists()), (2, "", False), err)
                self.assertEqual(len(err.splitlines()), 1, err)

    def test_SN30_sign_scope_signs_only_the_bundle_show_printed(self):
        """fix round (attack review F5): the file is swapped between `--show` and signing — refused, nothing written."""
        src = self.write(doc(which=1))
        code, text, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--show")
        self.assertEqual(code, 0, err)
        shown = json.loads(text)["bundle_hash"]
        swapped = doc(which=1)
        swapped["description"] += " SWAPPED AFTER THE OWNER READ IT"
        src.write_text(json.dumps(swapped), encoding="utf-8")
        out = out_dir("swapped")
        code, text, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--key", KEY, "--expect-bundle-hash",
                              shown, "--out", out)
        self.assertEqual((code, text, out.exists()), (2, "", False), err)
        self.assertIn(f"not the {shown[:16]} you read", err)
        src.write_text(json.dumps(doc(which=1)), encoding="utf-8")
        code, text, err = cli("bundle", "sign-scope", src, "--approver", OWNER, "--key", KEY, "--expect-bundle-hash",
                              shown, "--out", out)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(text)["signed_scope"]["bundle_hash"], shown)
        for name, argv in (("uppercase", ("--key", KEY, "--expect-bundle-hash", shown.upper(), "--out", out_dir("x"))),
                           ("with --show", ("--show", "--expect-bundle-hash", shown))):
            with self.subTest(name):
                code, text, err = cli("bundle", "sign-scope", src, "--approver", OWNER, *argv)
                self.assertEqual((code, text), (2, ""), err)


@needs_backend
class NothingElseSigns(Base):
    @unittest.skipUnless(os.name == "posix", "the printed commands are split as a POSIX shell splits them")
    def test_SN21_migrate_and_seal_never_carry_a_signature_and_the_printed_chain_signs_it(self):
        for name, src in (("signed /2", W["calc-1-story"][2]), ("relabelled /1", self.write(relabeled(doc())))):
            with self.subTest(name):
                out = out_dir("migrated") / "candidate.json"
                out.parent.mkdir()
                code, text, err = cli("bundle", "migrate", src, "--out", out)
                self.assertEqual(code, 0, err)
                report, d = json.loads(text), json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual((d["format"], d["scope_approval"]), (B.FORMAT, None))
                self.assertEqual(report["needs_owner_scope_approval"]["bundle_hash"], B.bundle_hash(d))
                scope = report["needs_owner_scope_approval"]
                self.assertIn("sign-scope", scope["command"])
                self.assertIn(f"--trusted-approver {BC.PLACEHOLDER_TRUST}", scope["then"])
                fill = {BC.PLACEHOLDER: OWNER, BC.PLACEHOLDER_KEY: str(KEY),
                        BC.PLACEHOLDER_TRUST: f"{OWNER}={scope_keys.public_key()}"}
                rows = (report["needs_owner_reapproval"] or {}).get("contracts", [])
                for command in [r["command"] for r in rows] + [scope["command"], scope["then"]]:
                    argv = [fill.get(w, w) for w in shlex.split(command)]
                    self.assertEqual(argv[0], "aisef")
                    code, text, err = cli(*argv[1:])
                    self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(text)["verdict"], "READY")
        repo, _, signed = W["calc-1-story"]
        out = out_dir("resealed")
        code, _, err = cli("bundle", "seal", repo.parent / "authoring.json", "--repo", repo, "--keep-approvals-from",
                           signed, "--out", out)
        self.assertEqual(code, 0, err)
        self.assertIsNone(json.loads(out.read_text(encoding="utf-8"))["scope_approval"])

    def test_the_2_2_0_bundle_still_loads_for_identity_and_is_never_admitted(self):
        data = json.loads((ROOT / "tests/v2/fixtures/historical_v22/process_effect/project.json").read_text(encoding="utf-8"))
        self.assertEqual(data["format"], B.FORMAT_1)
        project = BC.load_for_release(data, "2.2.0")
        self.assertEqual((project.digest[:12], project.scope_approval, project.scope_trusted_by), ("a716967a1360", None, None))
        with self.assertRaises(B.BundleError):
            SS.load(data, scope_keys.trust(OWNER))


@needs_backend
@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class Runs(A.ProductBase):
    def run_cli(self, *argv) -> tuple[int, dict | None, str]:
        code, out, err = cli("run", *argv)
        return code, (json.loads(out) if out.strip() else None), err

    def test_SP3_a_run_records_who_signed_and_which_anchor_accepted_and_verifies_under_it(self):
        rec = self.execute()
        self.assertEqual(rec["delivery_verdict"], "PASS")
        fpr = sign.fingerprint(scope_keys.public_key())
        started = json.loads((self.tmp / "out" / R.STARTED).read_text(encoding="utf-8"))
        for record in (rec, started):
            self.assertEqual((record["scope"]["approver"], record["scope"]["key_fingerprint"]), (scope_keys.APPROVER, fpr))
            self.assertIn(fpr[:16], record["scope"]["trusted_by"])
        p = self.tmp / "project.json"
        p.write_text(json.dumps(A.project_bundle(self.baseline)), encoding="utf-8")
        code, v, err = self.run_cli("--verify", "--project", p, "--out", self.tmp / "out", *scope_keys.trusted())
        self.assertEqual((code, v["verdict"]), (0, "VERIFIED"), err)
        self.assertEqual((v["scope"]["authenticated"], v["scope"]["key_fingerprint"]), (True, fpr))
        self.assertIn(RC.ROOTS_NOT_CHECKED, v["notes"])     # fix round (attack review F1): said, never implied

    def test_SN27_verify_against_an_edited_downgraded_or_unauthenticated_bundle_never_says_VERIFIED(self):
        self.assertEqual(self.execute()["delivery_verdict"], "PASS")
        d = A.project_bundle(self.baseline)
        edited = self.tmp / "edited.json"
        edited.write_text(json.dumps({**d, "product_roots": sorted(d["product_roots"] + ["README.md"])}), encoding="utf-8")
        code, v, err = self.run_cli("--verify", "--project", edited, "--out", self.tmp / "out", *scope_keys.trusted())
        self.assertEqual((code, v), (2, None), err)
        self.assertIn("signed product_roots", err)
        p = self.tmp / "down.json"
        p.write_text(json.dumps(relabeled(d)), encoding="utf-8")
        code, v, err = self.run_cli("--verify", "--project", p, "--out", self.tmp / "out")
        self.assertNotEqual(code, 0, err)
        self.assertNotEqual(v["verdict"], "VERIFIED")
        note = [n for n in v["notes"] if "carries no human approval of its product scope" in n]
        self.assertEqual(len(note), 1, v["notes"])
        self.assertNotIn("VERIFIED", note[0])
        self.assertTrue(any("CR-8" in n and "release 2.2.0" in n for n in v["notes"]), v["notes"])
        self.assertEqual(verify(B.load(d), self.tmp / "out")["verdict"], "REFUTED")        # loaded, not authenticated
        self.assertEqual(verify(self.project, self.tmp / "out")["verdict"], "VERIFIED")

    def test_SN20b_a_run_needs_the_anchor_on_the_command_line(self):
        p = self.tmp / "project.json"
        p.write_text(json.dumps(A.project_bundle(self.baseline)), encoding="utf-8")
        settings = self.tmp / "settings.json"
        settings.write_text(json.dumps(A.SETTINGS), encoding="utf-8")
        out = self.tmp / "cli-run"
        code, v, err = self.run_cli("--project", p, "--settings", settings, "--repo", self.tmp / "source", "--out", out)
        self.assertEqual((code, v, out.exists()), (2, None, False), err)
        self.assertIn("no trust anchor", err)


if __name__ == "__main__":
    unittest.main()
