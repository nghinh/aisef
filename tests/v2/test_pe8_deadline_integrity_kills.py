"""PE8-DEADLINE-INTEGRITY kill tests (owner ruling 2026-11-29 §4; FINDING-PE8-DEADLINE-INTEGRITY-001, Ruling D).

Red-before/green-after over the seven round-v2.3 F5 survivors of `aisef2/probe/process_effect.py::_watch`
(BASE 2682d1ba): the controller-clock deadline on a PRESENT RESULT (the L995 `_overran` gate), the §9.4
read-to-end (L978) and the protocol read after a decided RESULT (L975/L976). Every test drives the real `_watch` through `ProcessEffectProbe.observe` over the owned-range
double with EXPLICIT authenticated DISPATCHED/COMPLETED stamps — the deadline is the controller's own elapsed,
never the times the parent happened to observe a marker.

The seven survivors and the test that kills each:
- L995 `OBSERVED->UNSUPPORTED` / `->SUBJECT_DEADLINE`     -> PresentResultDeadline (overrun skipped: OBSERVED leaks)
- L995 `OBSERVED->HARNESS_FAILED` / `->NON_CONTROLLER_SIGNAL` -> PresentResultDeadline AND OutrankingResultsAreNeverMasked
  (either the overrun is skipped for OBSERVED, or it is newly applied to the outranking kind and masks it)
- L978 `'RESULT'` emptied                                  -> ResultLandsAtTheBound (the found RESULT is discarded)
- L975 / L976 `'RESULT'` emptied                          -> ProtocolReadFailsClosed (a decided RESULT is read again)

Declared for `aisef2/probe/process_effect.py::_watch` only, through `V23_KILL_APPEND` in validation/v2/mutation.py
(owner ruling 2026-11-30, v2.3.0 release sprint workstream B: a narrow registration under Ruling D, which stays open).
"""

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.arch.enums import BehaviorVerdict  # noqa: E402
from aisef2.probe import cli_invocation as ci, process_effect as pe  # noqa: E402
from aisef2.probe.protocol import Observation, ObservationKind as K, RevisionRef  # noqa: E402
from tests.v2.test_c2_cli_invocation import FakeRange  # noqa: E402
from tests.v2.test_probe_process_effect_units import CALL, NEW, P, env, facts_of, spec  # noqa: E402

S, R = BehaviorVerdict.SATISFIED, BehaviorVerdict.REFUTED
SHA = "89abcdef0123456789abcdef0123456789abcdef"
#: the controller's own stamps: DISPATCHED at 0.0, COMPLETED at 5.0 on its monotonic clock — a 5s scenario
OVERRAN = ("READY", "DISPATCHED 0.0", "COMPLETED 5.0")
DONE = 'RESULT {"subject": "present", "trace": [], "last_returned": 1}'


def ranged(*tags, returncode=0, range_double=None):
    """The owned-range double with the tags written VERBATIM (no `_stamped` helper): the test authors the
    controller's timing evidence explicitly, which is the whole point of this file."""
    return mock.patch.object(pe, "ProcessRange", range_double or FakeRange(tags, returncode))


class _Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.TemporaryDirectory(prefix="aisef2-pe8-deadline-", ignore_cleanup_errors=True)
        cls.addClassCleanup(d.cleanup)
        pathlib.Path(d.name, "store").mkdir()
        cls.at = RevisionRef(SHA, d.name)

    def see(self, s):
        return P.observe(s, self.at, env())


# ------------------------------------------------- the deadline on a PRESENT RESULT (controller's clock, L995)

class PresentResultDeadline(_Probe):
    """A RESULT observed by the parent — even a satisfying one — is SUBJECT_DEADLINE when the controller's own
    DISPATCHED->COMPLETED elapsed exceeds the window (PE8-DEADLINE-INTEGRITY: observation lag never extends a
    deadline, and a present RESULT is judged by the authenticated stamps, not by when the parent read it)."""

    S1 = spec([NEW, CALL], {"returns": 1}, window=1)

    def test_an_observed_RESULT_whose_controller_elapsed_exceeds_the_window_is_the_deadline(self):
        with ranged(*OVERRAN, DONE):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict), (K.SUBJECT_DEADLINE, R))
        self.assertIn("the controller measured 5s from DISPATCHED to COMPLETED", o.detail)

    def test_a_refuting_observed_RESULT_that_overran_is_still_the_deadline(self):
        # the L995 gate reads concluded.kind (OBSERVED), never the verdict: a refuted observation overruns the same
        with ranged(*OVERRAN, 'RESULT {"subject": "present", "trace": [], "last_returned": 2}'):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict), (K.SUBJECT_DEADLINE, R))

    def test_elapsed_exactly_the_window_is_within(self):
        # the boundary is strict: elapsed == window is within (never a false SUBJECT_DEADLINE)
        with ranged("READY", "DISPATCHED 0.0", "COMPLETED 1.0", DONE):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict, facts_of(o)["last_returned"]), (K.OBSERVED, S, 1))


# ------------------------------------------- §9.3: an outranking RESULT is never masked behind SUBJECT_DEADLINE

class OutrankingResultsAreNeverMasked(_Probe):
    """The deadline governs a normal completion only (INV-MUTATION-AUTHORITY, §9.3): a NON_CONTROLLER_SIGNAL, a
    HARNESS_FAILED or a SUBJECT_ABSENT outranks a measured overrun — slowness never hides an integrity event."""

    S1 = spec([NEW, CALL], {"returns": 1}, window=1)

    def test_a_non_controller_signal_outranks_a_measured_overrun(self):
        with ranged(*OVERRAN, 'RESULT {"subject_signal": 9}'):
            o = self.see(self.S1)
        self.assertIs(o.kind, K.NON_CONTROLLER_SIGNAL)

    def test_a_harness_failure_outranks_a_measured_overrun(self):
        with ranged(*OVERRAN, 'RESULT {"harness_failure": "the fault os.replace was not restored"}'):
            o = self.see(self.S1)
        self.assertIs(o.kind, K.HARNESS_FAILED)

    def test_an_absent_subject_outranks_a_measured_overrun(self):
        with ranged(*OVERRAN, 'RESULT {"subject": "absent", "note": "n"}'):
            self.assertEqual(self.see(self.S1), Observation(K.SUBJECT_ABSENT, R, "n"))


# ----------------------------------------------- timing evidence fails closed (missing / forged / inconsistent)

class TimingEvidenceFailsClosed(_Probe):
    """Timing evidence that is missing, malformed, non-finite or out of order fails closed to SUBJECT_DEADLINE —
    never a false OBSERVED/SATISFIED. The stamps are authenticated marker bodies (B1): the subject never holds the
    key, so a forged or inconsistent stamp is the controller's own evidence failing, and it refuses the PASS."""

    S1 = spec([NEW, CALL], {"returns": 1}, window=1)

    def _deadline(self, *tags, why):
        with ranged(*tags, DONE):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict), (K.SUBJECT_DEADLINE, R))
        self.assertIn(why, o.detail)

    def test_a_missing_DISPATCHED_stamp_fails_closed(self):
        self._deadline("READY", "DISPATCHED", "COMPLETED 0.1", why="missing or malformed")

    def test_a_missing_COMPLETED_stamp_fails_closed(self):
        self._deadline("READY", "DISPATCHED 0.0", why="missing or malformed")

    def test_a_malformed_stamp_fails_closed(self):
        self._deadline("READY", "DISPATCHED 0.0", "COMPLETED soon", why="missing or malformed")

    def test_a_non_finite_stamp_fails_closed(self):
        self._deadline("READY", "DISPATCHED 0.0", "COMPLETED inf", why="missing or malformed")

    def test_out_of_order_stamps_fail_closed(self):
        self._deadline("READY", "DISPATCHED 5.0", "COMPLETED 0.0", why="out of order")


# ------------------------------------------------------- §9.4: a RESULT landing at the bound is read, not charged

class ResultLandsAtTheBound(_Probe):
    """A RESULT that surfaces only on the read-to-end — after the window await gave up, while the range still has
    members — is honored and judged by its controller elapsed, never reported SUBJECT_DEADLINE for the parent's
    read timing. The plain double cannot drive this race (it writes the whole marker file at once), so the await
    itself is wrapped: when the RESULT await returns empty-handed, the authenticated COMPLETED+RESULT lines land,
    exactly the §9.4 interleaving the read-to-end exists for."""

    S1 = spec([NEW, CALL], {"returns": 1}, window=0.2)

    def test_a_RESULT_surfacing_on_the_read_to_end_is_the_observation(self):
        class Lingering(FakeRange):
            def members(self):
                return [object()]

            def wait(self, timeout=None):
                return None

        real_await, calls = ci._await, []

        def late(run, path, nonce, key, tag, until):
            state, seen = real_await(run, path, nonce, key, tag, until)
            calls.append(tag)
            if len(calls) == 2 and "RESULT" not in seen:   # the window phase, whatever tag the parent awaited
                k = bytes.fromhex(key)
                with open(path, "a", encoding="utf-8") as f:   # landed at the bound, under the controller's own key
                    for t in ("COMPLETED 0.1", DONE):
                        name, _, body = t.partition(" ")
                        f.write(f"AISEF2-PROBE {name} {nonce} {ci._mac(k, name, body)}"
                                + (f" {body}" if body else "") + "\n")
            return state, seen

        rng = Lingering(("READY", "DISPATCHED 0.0"), None)   # no RESULT visible while the window await polls
        with ranged(range_double=rng), mock.patch.object(ci, "_await", late):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict), (K.OBSERVED, S), o.detail)
        self.assertEqual(facts_of(o)["last_returned"], 1)


# --------------------------------------- protocol-read integrity: a decided RESULT is never un-decided (L975/L976)

class ProtocolReadFailsClosed(_Probe):
    """Owner ruling 2026-11-29 §3 (L975/L976 adversarial reproductions, executed). The parent decides from the
    await's own snapshot: once an authenticated RESULT is in that snapshot, a LATER protocol-read failure (the file
    unlinked — B1 protects line authenticity, not file existence; `ci._protocol` fails open to {} on OSError) must
    not un-decide it. The surviving mutants L975/L976 ('RESULT' emptied) force extra reads the original never
    performs on this path and flip OBSERVED -> HARNESS_FAILED: observably not equivalent, killed here. And when the
    RESULT was never read before the file vanished, the original fails CLOSED (HARNESS_FAILED), never a false PASS."""

    S1 = spec([NEW, CALL], {"returns": 1}, window=1)

    def _unlink_after(self, n):
        """Delegate to the real ci._protocol; after the n-th read, unlink the marker file (the real OSError path)."""
        real, calls = ci._protocol, []

        def failing(path, nonce, key):
            seen = real(path, nonce, key)
            calls.append(path)
            if len(calls) == n:
                pathlib.Path(path).unlink(missing_ok=True)
            return seen

        return mock.patch.object(ci, "_protocol", failing)

    def test_a_decided_RESULT_is_immune_to_a_later_protocol_read_failure(self):
        # reads: #1 DISPATCHED await, #2 RESULT await (decides) — the file vanishes after #2; the original makes
        # no further protocol read before deciding, so the observation stands (kills L975/L976, which must read again)
        with ranged("READY", "DISPATCHED 0.0", "COMPLETED 0.1", DONE), self._unlink_after(2):
            o = self.see(self.S1)
        self.assertEqual((o.kind, o.verdict), (K.OBSERVED, S), o.detail)
        self.assertEqual(facts_of(o)["last_returned"], 1)

    def test_a_RESULT_never_read_fails_closed_when_the_file_vanishes(self):
        # the file vanishes after read #1 (before any RESULT was seen): evidence loss is HARNESS_FAILED, never a PASS
        with ranged("READY", "DISPATCHED 0.0", "COMPLETED 0.1", DONE), self._unlink_after(1):
            o = self.see(self.S1)
        self.assertIs(o.kind, K.HARNESS_FAILED)
        self.assertIn("without a result", o.detail)


if __name__ == "__main__":
    unittest.main()
