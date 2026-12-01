"""CR-8 / CR-4 (docs/v2.3/COMPATIBILITY-MATRIX.md; RELEASE-CHARTER §2 "versioned-evidence read of historical 2.2 runs"):
`aisef run --verify` of a run the RELEASED 2.2.0 kernel wrote, whose criterion probe.process_effect observes — the probe
whose capability moved 1 -> 2 in v2.3, so this release's probes no longer compile the run's bundle.

The fixture (fixtures/historical_v22/process_effect/, made by fixtures/historical_v22/make_process_effect_run.py) was
written offline by tag v2.2.0's own kernel (kernel_digest c2d356b1…, the published wheel's): v2.2.0's calc project of
tests/v2/test_app_run.py with its criterion on process_effect, approved and unplanned python_callable and
cli_invocation contracts, its fake client and provider. `run/` holds exactly the files its EVIDENCE.json binds, and it.
2.2.0's own `aisef run --verify` of it: exit 0, VERIFIED, no problem, no note, delivery PASS, 68 events (V220)."""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle, cli  # noqa: E402

FIX = ROOT / "tests" / "v2" / "fixtures" / "historical_v22" / "process_effect"
ANCHOR = "ca4f21fa39f4bc3aa28a3d1bd0438108836d67a16eca02f1dc6b67ff27084b0c"     # the anchor the 2.2.0 run printed
#: what 2.2.0's own `aisef run --verify` printed for this fixture (the generator's gen_summary.json), notes aside
V220 = {"verdict": "VERIFIED", "problems": [], "delivery_verdict": "PASS", "journal_events": 68, "evidence_anchor": ANCHOR}


def _verify(run: pathlib.Path, *extra: str) -> tuple[int, dict | None, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        code = cli.run(["--verify", "--project", str(FIX / "project.json"), "--out", str(run), *extra])
    return code, (json.loads(o.getvalue()) if o.getvalue().strip() else None), e.getvalue()


class HistoricalVerify(unittest.TestCase):
    def test_the_fixture_is_a_bundle_this_release_does_not_compile(self):
        with self.assertRaises(bundle.BundleError) as e:     # otherwise the next test proves nothing about CR-8
            bundle.read(FIX / "project.json")
        self.assertIn("earlier release", str(e.exception))

    def test_a_run_the_released_2_2_0_kernel_wrote_verifies_as_2_2_0_verified_it(self):
        for extra in ((), ("--expect-anchor", ANCHOR)):
            with self.subTest(extra=extra):
                code, doc, err = _verify(FIX / "run", *extra)
                self.assertEqual(code, 0, f"`aisef run --verify` refused or refuted a 2.2.0 run: {err or doc}")
                self.assertEqual({k: doc[k] for k in V220}, V220)
                self.assertTrue(any("release 2.2.0" in n and "CR-8" in n for n in doc["notes"]), doc["notes"])

    def test_verifying_under_an_earlier_release_still_refutes_a_changed_run(self):
        with tempfile.TemporaryDirectory() as t:
            run = pathlib.Path(t, "run")
            shutil.copytree(FIX / "run", run)
            rec = json.loads((run / "RUN.json").read_text(encoding="utf-8"))
            (run / "RUN.json").write_text(json.dumps({**rec, "delivery_verdict": "FAIL"}), encoding="utf-8")
            code, doc, err = _verify(run)
        self.assertEqual((code, doc and doc["verdict"]), (1, "REFUTED"), err)
        self.assertTrue(any("evidence manifest does not match" in p for p in doc["problems"]), doc["problems"])
        self.assertIn("the record says FAIL; the journal re-derives PASS", doc["problems"])

    def test_only_verify_takes_an_earlier_release_identity(self):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = cli.run(["--check", "--project", str(FIX / "project.json"), "--settings", str(FIX / "absent.json"),
                            "--repo", str(FIX / "absent")])
        self.assertEqual((code, o.getvalue()), (2, ""))
        self.assertIn("refused: the plan names 1 spec(s) no approved contract compiles to", e.getvalue())


if __name__ == "__main__":
    unittest.main()
