"""What the operator acts on when `aisef bundle` refuses: three refusals, through the command itself.

An operator who runs `aisef bundle continue` or `aisef bundle seal` and is refused has exit status 2 and one stderr
line, `refused: ...`, and nothing else: no file is written and the exception never reaches them. That line has to say
what failed, which file or run it is, and what to do next. These tests drive `bundle_cli.main` the way the console
script does and pin exactly that information, not the wording around it:

* `continue --expect-anchor` on a run that has no evidence manifest (a run killed before its record): the line names
  the run, the manifest and the anchor, says the anchor cannot be checked, and says that without `--expect-anchor` a
  continuation proves consistency only. That way on is real: the same command without the flag continues the run, and
  its report says the anchor was not checked. (`_authentic`: the tail after the anchor.)
* `continue` on a journal that is not the one the run wrote, or that is not a journal at all: the journal's path is a
  token of its own, ended by ": ", so the operator can copy it; it is the file to restore, and the line says to restore
  it from a faithful copy. (`_journal`: the separator between the path and the reader's error.)
* `seal --keep-approvals-from OLD` where OLD does not load: the line says that the bundle to keep approvals from is the
  input that does not load (not the authoring document, and not some unnamed KeyError), and the authoring document
  seals on its own. (`exposure_of`: the prefix that names the input.)

The run directories and the journals are the lineage tests' own (`test_v21_pw_lineage_continue.Continuation`: a real
repository, a real bundle, journals from the kernel's writer); the authoring document is the migrate tests' own.
Offline; no client, no provider, no subprocess beyond git."""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle_cli  # noqa: E402
from aisef2.app import run as R  # noqa: E402
from tests.v2 import test_v21_migrate_semantics as migrate_tests  # noqa: E402
from tests.v2 import test_v21_pw_lineage_continue as lineage_tests  # noqa: E402


def aisef_bundle(*argv) -> tuple[int, str, str]:
    """`aisef bundle ARGV...`: (exit status, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = bundle_cli.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class TheContinueRefusalSaysWhatToDo(lineage_tests.Continuation):
    def continue_(self, run: pathlib.Path, *extra: str) -> tuple[int, str, str, pathlib.Path]:
        bundle_file = self.tmp / "bundle.json"
        bundle_file.write_text(json.dumps(self.doc), encoding="utf-8")
        out = pathlib.Path(tempfile.mkdtemp(dir=self.tmp)) / "continued.json"     # a new path each time
        return (*aisef_bundle("continue", bundle_file, "--from-run", run, "--out", out, *extra), out)

    def refusal(self, run: pathlib.Path, *extra: str) -> str:
        """The one stderr line of a refusal (exit 2, nothing on stdout, no continuation written)."""
        code, stdout, stderr, out = self.continue_(run, *extra)
        self.assertEqual((code, stdout), (2, ""), stderr)
        self.assertFalse(out.exists(), "a refusal writes nothing")
        self.assertEqual(stderr.count("\n"), 1, stderr)
        return stderr.rstrip("\n")

    def test_an_anchor_that_cannot_be_checked_names_the_run_and_the_way_on(self):
        run = self.run_dir(self.delivered(), record=False)      # killed before its record: no RUN.json, no manifest
        expect = "a" * 64
        line = self.refusal(run, "--expect-anchor", expect)
        self.assertTrue(line.startswith("refused: EVIDENCE_MISSING: "), line)
        for named in (str(run), R.MANIFEST, expect[:12]):         # which run, which file, which anchor
            self.assertIn(named, line)
        self.assertIn("cannot be checked", line)
        # the way on, as the operator reads it: drop the flag and get a consistency-only continuation
        self.assertIn("without --expect-anchor a continuation proves consistency only", line)
        code, stdout, stderr, out = self.continue_(run)
        self.assertEqual((code, stderr), (0, ""))
        self.assertTrue(out.is_file())
        self.assertIs(json.loads(stdout)["anchor_checked"], False)

    def test_a_journal_that_is_not_the_one_written_is_named_as_the_file_to_restore(self):
        lines = self.delivered().split("\n")
        lines[1] = lines[1].replace("PLAN-1", "PLAN-9")        # same length, still JSON: the chain no longer links
        for code, journal in (("EVIDENCE_INTEGRITY", "\n".join(lines)), ("EVIDENCE_MALFORMED", "this is not a journal\n")):
            with self.subTest(code):
                run = self.run_dir(journal)                      # RUN.json names these very bytes: not the finding
                line = self.refusal(run)
                head = f"refused: {code}: "
                self.assertTrue(line.startswith(head), line)
                # the first ": "-ended token after the code is the file the operator restores, exactly
                self.assertEqual(line[len(head):].split(": ", 1)[0], str(run / lineage_tests.JOURNAL), line)
                self.assertTrue((run / lineage_tests.JOURNAL).is_file())
                self.assertIn("restore it from a faithful copy", line)


class TheSealRefusalNamesTheBundleThatDoesNotLoad(unittest.TestCase):
    def test_an_old_bundle_that_does_not_load_is_named_as_the_one_to_keep_approvals_from(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        tmp = pathlib.Path(t.name)
        authoring = tmp / "authoring.json"
        authoring.write_text(json.dumps(migrate_tests.SealKeepsTheSameRule.authoring()), encoding="utf-8")
        for name, old, cause in (("no contracts", {"approvals": []}, "'contracts'"),
                                 ("contracts that are not a list", {"approvals": [], "contracts": None}, "TypeError")):
            with self.subTest(name):
                (tmp / "old.json").write_text(json.dumps(old), encoding="utf-8")
                code, stdout, stderr = aisef_bundle("seal", authoring, "--keep-approvals-from", tmp / "old.json",
                                                    "--out", tmp / "new.json")
                self.assertEqual((code, stdout), (2, ""), stderr)
                self.assertFalse((tmp / "new.json").exists(), "a refusal writes nothing")
                self.assertTrue(stderr.startswith("refused: "), stderr)
                self.assertIn("the bundle to keep approvals from does not load", stderr)
                self.assertIn(cause, stderr)
        # the authoring document is not what failed: without OLD the same command seals it
        code, _, stderr = aisef_bundle("seal", authoring, "--out", tmp / "new.json")
        self.assertEqual((code, stderr), (0, ""))
        self.assertTrue((tmp / "new.json").is_file())


if __name__ == "__main__":
    unittest.main()
