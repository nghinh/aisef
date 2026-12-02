"""Write a run directory with the RELEASED 2.2.0 kernel (tag v2.2.0 -> da3ea33f, `git archive v2.2.0 aisef2`), offline:
the calc project of v2.2.0's own tests/v2/test_app_run.py with its criterion on a process_effect contract (the probe whose
capability moved 1 -> 2 in v2.3), plus approved, unplanned python_callable and cli_invocation contracts. Then 2.2.0's
own `aisef run --verify` on the evidence copy: exactly the files EVIDENCE.json binds, and it (repo/, work/, the test
venv and the run lease are not evidence; without repo/ verify skips only the final_main comparison).

How the committed fixture process_effect/ was made (offline; nothing here runs in the suite):

    git archive v2.2.0 aisef2 tests/v2/test_app_run.py | tar -x -C V220
    PYTHONPATH=V220 python3 -P tests/v2/fixtures/historical_v22/make_process_effect_run.py V220 WORKDIR \
        tests/v2/fixtures/historical_v22/process_effect

It refuses to run under any kernel but 2.2.0's (kernel_digest c2d356b1..., closure-evidence/v2/release/
V2.2.0-RC2-FREEZE.json "kernel"). WORKDIR keeps the whole run directory and gen_summary.json (2.2.0's verdicts). WORKDIR and the fixture directory
must not exist yet: the script refuses to overwrite and deletes nothing.
A regenerated fixture is a different run (other timestamps and digests): the test's constants change with it."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import sys
from unittest import mock

V220, WORK, FIX = (pathlib.Path(p).resolve() for p in sys.argv[1:4])
import aisef2  # noqa: E402
assert pathlib.Path(aisef2.__file__).resolve().is_relative_to(V220), aisef2.__file__
from aisef2.app import adapters as ad, bundle, cli, settings  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from aisef2.app.verify import verify  # noqa: E402
from aisef2.arch.enums import ObligationRole, Polarity, SubjectAbsence, SubjectKind  # noqa: E402
from aisef2.plan.obligation import EXPECTED_AT_PARENT, NOT_PREREGISTERED, Plan, PlanObligation  # noqa: E402
from aisef2.probe import catalog  # noqa: E402
from aisef2.probe.calibration import ProbeCapabilityCalibration, executing  # noqa: E402
from aisef2.product.approval import ContractApproval, Requirement  # noqa: E402
from aisef2.product.compiler import ProbeRef, compile_spec  # noqa: E402
from aisef2.product.contract import BehaviorContract, Subject  # noqa: E402

KERNEL_2_2_0 = "c2d356b1cb1ed66652a6c1c88a4e7bd0fe962223430f131575de9432d9e334a0"
assert R.kernel_digest() == KERNEL_2_2_0, R.kernel_digest()
spec = importlib.util.spec_from_file_location("fx220", V220 / "tests" / "v2" / "test_app_run.py")
fx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fx)
PE, PC, CI = SubjectKind.PROCESS_EFFECT, SubjectKind.PYTHON_CALLABLE, SubjectKind.CLI_INVOCATION

WORK.mkdir(parents=True)   # refuses an existing WORKDIR: this script deletes nothing
baseline = fx.make_repo(WORK / "source")
req = Requirement.create(id="R-ADD", text="app.calc.add(a, b) returns the sum of a and b", source="docs/requirements.md 1.1")
mk = lambda cid, kind, loc, stim, obs: BehaviorContract.create(  # noqa: E731
    id=cid, requirement_ids=(req.id,), subject=Subject(kind, loc), stimulus=stim, observable=obs,
    polarity=Polarity.MUST_HOLD, subject_absence=SubjectAbsence.REQUIRES_SUBJECT, rationale="the requirement's own example")
pe_c = mk("BC-ADD-PE", PE, "app.calc:add", {"scenario": [{"step": "call", "args": [2, 3], "kwargs": {}}]},
          {"returns": 5, "within_s": 10})
pc_c = mk("BC-ADD-PC", PC, "app.calc:add", {"args": [2, 3]}, {"returns": 5, "within_s": 10})
ci_c = mk("BC-CALC-CLI", CI, "app.calc:__main__", {"argv": []}, {"exit_code": 0, "within_s": 5})
contracts = (pe_c, pc_c, ci_c)
approvals = tuple(ContractApproval(req.id, req.requirement_hash, c.id, c.contract_hash, "human:fixture-owner", 1.0, ())
                  for c in contracts)
act = catalog.active()
refs = {k: ProbeRef(e.probe_id, e.probe_digest) for k, e in act.items()}
pe_spec = compile_spec(pe_c, requirements={req.id: req}, approvals=approvals, probes=refs)
plan = Plan.create(id="PLAN-CALC-PE", baseline=baseline, plan_quality_policy=NOT_PREREGISTERED, obligations=(
    PlanObligation("C-ADD", pe_spec.id, "S1", ObligationRole.INTRODUCE, EXPECTED_AT_PARENT[ObligationRole.INTRODUCE], (),
                   "S1 introduces addition"),))
data = bundle.dump(name="calc-pe", description="A calculator; its criterion observed by process_effect (2.2.0).",
                   requirements_path="docs/requirements.md",
                   requirements_sha256=hashlib.sha256(fx.REQUIREMENTS.encode()).hexdigest(), product_roots=("app", "tests"),
                   requirements=(req,), contracts=contracts, approvals=approvals, plan=plan,
                   facts={"C-ADD": {"requirement": "R-ADD", "section": "§1", "clause": "1.1",
                                    "clause_text": "app.calc.add(a, b) returns the sum of a and b", "subject": "app.calc:add"}},
                   stories={"S1": {"depends_on": [], "tests": ["tests/test_add.py"]}})
project = bundle.load(data)
cals = tuple(ProbeCapabilityCalibration(act[k].probe_id, executing(act[k].factory), cls, "fixture:positive", "fixture:negative", 1.0)
             for k, cls in ((PE, "scenario_returns"), (PC, "returns"), (CI, "exit_code")))
client = WORK / "client" / "opencode"      # the fixture's FAKE client script (tests/v2/test_app_run.py), by path
client.parent.mkdir()
client.write_text(f"#!{sys.executable}\nADD = {fx.ADD!r}\nTEST = {fx.TEST!r}\n" + fx.FAKE_CLIENT)
client.chmod(0o755)
(client.parent / "mode").write_text("write")
with mock.patch.object(ad, "scanner", lambda: ad.NoScanner()), mock.patch.dict(os.environ, fx.client_config(WORK)):
    rec = R.execute(project, settings.load(fx.SETTINGS), WORK / "source",
                    WORK / "out", client_exe=str(client), cals=cals, transport=fx.provider())
assert (rec["delivery_verdict"], rec["story_outcomes"]) == ("PASS", {"S1": ["COMMIT"]}), {k: rec.get(k) for k in (
    "delivery_verdict", "story_outcomes", "failure", "admission", "story_errors")}
assert rec["kernel_digest"] == KERNEL_2_2_0

(FIX / "run").mkdir(parents=True)   # refuses an existing fixture: remove the old one by hand first
(FIX / "project.json").write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
for rel in [*json.loads((WORK / "out" / R.MANIFEST).read_text(encoding="utf-8"))["files"], R.MANIFEST]:
    (FIX / "run" / rel).parent.mkdir(parents=True, exist_ok=True)       # the evidence the manifest binds, and it
    shutil.copyfile(WORK / "out" / rel, FIX / "run" / rel)
full = verify(project, WORK / "out")
o = io.StringIO()
with contextlib.redirect_stdout(o):
    code = cli.run(["--verify", "--project", str(FIX / "project.json"), "--out", str(FIX / "run")])
copy = json.loads(o.getvalue())
summary = {"writer": "tag v2.2.0 aisef2 (git archive), kernel_digest " + R.kernel_digest(),
           "pe_spec_id_v22": pe_spec.id, "pe_probe_digest_v22": pe_spec.probe_digest,
           "bundle_digest": project.digest, "anchor": R.anchor_in(WORK / "out"),
           "v220_verify_full_run_dir": full, "v220_cli_verify_fixture_copy": {"exit": code, "stdout": copy},
           "fixture_files": sorted(str(p.relative_to(FIX)) for p in FIX.rglob("*") if p.is_file())}
(WORK / "gen_summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
print(json.dumps({k: summary[k] for k in ("pe_spec_id_v22", "bundle_digest", "anchor")}, indent=1))
print("2.2.0 verify (full dir):", full["verdict"], full["problems"], "| 2.2.0 `aisef run --verify` on fixture copy: exit",
      code, copy["verdict"], copy["problems"], copy["notes"])
