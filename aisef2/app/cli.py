"""`aisef run`: the V2 product command.

    aisef run --project BUNDLE --trusted-approver T --settings SETTINGS --repo REPO --out DIR [--anchor-out FILE]
              [--parent RUN]                                              run the project's plan on REPO (a new DIR)
    aisef run --check --project BUNDLE --trusted-approver T --settings SETTINGS --repo REPO
                                                                          everything before the provider: no request
                                                                          (review.finder "ocr": its binary asked too)
    aisef run --verify --project BUNDLE --trusted-approver T --out DIR [--expect-anchor A]
                                                                          re-derive a finished run from its journal
                                                                          and evidence (A: the anchor the run printed)

T (`human:NAME=PUBLIC_KEY`, repeatable) is the trust anchor: the approvers whose signature of the bundle's scope the
operator accepts, given as values kept where the developer cannot write. A bundle of aisef-v2-project/1 (2.0-2.2)
carries no signed scope: it is `--verify`ed for identity only, and without T. On a host the developer shares, the
authentication of a run or `--check` is advisory; the authoritative one is the Owner's `--verify` with T and the anchor,
from outside that boundary (aisef2/app/scope_signature.py). What any of them authenticates is the bundle, its
product_roots included — not the delivery: a run does not hold the change it delivers to product_roots, and `--verify`
does not check it (ROOTS_NOT_CHECKED, a note of every authenticated `--verify`).

Exit status: 0 the delivery verdict is PASS (check: ready; verify: VERIFIED); 1 FAIL or NOT_REACHED (verify: REFUTED);
2 refused before the run began (an input that does not hold, an identity stop, the review's OCR binary that is not
the pinned one) — no session was started."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import tempfile

from aisef2.app import bundle, bundle_cli, confine, lineage, preflight, scope_signature, settings
from aisef2.app import grade as G
from aisef2.app import run as R
from aisef2.app.client import SessionRefused
from aisef2.app.verify import verify

#: said by every `--verify` whose bundle's scope signature was authenticated: what the signature does not reach
ROOTS_NOT_CHECKED = ("the scope signature authenticates the bundle given here, its product_roots included, not the "
                     "delivery: `aisef run` does not hold the change it delivers to product_roots, and this verification "
                     "does not check it (`aisef grade` refuses a change outside them)")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aisef run", description="Run a project's admitted plan under the AISEF V2 kernel.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check the inputs and the plan's admission; no provider request")
    mode.add_argument("--verify", action="store_true", help="verify a finished run directory against its journal")
    p.add_argument("--project", required=True, type=pathlib.Path, help="the signed project bundle (aisef-v2-project/2)")
    p.add_argument("--trusted-approver", action="append", metavar="human:NAME=PUBLIC_KEY",
                   help="an approver whose scope signature you accept (repeatable): a value kept where the developer "
                        "cannot write, never a path")
    p.add_argument("--settings", type=pathlib.Path, help="the run settings (aisef-v2-run/1)")
    p.add_argument("--repo", type=pathlib.Path, help="the project's git repository (cloned; never written)")
    p.add_argument("--out", type=pathlib.Path, help="the run directory (a new one to run; an existing one to verify)")
    p.add_argument("--expect-anchor", metavar="SHA256",
                   help="verify only: the evidence anchor the run printed, kept outside the run directory")
    p.add_argument("--parent", type=pathlib.Path,
                   help="run only: the run this one continues (`aisef bundle continue`), recorded with its anchor")
    p.add_argument("--anchor-out", type=pathlib.Path,
                   help="run only: a new file (never overwritten) the evidence anchor is written to — keep it where the "
                        "developer cannot write (docs/v2.1/ANCHOR-THREAT-MODEL.md)")
    p.add_argument("--accept-unaccounted", action="store_true",
                   help="run --parent only: start although the lineage has spend no evidence accounts for (recorded); "
                        "never for evidence that cannot be read: make it readable again")
    p.add_argument("--supersede-claim", metavar="SHA256",
                   help="run --parent only: supersede the predecessor's claim with this sha256 whose child never began "
                        "and whose claimant cannot be shown gone, or whose child's evidence cannot be read (the "
                        "operator's assertion, recorded; what that child spent stays unknown until its evidence reads)")
    return p


def _print(doc: dict) -> None:
    print(json.dumps(doc, indent=1, sort_keys=True, default=str))


def _holds_grade_record(out: pathlib.Path) -> bool:
    """`out` holds a grade record (B5 slice), known by its format, not by its file name: a run directory that also holds
    some other file named GRADE.json verifies as it always did."""
    try:
        return json.loads((out / G.RECORD).read_text(encoding="utf-8")).get("format") == G.FORMAT
    except (OSError, ValueError, AttributeError):
        return False


def run(argv: list[str]) -> int:
    p = _parser()
    a = p.parse_args(argv)
    need = ["out"] if a.verify else ["settings", "repo"] + ([] if a.check else ["out"])
    missing = [f"--{k}" for k in need if getattr(a, k) is None]
    if missing:
        p.error(f"this mode needs {' '.join(missing)}")
    if a.expect_anchor is not None and not a.verify:
        p.error("--expect-anchor is given to --verify")
    if a.anchor_out is not None and (a.verify or a.check or os.path.lexists(a.anchor_out)):
        p.error("--anchor-out names a new file (not a link, not an existing path), for a run")
    if (a.accept_unaccounted or a.supersede_claim) and a.parent is None:
        p.error("--accept-unaccounted and --supersede-claim are given with --parent")
    if a.expect_anchor is not None and not re.fullmatch(r"[0-9a-f]{64}", a.expect_anchor):
        p.error("--expect-anchor is the 64-hex evidence anchor the run printed")
    try:
        release = None
        try:
            project = scope_signature.read(a.project, a.trusted_approver)
        except bundle.BundleError as refused:
            # CR-8 (docs/v2.3/COMPATIBILITY-MATRIX.md), `--verify` of a bundle of aisef-v2-project/1 (2.0-2.2) only: it
            # carries no scope approval, and an earlier release ran it under spec ids of that release's probe
            # identities, which this release's probes no longer compile once a capability moved. It is compiled for
            # IDENTITY under the newest release of bundle_cli.RELEASES that compiles it: its digest is its own bytes,
            # nothing is re-bound, nothing runs. No known release compiles it: refused. A bundle of this release's
            # format never takes this path: without its signature authenticated it is never VERIFIED.
            if not a.verify:
                raise
            try:
                data = bundle.parse(a.project.read_text(encoding="utf-8"))
            except bundle.BundleError as e:     # a key written twice: refused, whatever the format
                raise bundle.BundleError(f"{a.project}: {e}") from None
            except (OSError, ValueError):
                raise refused from None
            if not isinstance(data, dict) or data.get("format") != bundle.FORMAT_1:
                raise refused from None
            if a.trusted_approver:
                raise bundle.BundleError(f"a bundle of {bundle.FORMAT_1} carries no signed scope: --verify it without "
                                         "--trusted-approver, for historical identity") from None
            for release in reversed(bundle_cli.RELEASES):
                try:
                    project = bundle_cli.load_for_release(data, release)
                    break
                except bundle.BundleError as e:
                    refused = e
            else:
                raise refused from None
        if a.verify:
            if _holds_grade_record(a.out):   # B5 slice (docs/v2.3/drafts/B5-GRADE-CONTRACT.md §8): fail closed
                raise R.RunRefused(f"{a.out} holds a grade record (GRADE.json, written by `aisef grade`), not a run: "
                                   "`aisef run --verify` does not support grade output in this release; nothing was "
                                   "verified")
            v = verify(project, a.out, **({"expect_anchor": a.expect_anchor} if a.expect_anchor is not None else {}))
            if release is not None:
                v.setdefault("notes", []).append(f"the bundle is compiled for identity under release {release}'s probe "
                                                 "identities (CR-8): nothing re-bound or executed; this release does not "
                                                 "admit it to run")
            if project.scope_approval is None:
                v.setdefault("notes", []).append(f"the bundle is {bundle.FORMAT_1}, which carries no human approval of its "
                                                 "product scope: the verdict is about the run's consistency with its "
                                                 "journal and this bundle, never that a human approved its product_roots, "
                                                 "tests or plan")
            v["scope"] = {"authenticated": project.scope_trusted_by is not None, **R.scope_record(project)}
            if project.scope_trusted_by is not None:
                v.setdefault("notes", []).append(ROOTS_NOT_CHECKED)
            _print(v)
            return 0 if v["verdict"] == "VERIFIED" else 1
        s = settings.read(a.settings)
        if a.check:
            R.check_git()
            R.check_repository(project, a.repo)
            adm = R.admit(project, R.calibrations())
            conf, spec = None, getattr(s, "confinement", None)    # a settings stand-in may not carry it (S2 kill test)
            if spec is not None:   # V2.1 (F): measured here too — the sessions' client, in a directory of its own
                with tempfile.TemporaryDirectory(prefix="aisef-confine-") as tmp:
                    conf = confine.measure(spec, pathlib.Path(tmp) / "confinement", R.client_on_path(s))
            ocr = R.ocr_identity(s)     # V2.1: the review's binary, asked here too — before any run, no request
            ready = adm["admitted"] and not (conf and conf["problems"]) and not (ocr and ocr["status"] != "PASSED")
            _print({"project": project.name, "plan_hash": project.plan.plan_hash, "route": s.route, "admission": adm,
                    "scope": R.scope_record(project),
                    **({"confinement": conf} if conf is not None else {}),
                    **({"ocr_identity": ocr} if ocr is not None else {}), "ready": ready})
            return 0 if ready else 2
        rec = R.execute(project, s, a.repo, a.out, **({"predecessor": a.parent, "accept_unaccounted": a.accept_unaccounted,
                                                         "supersede_claim": a.supersede_claim} if a.parent is not None else {}))
    except (bundle.BundleError, settings.SettingsError, R.RunRefused, preflight.IdentityStop, SessionRefused) as e:
        print(f"aisef run: refused: {e}", file=sys.stderr)
        return 2
    anchor = R.anchor_in(a.out)     # V2.1: keep it outside the run directory; `--verify --expect-anchor` checks it
    wrote = None
    if anchor and a.anchor_out is not None:
        try:
            lineage.write_anchor(a.anchor_out, anchor)
            wrote = str(a.anchor_out)
        except (OSError, ValueError) as e:      # the run is done and its evidence intact: only the copy failed
            print(f"aisef run: the anchor was NOT written to {a.anchor_out} ({type(e).__name__}: {e}); keep the printed "
                  "one", file=sys.stderr)
    _print({k: rec.get(k) for k in ("project", "delivery_verdict", "delivery_blocked_by", "story_outcomes", "final_main",
                                     "journal", "plan_quality_verdict")}
           | {"scope": R.scope_record(project), "record": str(a.out / "RUN.json")}
           | ({"evidence_anchor": anchor} if anchor else {}) | ({"anchor_written_to": wrote} if wrote else {}))
    if a.anchor_out is not None and wrote is None:
        return 2
    return 0 if rec["delivery_verdict"] == "PASS" else 1


def main() -> None:
    sys.exit(run(sys.argv[1:]))


if __name__ == "__main__":
    # UTF-8 whatever the console's code page says, as the shipped entry does (aisef/cli/parser.py _speak_utf8; V2
    # never imports V1): the help (--anchor-out) holds U+2014, which an ascii, cp437 or cp932 stdout cannot encode
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass        # not a real stream
    main()
