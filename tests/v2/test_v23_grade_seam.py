"""The grade seam in `aisef2/orchestrate/story_runner.py` (B5, docs/v2.3/drafts/B5-GRADE-CONTRACT.md §10) leaves a
normal run exactly where it was.

`StoryInputs.candidate` is None for every run; the journal of a normal one-story `aisef run` — the fixture of
tests/v2/test_app_run.py, its fake client and fake provider — is then the event sequence it was before the seam
existed. NORMAL_RUN was captured on the unmodified integration head f41d93d8 (2026-12-03) and is pinned here, not
re-derived: a seam that leaked into the normal path (a skipped developer request, a skipped review, an extra quality
stage) changes it. The byte-level pin of every typed path against v2.2.0 is tests/v23/test_v23_story_golden.py; what
the seam does when a candidate IS given is tests/v2/test_v23_grade.py."""

from __future__ import annotations

import dataclasses
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.orchestrate import story_runner as sr  # noqa: E402
from tests.v2 import test_app_run as A  # noqa: E402

ACQUIRED, RELEASED = "story/resource-acquired", "story/resource-released"
NORMAL_RUN = [
    "run/begin", *["capability/resolved"] * 11, "run/spec-resolved", "plan/frozen",
    "story/begin", *[ACQUIRED] * 4, "probe/evaluated", "story/admitted", RELEASED, "gate/check",
    "provider/request", "provider/result", "gate/check",                                    # DEVELOP
    ACQUIRED, RELEASED, "probe/evaluated", ACQUIRED, RELEASED, "probe/evaluated", "proof/verified", "gate/check",
    *[ACQUIRED] * 3, "tests/adequacy", *[RELEASED] * 3, "gate/check",                       # QUALITY
    "provider/request", "provider/result", "gate/check",                                    # the review
    ACQUIRED, "tool/invoked", "tool/result", RELEASED, "gate/check",                        # the scan
    "gate/check",                                                                           # the merge
    ACQUIRED, RELEASED, "probe/evaluated", ACQUIRED, RELEASED, "probe/evaluated", "proof/verified", "gate/check",
    "gate/decision", "story/commit", "story/dispose", *[RELEASED] * 3, "story/end", "run/dispose-begin", "run/end"]


class TheSeamIsOff(unittest.TestCase):
    def test_a_story_has_no_given_candidate_unless_one_is_passed(self):
        fields = dataclasses.fields(sr.StoryInputs)
        self.assertEqual((fields[-1].name, fields[-1].default), ("candidate", None))
        self.assertEqual([f.name for f in fields[:-1]],
                         ["specs", "probes", "env", "story_tests", "regression_tests", "deps", "runner", "completed",
                          "legacy", "declarations", "migration_table", "test_interpreter"])


@unittest.skipUnless(os.name == "posix", "the fake client is a script started by its shebang")
class NormalRun(A.ProductBase):
    def test_a_normal_run_writes_the_event_sequence_it_wrote_before_the_seam(self):
        rec = self.execute()
        events = self.journal().events
        self.assertEqual(len(NORMAL_RUN), 68)
        self.assertEqual([e.type for e in events], NORMAL_RUN)
        self.assertEqual(rec["delivery_verdict"], "PASS")
        owners = [e.data["budget_owner"] for e in events if e.type == "provider/request"]
        self.assertEqual(owners, ["DEVELOPER", "REVIEW"])
        self.assertEqual([e.data["check"] for e in events if e.type == "gate/check"],
                         ["S1:admission", "S1:developer", "S1:proof:C-ADD", "S1:quality", "S1:review", "S1:security",
                          "S1:merge", "S1:post-merge:C-ADD"])


if __name__ == "__main__":
    unittest.main()
