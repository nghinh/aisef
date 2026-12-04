"""PE8-2 (owner ruling 2026-11-27 B/C) — versioned capability migration for probe.process_effect, CR-8
(COMPATIBILITY-MATRIX / CT-7). The deadline-integrity fix bumps process_effect CAPABILITY_VERSION 1 -> 2, so its
capability DIGEST changes. This module proves historical compatibility is preserved, adversarially:

* `bundle_cli.RELEASES["2.2.0"]` records process_effect's version-1 identity (the capability digest a 2.2.0 bundle's
  specs name), unchanged — the old capability is retained for replay, never rewritten;
* a historical 2.2.0-identity bundle is REFUSED by this release's `bundle.load` (the bump genuinely changed identity:
  no silent rebind), yet `bundle_cli.load_for_release(data, "2.2.0")` compiles it for identity and reproduces its own
  `bundle_digest` (the bundle's bytes) with no execution and no re-binding;
* a fresh v2.3 bundle uses the NEW (version-2) identity and loads under the active catalog; the two spec ids differ;
* mixing the two identities for one criterion is a PROBE_MISMATCH — the two sealed records' comparability digests
  differ, which `orchestrate.proof.prove` turns into FailureCode.PROBE_MISMATCH (RFC §16), never a proof;
* at the command boundary (`aisef bundle migrate` through `bundle_cli.main`, the production reader of the table —
  `seal --keep-approvals-from` reads the same rows through `exposure_of`): the historical 2.2.0 bundle is re-bound
  from "2.2.0", and an approved contract of each OTHER probe that no criterion names takes the bundle's release, so its
  approval is kept on the capability version 2.2.0 recorded for its probe (file_artifact 3, python_callable_v2 1,
  cli_invocation 1 — what they still are).

The historical identity is stated here from the probe module (`V22_DIGEST`, `_v22_id`), never read back from the table
under test: a table that lost or moved a row fails an assertion about what the product does, not a fixture.

Offline; no probe runs a subject (bundles are compiled for identity only)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle as B  # noqa: E402
from aisef2.app import bundle_cli  # noqa: E402
from aisef2.arch.enums import BehaviorVerdict, Enforcement, ObligationRole, Polarity, SubjectAbsence, SubjectKind  # noqa: E402
from aisef2.plan.obligation import EXPECTED_AT_PARENT, NOT_PREREGISTERED, Plan, PlanObligation  # noqa: E402
from aisef2.probe import catalog, process_effect as pe  # noqa: E402
from aisef2.probe.protocol import ProbeRecord  # noqa: E402
from aisef2.product.approval import ContractApproval, Requirement  # noqa: E402
from aisef2.product.contract import BehaviorContract, Subject  # noqa: E402
from aisef2.product.outcome import Executed  # noqa: E402
from tests.v2 import scope_keys  # noqa: E402

PE = SubjectKind.PROCESS_EFFECT
#: process_effect's capability digest at v2.2.0 — sha256([PROBE_ID, 1, CLASSES]) at tag v2.2.0 (da3ea33f), version 1.
V22_DIGEST = hashlib.sha256(
    __import__("json").dumps([pe.PROBE_ID, 1, list(pe.CLASSES)]).encode("utf-8")).hexdigest()
REQ = Requirement.create(id="R-1", text="the book saves and verifies", source="docs/requirements.md 1")
#: an approved contract of each other probe, which no criterion names: id -> (kind, locator, stimulus, observable)
OTHERS = {
    "BC-FA": (SubjectKind.FILE_ARTIFACT, "path:store", {"grep": "^import socket", "suffixes": [".py"]},
              {"matches": 0, "within_s": 30}),
    "BC-PC": (SubjectKind.PYTHON_CALLABLE, "store.book:count", {"args": []}, {"returns": 0, "within_s": 10}),
    "BC-CLI": (SubjectKind.CLI_INVOCATION, "store:__main__", {"argv": ["count"]}, {"exit_code": 0, "within_s": 5}),
}


def _contract() -> BehaviorContract:
    scenario = [{"step": "construct", "args": [], "kwargs": {}},
                {"step": "call", "method": "count", "args": [], "kwargs": {}}]
    return BehaviorContract.create(id="BC-PE", requirement_ids=(REQ.id,), subject=Subject(PE, "store.book:Book"),
                                   stimulus={"scenario": scenario}, observable={"returns": 0, "within_s": 10},
                                   polarity=Polarity.MUST_HOLD, subject_absence=SubjectAbsence.REQUIRES_SUBJECT,
                                   rationale="fixture")


def _others() -> tuple[BehaviorContract, ...]:
    return tuple(BehaviorContract.create(id=cid, requirement_ids=(REQ.id,), subject=Subject(kind, locator),
                                         stimulus=stimulus, observable=observable, polarity=Polarity.MUST_HOLD,
                                         subject_absence=SubjectAbsence.REQUIRES_SUBJECT, rationale="fixture")
                 for cid, (kind, locator, stimulus, observable) in OTHERS.items())


def _bundle(contract: BehaviorContract, spec_id: str, unplanned: tuple[BehaviorContract, ...] = (), *,
            current: bool = False) -> dict:
    """One story, one criterion: `contract` under `spec_id`. `unplanned` contracts are approved and in no obligation.
    Lane A: a bundle 2.2.0 wrote (aisef-v2-project/1, no scope approval); `current`: one of this release, its scope
    approved by the same human:owner who approved its contracts."""
    contracts = (contract, *unplanned)
    approvals = tuple(ContractApproval(REQ.id, REQ.requirement_hash, c.id, c.contract_hash, "human:owner", 100.0, ())
                      for c in contracts)
    ob = PlanObligation("C-PE", spec_id, "S1", ObligationRole.INTRODUCE,
                        EXPECTED_AT_PARENT[ObligationRole.INTRODUCE], (), "S1 introduces C-PE")
    plan = Plan.create(id="PLAN-FIX", baseline="a" * 40, obligations=(ob,), plan_quality_policy=NOT_PREREGISTERED)
    facts = {"C-PE": {"requirement": REQ.id, "section": "1", "clause": "1.1", "clause_text": REQ.text,
                      "subject": contract.subject.locator}}
    doc = B.dump(name="fix", description="pe8 cr8", requirements_path="docs/requirements.md",
                 requirements_sha256="ab" * 32, product_roots=("store",), requirements=(REQ,), contracts=contracts,
                 approvals=approvals, plan=plan, facts=facts,
                 stories={"S1": {"depends_on": [], "tests": ["tests/t.py"]}})
    if current:
        return scope_keys.signed(doc, "human:owner", 100.0)
    return {**{k: v for k, v in doc.items() if k != "scope_approval"}, "format": B.FORMAT_1}


def _current_spec(contract: BehaviorContract):
    refs = {k: bundle_cli.ProbeRef(e.probe_id, e.probe_digest) for k, e in catalog.active().items()}
    return bundle_cli._mint(contract, refs[PE])


def _v22_id(contract: BehaviorContract) -> str:
    """The spec id release 2.2.0 compiled a process_effect `contract` to: its version-1 identity, from the probe."""
    return bundle_cli._mint(contract, bundle_cli.ProbeRef(pe.PROBE_ID, V22_DIGEST)).id


def _migrate(doc: dict) -> tuple[int, dict | None, str, dict | None]:
    """`aisef bundle migrate` on `doc`, as the command runs it: (exit status, the report printed, stderr, the candidate
    written). A refusal is an exit status and a line on stderr: nothing is raised, printed or written."""
    out, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        src, dst = pathlib.Path(d, "in.json"), pathlib.Path(d, "out.json")
        src.write_text(json.dumps(doc), encoding="utf-8")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bundle_cli.main(["migrate", str(src), "--out", str(dst)])
        candidate = json.loads(dst.read_text(encoding="utf-8")) if dst.exists() else None
    return code, (json.loads(out.getvalue()) if out.getvalue().strip() else None), err.getvalue(), candidate


class Cr8Command(unittest.TestCase):
    """What `aisef bundle migrate` does with a bundle release 2.2.0 wrote. Named to run before Cr8Identity: a release
    table that lost or moved a row is first reported as what the command then does, not as a table lookup."""

    def test_migrate_rebinds_the_historical_v22_process_effect_spec_from_its_release(self):
        c = _contract()
        code, report, err, candidate = _migrate(_bundle(c, _v22_id(c)))
        self.assertEqual(code, 0, err)      # a 2.2.0 bundle is migrated, not refused as a spec no release compiles
        self.assertEqual(report["mapping"], {_v22_id(c): {"to": _current_spec(c).id, "from_release": "2.2.0"}})
        self.assertEqual([o["product_proof_spec_id"] for o in candidate["plan"]["obligations"]], [_current_spec(c).id])
        # process_effect moved 1 -> 2 since 2.2.0 and the change selects the contract: its approval is withheld
        self.assertEqual([(r["contract"], r["why"]) for r in report["approvals_withheld"]], [("BC-PE", "semantic")])
        self.assertEqual([(ch["contract"], ch["from"], ch["to"]) for ch in report["semantic_changes"]],
                         [("BC-PE", {"release": "2.2.0", "capability_version": 1}, {"capability_version": 2})])

    def test_migrate_withholds_only_process_effect_of_a_v22_bundle_that_holds_the_other_probes(self):
        """A contract no criterion names takes the bundle's release — 2.2.0, by its process_effect spec — and migrate
        reads that release's row for the contract's probe. 2.2.0 ran file_artifact at capability 3, python_callable_v2
        and cli_invocation at 1, which is what they are now: nothing is read as changed and each approval is kept. A
        file_artifact count read from capability 1 (2.0.0's) would be withheld by PM-9/PM-11; a row of another
        probe's identity would be withheld as not comparable."""
        c = _contract()
        code, report, err, candidate = _migrate(_bundle(c, _v22_id(c), unplanned=_others()))
        self.assertEqual(code, 0, err)
        self.assertEqual([r["contract"] for r in report["approvals_withheld"]], ["BC-PE"])   # only process_effect moved
        self.assertEqual(
            {g["probe"]: (g["contracts"], g["from"], g["to"], g["consulted"])
             for g in report["approvals_kept_grounds"]},
            {"probe.file_artifact": (["BC-FA"], {"release": "2.2.0", "capability_version": 3},
                                     {"capability_version": 3}, []),
             "probe.python_callable_v2": (["BC-PC"], {"release": "2.2.0", "capability_version": 1},
                                          {"capability_version": 1}, []),
             "probe.cli_invocation": (["BC-CLI"], {"release": "2.2.0", "capability_version": 1},
                                      {"capability_version": 1}, [])})
        self.assertEqual(sorted(a["contract_id"] for a in candidate["approvals"]), ["BC-CLI", "BC-FA", "BC-PC"])


class Cr8Identity(unittest.TestCase):
    def test_the_bump_moved_the_capability_identity(self):
        """process_effect is at version 2 and its active digest is the version-2 digest; the version-1 digest (what a
        2.2.0 bundle names) is what RELEASES["2.2.0"] records — retained, not rewritten."""
        self.assertEqual(pe.CAPABILITY_VERSION, 2)
        self.assertEqual(pe.DIGEST, hashlib.sha256(
            __import__("json").dumps([pe.PROBE_ID, 2, list(pe.CLASSES)]).encode("utf-8")).hexdigest())
        self.assertNotEqual(pe.DIGEST, V22_DIGEST)
        recorded = bundle_cli.RELEASES.get("2.2.0", {}).get("probes", {}).get(PE)   # a lost row fails the next line
        self.assertEqual(recorded, (pe.PROBE_ID, V22_DIGEST, 1))
        self.assertEqual(catalog.active()[PE].probe_digest, pe.DIGEST)   # active catalog is the new identity

    def test_historical_v22_bundle_is_refused_under_the_active_probes_no_silent_rebind(self):
        c = _contract()
        old_id = _v22_id(c)
        self.assertNotEqual(old_id, _current_spec(c).id)
        with self.assertRaises(B.BundleError) as e:
            B.load(_bundle(c, old_id))
        self.assertIn("earlier release", str(e.exception))   # it points the operator to migrate/verify-for-identity

    def test_load_for_release_verifies_the_historical_v22_bundle_for_identity(self):
        """CR-8: the 2.2.0 bundle loads under its own release's probes and reproduces its own bundle_digest (the bytes),
        with no execution and no re-binding — in contrast to migrate, which changes the digest."""
        c = _contract()
        old_id = _v22_id(c)
        data = _bundle(c, old_id)
        try:
            project = bundle_cli.load_for_release(data, "2.2.0")
        except B.BundleError as e:      # the product's refusal, stated as the failed expectation it is
            self.fail(f"the historical 2.2.0 bundle does not load under its own release: {e}")
        self.assertEqual(project.digest, hashlib.sha256(B._canonical(dict(data))).hexdigest())
        self.assertIn(old_id, project.specs)                      # the historical spec id resolves
        self.assertEqual(project.specs[old_id].probe_digest, V22_DIGEST)   # under the version-1 identity

    def test_fresh_v23_bundle_uses_the_new_identity(self):
        c = _contract()
        spec = _current_spec(c)
        project = B.load(_bundle(c, spec.id, current=True))
        self.assertEqual(project.digest, hashlib.sha256(B._canonical(dict(_bundle(c, spec.id, current=True)))).hexdigest())
        self.assertEqual(project.specs[spec.id].probe_digest, pe.DIGEST)   # the version-2 identity
        self.assertNotIn(V22_DIGEST, {s.probe_digest for s in project.specs.values()})

    def test_mixing_the_two_identities_for_one_criterion_is_a_probe_mismatch(self):
        """A record under the historical identity and one under the new identity have different comparability digests,
        which orchestrate.proof.prove turns into PROBE_MISMATCH (proof.py:97), never a proof (RFC §16)."""
        def record(digest: str) -> ProbeRecord:
            return ProbeRecord.create(spec_id="PPS-x", semantic_hash="s" * 16, probe_id=pe.PROBE_ID,
                                      probe_digest=digest, revision="a" * 40, enforcement=Enforcement.PARTIAL,
                                      result=Executed(BehaviorVerdict.SATISFIED))
        old, new = record(V22_DIGEST), record(pe.DIGEST)
        self.assertNotEqual(old.comparability, new.comparability)        # => FailureCode.PROBE_MISMATCH
        self.assertEqual(record(pe.DIGEST).comparability, new.comparability)   # same identity is comparable (control)

    def test_load_for_release_is_fail_closed(self):
        c = _contract()
        data = _bundle(c, _v22_id(c))
        with self.assertRaises(bundle_cli.MigrationError):
            bundle_cli.load_for_release(data, "9.9.9")             # no such release
        self.assertIn("2.2.0", bundle_cli.RELEASES)                # the release this test moves must exist
        moved = {**bundle_cli.RELEASES["2.2.0"], "compiler_digest": "f" * 64}
        with mock.patch.dict(bundle_cli.RELEASES, {"2.2.0": moved}):
            with self.assertRaises(bundle_cli.MigrationError):      # a release whose compiler moved is refused, not guessed
                bundle_cli.load_for_release(data, "2.2.0")


if __name__ == "__main__":
    unittest.main()
