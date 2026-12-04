"""The project bundle: everything a run proves a project against, as one JSON document (`FORMAT`).

    {"format": "aisef-v2-project/2", "name": ..., "description": ...,
     "requirements_document": {"path": "docs/requirements.md", "sha256": ...},
     "product_roots": ["pkg", "tests"],
     "requirements": [Requirement content, with its requirement_hash],
     "contracts": [BehaviorContract.to_json()],
     "approvals": [ContractApproval content],
     "plan": {Plan content, with its plan_hash; obligations with their roles and expected parents},
     "facts": {criterion_id: {"requirement", "section", "clause", "clause_text", "subject"}},
     "stories": {story_id: {"depends_on": [story_id, ...], "tests": [path, ...]}},
     "scope_approval": null | {"payload": {"format": "aisef-v2-scope-approval/1", "bundle_format": FORMAT,
                                           "bundle_hash": ..., "product_roots": [...], "approver": "human:<name>",
                                           "key_fingerprint": ..., "approved_at": <integer>},
                               "signature": <Ed25519, 128 lowercase hex>}}

Loading re-checks every seal (a requirement, contract or plan whose hash does not bind its content is refused by the
kernel's own constructors), requires a human approval binding each contract to each requirement it cites, compiles
every contract with THIS release's probe catalog, and refuses a plan that names a spec no approved contract compiles
to. `facts` are public by construction — what the developer may be told; a probe's stimulus, observable or
expectation is never among them (`load` refuses a fact field outside FACT_FIELDS).

The scope (lane A; Owner ruling 2026-12-04, A-Q4: cryptographic signatures): the whole bundle is bound by the one
ScopeApproval a named human SIGNS (`aisef bundle sign-scope`): its payload binds `bundle_hash` — the sha256 of the
bundle's canonical JSON without the scope approval itself, contract approvals included, so a key added to the format is
bound — the product_roots explicitly, the bundle format, and the signer (name and key fingerprint). `load` checks the
approval's shape and what it binds, last, after every other check (`ScopeUnapproved`); it checks no signature (nothing
`migrate` reaches verifies one): `scope_signature.load` / `read` authenticate it against the operator's trust anchor
and set `Project.scope_trusted_by`, which run and grade require. A bundle of FORMAT_1 (2.0-2.2) carries no approval:
it loads only for IDENTITY (`probes` given, CR-8 `--verify`), never to be run, graded or continued. A bundle FILE with
a key written twice in any object is refused (`parse`): json keeps the last, a reader of the file may see the first.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any, Mapping

from aisef2.arch.enums import ObligationRole, ParentExpectation
from aisef2.plan.obligation import Plan, PlanObligation, PlanQualityPolicy
from aisef2.probe import catalog
from aisef2.product.approval import ContractApproval, Requirement
from aisef2.product.compiler import ProbeRef, compile_spec
from aisef2.product.contract import BehaviorContract, plain
from aisef2.product.spec import ProductProofSpec

FORMAT = "aisef-v2-project/2"
#: 2.0-2.2: no scope approval — read for IDENTITY only (`probes` given: CR-8, `aisef run --verify`) and as `migrate`'s input
FORMAT_1 = "aisef-v2-project/1"
FACT_FIELDS = ("requirement", "section", "clause", "clause_text", "subject")
KEYS_1 = ("format", "name", "description", "requirements_document", "product_roots", "requirements", "contracts",
          "approvals", "plan", "facts", "stories")
KEYS = (*KEYS_1, "scope_approval")
#: the signed payload of a scope approval: Ed25519 (RFC 8032) over SCOPE_FORMAT, a line feed and canonical(payload)
SCOPE_FORMAT = "aisef-v2-scope-approval/1"
SCOPE_KEYS = ("approved_at", "approver", "bundle_format", "bundle_hash", "format", "key_fingerprint", "product_roots")
HUMAN = "human:"                # aisef2.product.approval.HUMAN_PREFIX, as a literal (authority_limits.REACHES lists no more)
PLACEHOLDER = "human:NAME"      # the approver a printed command carries for its reader to replace: no one


class BundleError(ValueError):
    """The bundle is not a project this release can run: refused, never repaired."""


class ScopeUnapproved(BundleError):
    """Every other check of a FORMAT bundle holds, and no human's scope approval binds its scope: raised last."""


_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEX128 = re.compile(r"[0-9a-f]{128}")


@dataclass(frozen=True, slots=True)
class ScopeApproval:
    """A human's SIGNED approval of a bundle: the payload binds bundle_hash (every key but scope_approval), the
    product_roots (explicitly), the bundle format and the signer (name and key fingerprint). `load` checks its shape and
    what it binds; its signature is checked against an operator's trust anchor by aisef2.app.scope_signature, never
    here."""
    bundle_format: str
    bundle_hash: str
    product_roots: tuple
    approver: str
    key_fingerprint: str
    approved_at: int
    signature: str

    def payload(self) -> dict:
        return {"format": SCOPE_FORMAT, "bundle_format": self.bundle_format, "bundle_hash": self.bundle_hash,
                "product_roots": list(self.product_roots), "approver": self.approver,
                "key_fingerprint": self.key_fingerprint, "approved_at": self.approved_at}

    @staticmethod
    def parse(sa) -> "ScopeApproval":
        """The approval a bundle's `scope_approval` holds, exactly: one BundleError per field that does not hold."""
        if not isinstance(sa, Mapping) or sorted(sa) != ["payload", "signature"]:
            raise BundleError("$.scope_approval: null, or an object of exactly payload and signature")
        p, sig = sa["payload"], sa["signature"]
        if not isinstance(p, Mapping) or sorted(p) != list(SCOPE_KEYS):
            raise BundleError(f"$.scope_approval.payload: an object of exactly {list(SCOPE_KEYS)}")
        if p["format"] != SCOPE_FORMAT:
            raise BundleError(f"$.scope_approval.payload.format: {SCOPE_FORMAT}, not {p['format']!r}")
        for k in ("bundle_hash", "key_fingerprint"):
            if not isinstance(p[k], str) or not _HEX64.fullmatch(p[k]):
                raise BundleError(f"$.scope_approval.payload.{k}: 64 lowercase hex characters")
        if not isinstance(sig, str) or not _HEX128.fullmatch(sig):
            raise BundleError("$.scope_approval.signature: 128 lowercase hex characters")
        if not isinstance(p["bundle_format"], str):
            raise BundleError("$.scope_approval.payload.bundle_format: a string")
        roots = _strings(p["product_roots"], "$.scope_approval.payload.product_roots", empty=False)
        a = p["approver"]
        name = a[len(HUMAN):] if isinstance(a, str) and a.startswith(HUMAN) else ""
        # a name that is no one: blank or padded, invisible or a line break (isprintable refuses every Unicode control,
        # format, separator, surrogate and unassigned character but the space), or the placeholder in any case
        if not name or name != name.strip() or not name.isprintable() \
                or name.casefold() == PLACEHOLDER[len(HUMAN):].casefold():
            raise BundleError(f"$.scope_approval.payload.approver: scope approval belongs to a human identity "
                              f"({HUMAN}<name>: printable, not padded, the placeholder {PLACEHOLDER} in any case "
                              f"excepted), not {a!r}")
        if isinstance(p["approved_at"], bool) or not isinstance(p["approved_at"], int):
            raise BundleError("$.scope_approval.payload.approved_at: whole seconds since the epoch (an integer)")
        return ScopeApproval(p["bundle_format"], p["bundle_hash"], tuple(roots), a, p["key_fingerprint"],
                             p["approved_at"], sig)


def bundle_hash(data: Mapping) -> str:
    """The sha256 of the bundle's canonical JSON without its scope_approval: the exact bundle a ScopeApproval binds
    (contract approvals included). Over the parsed value, as `load` reads it (layout, key order and escapes are not part
    of it), with nothing normalized: another order or spelling is another bundle."""
    return hashlib.sha256(_canonical({k: v for k, v in data.items() if k != "scope_approval"})).hexdigest()


def _unique(pairs: list) -> dict:
    """json's object_pairs_hook for a bundle file: a key written twice in one object is refused — json keeps the last
    value, a human reading the file may take the first, so the file would show one value and bind another."""
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        twice = next(k for k in keys if keys.count(k) > 1)
        raise BundleError(f"a JSON object of the file holds the key {twice!r} twice: refused (which one is meant?)")
    return dict(pairs)


def parse(text: str) -> Any:
    """A bundle file's JSON, a key written twice in any object refused (`_unique`)."""
    return json.loads(text, object_pairs_hook=_unique)


def _strings(v, where: str, *, empty: bool = True) -> list[str]:
    """`v` as a list of non-empty strings — never a string read as its letters."""
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v) or (not empty and not v):
        raise BundleError(f"{where}: a{'' if empty else ' non-empty'} list of non-empty strings, not {type(v).__name__}")
    return v


def shape_problems(data: Mapping) -> None:
    """The bundle's JSON types, checked before any kernel constructor sees them; the first problem names its path.

    A bundle is sealed on one machine and run on another, and the project supports Windows: a path is confined to the
    repository on every platform's reading. `/` and `\\` both separate; a leading separator, a drive (`C:/x`, `C:x`)
    or a UNC share makes a path absolute, and a `..` component climbs out of the root. A product root is one name:
    none of those, and no separator at all."""

    def outside(p: str) -> bool:
        w = pathlib.PureWindowsPath(p)      # its reading of `/` and `..` is the POSIX one, plus `\` and drives
        return bool(w.drive or w.root or ".." in w.parts)

    for k in ("name", "description"):
        if not isinstance(data[k], str):
            raise BundleError(f"$.{k}: a string")
    for k in ("requirements", "contracts", "approvals"):
        if not isinstance(data[k], list) or not all(isinstance(x, Mapping) for x in data[k]):
            raise BundleError(f"$.{k}: a list of objects")
    doc = data["requirements_document"]
    if not isinstance(doc, Mapping):
        raise BundleError("$.requirements_document: an object of exactly path and sha256")
    for k in sorted({"path", "sha256"} ^ set(doc)):
        raise BundleError(f"$.requirements_document.{k}: {'missing' if k in ('path', 'sha256') else 'not a field of it'}")
    path = doc["path"]
    if not isinstance(path, str) or not path or outside(path):
        raise BundleError("$.requirements_document.path: a path relative to the repository root")
    if not isinstance(doc["sha256"], str) or not _HEX64.fullmatch(doc["sha256"]):
        raise BundleError("$.requirements_document.sha256: 64 lowercase hex characters")
    roots = _strings(data["product_roots"], "$.product_roots", empty=False)
    if any("/" in r or "\\" in r or r in (".", "..") or pathlib.PureWindowsPath(r).drive for r in roots):
        raise BundleError("$.product_roots: top-level names of the project's own source tree")
    if not isinstance(data["plan"], Mapping):
        raise BundleError("$.plan: an object")
    facts = data["facts"]
    if not isinstance(facts, Mapping) or not all(isinstance(v, Mapping) for v in facts.values()):
        raise BundleError("$.facts: an object of criterion id -> its public facts")
    stories = data["stories"]
    if not isinstance(stories, Mapping):
        raise BundleError("$.stories: an object of story id -> {depends_on, tests}")
    for sid, s in stories.items():
        if not isinstance(s, Mapping) or sorted(s) != ["depends_on", "tests"]:
            raise BundleError(f"$.stories.{sid}: an object of exactly depends_on and tests"
                              + (f" (it holds {sorted(s)})" if isinstance(s, Mapping) else ""))
        unknown = sorted(set(_strings(s["depends_on"], f"$.stories.{sid}.depends_on")) - set(stories))
        if unknown:
            raise BundleError(f"$.stories.{sid}.depends_on: names stories the bundle does not hold: {unknown}")
        for t in _strings(s["tests"], f"$.stories.{sid}.tests"):
            if outside(t):
                raise BundleError(f"$.stories.{sid}.tests: {t!r} is not a path relative to the repository root")


@dataclass(frozen=True)
class Project:
    name: str
    description: str
    requirements_path: str
    requirements_sha256: str
    product_roots: tuple[str, ...]
    requirements: dict[str, Requirement]
    contracts: dict[str, BehaviorContract]
    approvals: tuple[ContractApproval, ...]
    specs: dict[str, ProductProofSpec]          # spec id -> spec, compiled under this release's probes
    plan: Plan
    facts: dict[str, dict]                      # criterion -> its public facts
    stories: dict[str, dict]                    # story -> {"depends_on": [...], "tests": [...]}
    digest: str                                 # sha256 of the bundle's canonical JSON
    scope_approval: ScopeApproval | None = None     # FORMAT: the human approval binding the scope; None: FORMAT_1, identity
    scope_trusted_by: str | None = None     # set only by scope_signature: the trust anchor the approval verified under

    def order(self) -> list[str]:
        """The plan's stories in dependency order (ties by name); a cycle is refused."""
        stories = sorted({o.story_id for o in self.plan.obligations})
        done: set[str] = set()
        out: list[str] = []
        while len(out) < len(stories):
            ready = [s for s in stories if s not in done
                     and not (set(self.stories[s]["depends_on"]) & set(stories)) - done]
            if not ready:
                raise BundleError("the plan's story graph has a cycle")
            out.append(ready[0])
            done.add(ready[0])
        return out


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _plan(d: Mapping) -> Plan:
    obligations = tuple(PlanObligation(o["criterion_id"], o["product_proof_spec_id"], o["story_id"],
                                       ObligationRole(o["role"]), ParentExpectation(o["expected_parent"]),
                                       tuple(o["depends_on"]), o["ownership_rationale"]) for o in d["obligations"])
    policy = PlanQualityPolicy(**d["plan_quality_policy"])
    return Plan(d["id"], d["baseline"], obligations, policy, d["plan_hash"])


def dump(*, name: str, description: str, requirements_path: str, requirements_sha256: str, product_roots,
         requirements, contracts, approvals, plan: Plan, facts: Mapping, stories: Mapping) -> dict:
    """A bundle from kernel objects (the inverse of `load`), its scope unapproved: dump never signs."""
    return {"format": FORMAT, "name": name, "description": description,
            "requirements_document": {"path": requirements_path, "sha256": requirements_sha256},
            "product_roots": sorted(product_roots), "requirements": [plain(r) for r in requirements],
            "contracts": [c.to_json() for c in contracts], "approvals": [plain(a) for a in approvals],
            "plan": plain(plan), "facts": {k: dict(v) for k, v in facts.items()},
            "stories": {k: {"depends_on": list(v["depends_on"]), "tests": list(v["tests"])} for k, v in stories.items()},
            "scope_approval": None}


def load(data: Mapping, *, probes: Mapping | None = None) -> Project:
    """The project a bundle describes, every seal re-checked and every spec compiled under this release's probes. `probes`
    overrides them with a historical release's identities (CR-8, bundle_cli.load_for_release) to verify a bundle an
    earlier release ran for IDENTITY — the Project.digest is the bundle's own bytes, so it is reproduced; this re-binds
    nothing, in contrast to `migrate`. Default (None): this release's active catalog, the only path admission uses.
    A FORMAT_1 bundle loads only with `probes` (identity: its Project has no scope_approval); a FORMAT bundle loads,
    `probes` or not, only when a human's ScopeApproval binds it — format, product_roots, bundle_hash, checked last
    (ScopeUnapproved). Its signature is not checked here (`scope_signature`): the Project's scope_trusted_by is None."""
    fmt = data.get("format") if isinstance(data, Mapping) else None
    if fmt not in (FORMAT, FORMAT_1):
        raise BundleError(f"not a project bundle of format {FORMAT}")
    keys = KEYS if fmt == FORMAT else KEYS_1
    if sorted(data) != sorted(keys):
        raise BundleError(f"a bundle holds exactly {sorted(keys)}; it holds {sorted(data)}")
    shape_problems(data)
    problems: list[str] = []    # ROADMAP-2.2 G7: every object is loaded and every contract compiled; one raise, all of it
    requirements: dict[str, Requirement] = {}
    contracts: dict[str, BehaviorContract] = {}
    for kind, make in (("requirements", lambda r: (r["id"], Requirement(**r))),     # the id is read first, as the
                       ("contracts", lambda c: (c["id"], BehaviorContract.from_json(c)))):  # dict comprehension did
        for item in data[kind]:
            try:
                key, obj = make(item)
            except (KeyError, TypeError, ValueError) as e:
                problems.append(f"the bundle's kernel objects do not load: {type(e).__name__}: {e}")
                continue
            (requirements if kind == "requirements" else contracts)[key] = obj
    approvals: tuple[ContractApproval, ...] = ()
    try:
        # exactly this comprehension: MIGRATE_NEVER_APPROVES (validation/qualification/authority_limits.py) proves a
        # migration only RE-LOADS the input's approvals by this one shape — ContractApproval(**a) over data["approvals"]
        approvals = tuple(ContractApproval(**a) for a in data["approvals"])     # model_reviews: the approval's own tuple
    except (KeyError, TypeError, ValueError) as e:
        problems.append(f"the bundle's kernel objects do not load: {type(e).__name__}: {e}")
    if problems:
        raise BundleError(problems[0] if len(problems) == 1 else "\n".join(problems))
    try:
        plan = _plan(data["plan"])
    except (KeyError, TypeError, ValueError) as e:
        raise BundleError(f"the bundle's kernel objects do not load: {type(e).__name__}: {e}") from e
    refs = probes if probes is not None else {kind: ProbeRef(e.probe_id, e.probe_digest)
                                              for kind, e in catalog.active().items()}
    specs: dict[str, ProductProofSpec] = {}
    for c in contracts.values():
        try:
            s = compile_spec(c, requirements=requirements, approvals=approvals, probes=refs)
        except ValueError as e:     # an unapproved contract, a requirement it cites that is absent, no probe for it
            problems.append(f"contract {c.id} does not compile: {e}")
            continue
        specs[s.id] = s
    if problems:
        raise BundleError(problems[0] if len(problems) == 1 else "\n".join(problems))
    unknown = sorted({o.product_proof_spec_id for o in plan.obligations} - set(specs))
    if unknown:
        raise BundleError(f"the plan names {len(unknown)} spec(s) no approved contract compiles to under this release's "
                          f"probes: {unknown[:3]} — a bundle of an earlier release: `aisef bundle migrate`")
    criteria = {o.criterion_id for o in plan.obligations}
    facts = {k: dict(v) for k, v in data["facts"].items()}
    if set(facts) != criteria or any(set(v) != set(FACT_FIELDS) or not all(isinstance(x, str) for x in v.values())
                                     for v in facts.values()):
        raise BundleError(f"facts are the public fields {list(FACT_FIELDS)} (strings) of every plan criterion, and no other")
    stories = {k: {"depends_on": list(v["depends_on"]), "tests": list(v["tests"])} for k, v in data["stories"].items()}
    if set(stories) != {o.story_id for o in plan.obligations}:
        raise BundleError("stories are exactly the plan's stories")
    approval = None
    if fmt == FORMAT and data["scope_approval"] is not None:
        approval = ScopeApproval.parse(data["scope_approval"])
    try:
        digest, bound = hashlib.sha256(_canonical(dict(data))).hexdigest(), bundle_hash(data)
    except UnicodeEncodeError as e:     # a lone surrogate (a "\ud800" escape) has no UTF-8 form: nothing can bind it
        raise BundleError(f"the bundle holds text with no UTF-8 form ({e.reason})") from None
    doc = data["requirements_document"]
    roots = tuple(data["product_roots"])     # shape_problems checked them: a non-empty list of top-level names
    project = Project(str(data["name"]), str(data["description"]), str(doc["path"]), str(doc["sha256"]), roots,
                      requirements, contracts, approvals, specs, plan, facts, stories, digest, approval)
    project.order()     # a cycle is refused at load
    if fmt == FORMAT_1:
        if probes is None:
            raise BundleError(f"a bundle of format {FORMAT_1} carries no human approval of its scope: it is read only to "
                              "verify a run of the release that ran it (`aisef run --verify`); to run, grade or continue "
                              "it, `aisef bundle migrate` it, then approve its contracts and sign its scope (`aisef bundle "
                              "sign-scope`)")
    elif approval is None:
        raise ScopeUnapproved(f"the bundle's scope is not approved: no human's signed approval binds its bundle_hash "
                              f"{bound} (every key of the bundle but the approval: product_roots, each story's tests and "
                              "depends_on, the plan, the facts, the requirements document, name, description and the "
                              "contract approvals) — `aisef bundle sign-scope BUNDLE --approver human:<you> --key KEY "
                              "--out SIGNED`, by the human who read it")
    elif approval.bundle_format != fmt:
        raise ScopeUnapproved(f"the scope approval by {approval.approver!r} signed a bundle of format "
                              f"{approval.bundle_format!r}, not {fmt}")
    elif list(approval.product_roots) != list(data["product_roots"]):
        raise ScopeUnapproved(f"the scope approval by {approval.approver!r} signed product_roots "
                              f"{list(approval.product_roots)}, not this bundle's {list(data['product_roots'])}")
    elif approval.bundle_hash != bound:
        raise ScopeUnapproved(f"the scope approval by {approval.approver!r} binds bundle_hash {approval.bundle_hash[:12]}, "
                              f"not this bundle's {bound[:12]}: the bundle changed after it was signed — sign it as it is "
                              "now (`aisef bundle sign-scope`), or use the bundle that was signed")
    return project


def read(path: str | pathlib.Path) -> Project:
    """The project of the bundle file at `path`; a file that cannot be read, is not JSON or writes a key twice in an
    object (`parse`) is refused like any other bundle that does not hold."""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise BundleError(f"{path}: cannot be read ({type(e).__name__}: {e})") from e
    try:
        data = parse(text)
    except BundleError as e:
        raise BundleError(f"{path}: {e}") from None
    except ValueError as e:
        raise BundleError(f"{path}: not JSON ({e})") from e
    return load(data)
