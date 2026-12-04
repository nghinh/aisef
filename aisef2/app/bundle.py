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
     "scope_approval": null | {"scope_hash": ..., "approver": "human:<name>", "approved_at": ...}}

Loading re-checks every seal (a requirement, contract or plan whose hash does not bind its content is refused by the
kernel's own constructors), requires a human approval binding each contract to each requirement it cites, compiles
every contract with THIS release's probe catalog, and refuses a plan that names a spec no approved contract compiles
to. `facts` are public by construction — what the developer may be told; a probe's stimulus, observable or
expectation is never among them (`load` refuses a fact field outside FACT_FIELDS).

The scope (lane A, Gate 1 resumption 2026-12-03): what a contract approval does not bind — product_roots, each story's
tests and depends_on, the plan, the facts, the requirements document, name and description — is bound by the one
ScopeApproval a named human gives (`aisef bundle approve-scope`): `scope_hash` is the sha256 of the bundle's canonical
JSON without UNSCOPED (its contract approvals, which come later, and the scope approval itself), so a key added to the
format is bound unless it is listed there. `load` refuses a bundle no scope approval binds, last, after every other
check (`ScopeUnapproved`). A bundle of FORMAT_1 (2.0-2.2) carries none: it loads only for IDENTITY (`probes` given,
CR-8 `--verify`), never to be run, graded or continued. The approval is a name attestation, as a ContractApproval is:
nothing is signed.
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
#: what scope_hash leaves out: the contract approvals (given after the scope, they never change it) and the scope approval
UNSCOPED = ("approvals", "scope_approval")
HUMAN = "human:"                # aisef2.product.approval.HUMAN_PREFIX, as a literal (authority_limits.REACHES lists no more)
PLACEHOLDER = "human:NAME"      # the approver a printed command carries for its reader to replace: no one


class BundleError(ValueError):
    """The bundle is not a project this release can run: refused, never repaired."""


class ScopeUnapproved(BundleError):
    """Every other check of a FORMAT bundle holds, and no human's scope approval binds its scope: raised last."""


_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class ScopeApproval:
    """A human's approval of a bundle's scope: it binds `scope_hash`, as a ContractApproval binds a requirement's and a
    contract's hashes — a name attestation, nothing signed."""
    scope_hash: str
    approver: str
    approved_at: float

    def __post_init__(self) -> None:
        if not isinstance(self.scope_hash, str) or not _HEX64.fullmatch(self.scope_hash):
            raise BundleError("$.scope_approval.scope_hash: 64 lowercase hex characters")
        name = self.approver[len(HUMAN):] if isinstance(self.approver, str) and self.approver.startswith(HUMAN) else ""
        # a name that is no one: blank or padded, invisible or a line break (isprintable refuses every Unicode control,
        # format, separator and unassigned character but the space), or the placeholder in any case
        if not name or name != name.strip() or not name.isprintable() \
                or name.casefold() == PLACEHOLDER[len(HUMAN):].casefold():
            raise BundleError(f"$.scope_approval.approver: scope approval belongs to a human identity ({HUMAN}<name>: "
                              f"printable, not padded, the placeholder {PLACEHOLDER} in any case excepted), "
                              f"not {self.approver!r}")
        if isinstance(self.approved_at, bool) or not isinstance(self.approved_at, (int, float)) \
                or not float("-inf") < self.approved_at < float("inf"):
            raise BundleError("$.scope_approval.approved_at: a finite timestamp")


def scope_hash(data: Mapping) -> str:
    """The sha256 of the bundle's canonical JSON without UNSCOPED: what a ScopeApproval binds. Over the parsed value,
    as `load` reads it (layout, key order and escapes are not part of it), with nothing normalized: another order,
    spelling or duplicate is another scope."""
    return hashlib.sha256(_canonical({k: v for k, v in data.items() if k not in UNSCOPED})).hexdigest()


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
    """A bundle from kernel objects (the inverse of `load`), its scope unapproved: dump never approves."""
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
    `probes` or not, only when a human's ScopeApproval binds its scope_hash — checked last (ScopeUnapproved)."""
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
        sa = data["scope_approval"]
        if not isinstance(sa, Mapping) or sorted(sa) != ["approved_at", "approver", "scope_hash"]:
            raise BundleError("$.scope_approval: null, or an object of exactly scope_hash, approver and approved_at")
        approval = ScopeApproval(**sa)
    try:
        digest, bound = hashlib.sha256(_canonical(dict(data))).hexdigest(), scope_hash(data)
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
                              "it, `aisef bundle migrate` it, then approve its contracts and its scope (`aisef bundle "
                              "approve-scope`)")
    elif approval is None:
        raise ScopeUnapproved(f"the bundle's scope is not approved: no human approval binds its scope_hash {bound} "
                              "(product_roots, each story's tests and depends_on, the plan, the facts, the requirements "
                              "document, name and description) — `aisef bundle approve-scope BUNDLE --approver "
                              "human:<you> --out APPROVED`, by the human who read it")
    elif approval.scope_hash != bound:
        raise ScopeUnapproved(f"the scope approval by {approval.approver!r} binds scope_hash {approval.scope_hash[:12]}, not "
                              f"this bundle's {bound[:12]}: its scope changed after it was approved — approve it as it is "
                              "now (`aisef bundle approve-scope`), or use the bundle that was approved")
    return project


def read(path: str | pathlib.Path) -> Project:
    """The project of the bundle file at `path`; a file that cannot be read or is not JSON is refused like any other
    bundle that does not hold."""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise BundleError(f"{path}: cannot be read ({type(e).__name__}: {e})") from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise BundleError(f"{path}: not JSON ({e})") from e
    return load(data)
