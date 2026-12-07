#!/usr/bin/env python3
"""FG-1 harness — the ONE file that calls shipped product code. It calls it UNCHANGED and patches nothing.

Throwaway measurement code. Run as a child process by product_rows.py, with PYTHONPATH = the checkout's root and
TMPDIR = a directory of the harness. One JSON object per line on stdout.

  fixture  {"base": dir}
      Makes a run directory with the unmodified product and the FAKE client of the product's own end-to-end test
      (tests/v2/test_app_run.py: "a one-story calc project, a fake client that writes the story's code"). The fake is
      a small Python script that the fixture writes into the run's own temporary directory under the file name
      `opencode`; it is started by its absolute path. The real client is never looked up and is not on PATH.
      Entry used: the LIBRARY function aisef2.app.run.execute (as that test does). What it returned is recorded; that
      note is not a judged result (FEASIBILITY-GATE-FG1.rev2.md §1, rule 8).
  calibrate {"interpreter": path or null, "shim_log": path or null,
             "extra": [{"probe_id", "observation_class", "name", "fixture"}]}
      Two things, both with calibration_env(interpreter) and the shipped functions unchanged.
      (1) Per fixture, for the row-by-row comparison FG-3.1 asks for: the statements of calibrate()'s loop
          (aisef2/probe/calibration.py:117-124), called from here, because calibrate() itself returns a record or
          raises and gives no verdict and reason per fixture. THIS IS THE HARNESS CALLING THE SHIPPED FUNCTIONS
          fixture_spec, run_probe and bound_result IN THE ORDER calibrate() DOES; it is not calibrate(). Each line says
          whether the result was an executed verdict, and how often the shim was started from outside for it.
      (2) The shipped calibrate() itself, once per record: whether it returned a record or raised (a second line kind,
          "shipped_calibrate"). That is the function the specification names; it is recorded beside (1).
  tests    {"candidate": dir, "interpreter": path, "story": id, "paths": [...], "roots": [...], "timeout": s,
            "extra_targets": [...]}
      aisef2.quality.test_execution.execute, as the product calls it (aisef2/orchestrate/quality.py:53-54).
"""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def say(**k):
    print(json.dumps(k, default=str), flush=True)


def fixture_module():
    """tests/v2/test_app_run.py loaded BY FILE. Importing it as tests.v2.test_app_run would run tests/__init__.py and
    tests/v2/__init__.py, which arm the test tiers over the whole checkout; the harness wants only this module's
    helpers and constants (the fake client, the one-story project, the fake provider)."""
    spec = importlib.util.spec_from_file_location("fg1_fixture_test_app_run",
                                                  os.path.join(ROOT, "tests", "v2", "test_app_run.py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def cmd_fixture(a):
    T = fixture_module()
    from aisef2.app import bundle, settings
    from aisef2.app import run as R
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="run-", dir=a["base"])).resolve()
    baseline = T.make_repo(tmp / "source")
    bundle_doc = T.project_bundle(baseline)
    project = bundle.load(bundle_doc)
    st = settings.load(T.SETTINGS)
    fake = tmp / "client" / "opencode"          # the product's own FAKE client (test_app_run.py:153-157), not the real one
    fake.parent.mkdir()
    fake.write_text(f"#!{sys.executable}\nADD = {T.ADD!r}\nTEST = {T.TEST!r}\n" + T.FAKE_CLIENT)
    fake.chmod(0o755)
    (fake.parent / "mode").write_text("write")
    os.environ.update(T.client_config(tmp))     # the fixture's own client configuration, in the run's temporary directory
    t0 = time.time()
    rec = R.execute(project, st, tmp / "source", tmp / "out", client_exe=str(fake), cals=T.calibrations(),
                    transport=T.provider())
    story = project.order()[0]
    candidates = [s["candidate"] for s in rec.get("sessions", []) if s.get("role") == "developer" and s.get("candidate")]
    say(tmp=str(tmp), out=str(tmp / "out"), entry="library: aisef2.app.run.execute", seconds=round(time.time() - t0, 2),
        returned={k: rec.get(k) for k in ("delivery_verdict", "delivery_blocked_by", "story_outcomes", "final_main",
                                           "plan_quality_verdict", "scanner", "failure")},
        anchor=R.anchor_in(tmp / "out"), candidate=candidates[-1] if candidates else None, story=story,
        paths=list(project.stories[story]["tests"]), roots=sorted(project.product_roots),
        timeout=st.timeouts_s["tool"], bundle=bundle_doc, baseline=baseline)


def cmd_calibrate(a):
    from aisef2.app.calibrations import CALIBRATIONS
    from aisef2.probe import catalog
    from aisef2.probe.calibration import FIXTURE_REVISION, calibrate, calibration_env, executing, fixture_spec
    from aisef2.probe.protocol import RevisionRef, bound_result, run_probe
    from aisef2.product.outcome import Executed
    interpreter = a.get("interpreter") or sys.executable
    env = calibration_env(interpreter)
    registry = catalog.registry()
    active = {e.probe_id: e for e in catalog.CATALOG if e.active}
    rows = [(r["probe_id"], r["observation_class"], side, os.path.join(ROOT, r[f"{side}_fixture"]),
             executing(active[r["probe_id"]].factory()) == r["probe_digest"])
            for r in CALIBRATIONS for side in ("positive", "negative")]
    rows += [(x["probe_id"], x["observation_class"], x["name"], x["fixture"], None) for x in a.get("extra", [])]
    def outer_starts() -> int:
        try:
            return open(a["shim_log"], encoding="utf-8").read().split().count("outer") if a.get("shim_log") else 0
        except OSError:
            return 0

    for probe_id, cls, side, fixture, current in rows:
        t0, started, executed = time.time(), outer_starts(), False
        try:
            probe = active[probe_id].factory()
            fixture = pathlib.Path(fixture)
            spec = fixture_spec(probe, fixture)
            asked = registry.observation_class(probe.id, probe.digest, spec)
            if asked != cls:
                verdict, reason = "NOT_RUN", f"fixture asks for {asked!r}, not {cls!r}"
            else:
                at = RevisionRef(FIXTURE_REVISION, str((fixture / "checkout").resolve()))
                result = bound_result(run_probe(probe, spec, at, env), spec=spec, revision=at.sha,
                                      enforcement=probe.enforcement())
                executed = isinstance(result, Executed)
                if executed:
                    verdict = result.behavior_verdict.value
                    reason = result.reason.value if result.reason is not None else ""
                else:
                    verdict, reason = result.status.value, result.detail
        except BaseException as e:      # InvariantError derives from BaseException; RangeEscaped and others propagate
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            verdict, reason = "RAISED", f"{type(e).__name__}: {e}"
        say(probe_id=probe_id, observation_class=cls, side=side, verdict=verdict, reason=reason, executed=executed,
            shim_outer_starts=outer_starts() - started, digest_current=current, seconds=round(time.time() - t0, 3),
            interpreter=interpreter)
    for r in CALIBRATIONS:              # (2) the shipped calibrate(), as shipped
        t0 = time.time()
        try:
            calibrate(active[r["probe_id"]].factory(), r["observation_class"],
                      pathlib.Path(ROOT, r["positive_fixture"]), pathlib.Path(ROOT, r["negative_fixture"]), env, time.time,
                      registry=registry, names=(r["positive_fixture"], r["negative_fixture"]))
            outcome = "returned a record"
        except BaseException as e:
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            outcome = f"raised {type(e).__name__}: {e}"[:400]
        say(shipped_calibrate=r["probe_id"], observation_class=r["observation_class"], outcome=outcome,
            seconds=round(time.time() - t0, 3), interpreter=interpreter)


def cmd_tests(a):
    from aisef2.quality import test_execution as te
    tests = te.DeveloperTests(a["story"], tuple(a["paths"]))
    deps = te.Dependencies(frozenset(), frozenset(a["roots"]))
    targets = (*tests.paths, *a.get("extra_targets", []), te.MEASURE)
    t0 = time.time()
    try:
        report, execution = te.execute(te.UNITTEST, a["candidate"], tests, deps, interpreter=a["interpreter"],
                                       targets=targets, timeout_s=a["timeout"])
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        say(raised=f"{type(e).__name__}: {e}", seconds=round(time.time() - t0, 3))
        return
    rs = report.result_set
    say(interpreter=a["interpreter"], launched=report.launched, exit_code=report.exit_code, signalled=report.signalled,
        timed_out=report.timed_out, execution=te.to_json(execution),
        cases=None if rs is None else sorted([c.id, c.path, c.outcome] for c in rs.cases),
        collection_errors=None if rs is None else sorted([e.path, e.kind, e.module] for e in rs.collection_errors),
        output_tail=report.stderr[-1500:], seconds=round(time.time() - t0, 3))


if __name__ == "__main__":
    {"fixture": cmd_fixture, "calibrate": cmd_calibrate, "tests": cmd_tests}[sys.argv[1]](json.loads(sys.argv[2]))
