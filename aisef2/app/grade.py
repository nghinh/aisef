"""`aisef grade`: grade a candidate that already exists against an approved bundle (B5, first executable slice).

    aisef grade --project BUNDLE --trusted-approver human:NAME=PUBLIC_KEY --repo REPO --head REF --out DIR

The contract is docs/v2.3/drafts/B5-GRADE-CONTRACT.md. The candidate is the diff `bundle baseline .. REF` of REPO. It
goes through the kernel's one story path (`story_runner.run_story`) with `StoryInputs.candidate` given: admission at
the baseline, the two-party proof at the candidate, engineering quality, the scanner, the merge into this directory's
own clone and the post-merge proof. No developer and no reviewer exist here: no provider request is made, no client is
started, and the journal holds no `provider/request`. REPO is cloned and never written (an --out inside it is refused).

    <out>/repo          the clone: main at the baseline, then the merge of a candidate that passed
    <out>/run           the kernel's RunScope: journals/aisef-grade.jsonl (format 3), lease, sentinel
    <out>/work          the kernel's worktrees (each released by the story that owns it)
    <out>/test-python   the interpreter the candidate's tests run with (a venv of its own; the probes never use it)
    <out>/probe-observations   what a probe saw of a proof that was not SATISFIED (app/diagnostics; for the operator)
    <out>/GRADE.json    the record — written in a `finally`, atomically; a directory without it is not a result

There is no RUN.json, RUN.started.json or EVIDENCE.json: a grade directory is not a run directory, and what reads one
(`aisef run --verify`, `--parent`, `aisef bundle continue`) finds no run record in it.

What the record states, because it is true of this slice: `review.ran` false; `authenticity` — consistent with the
journal, not authenticated (this record and the journal are not signed, there is no anchor); `confinement` — none: the
candidate's tests and the code the probes exercise ran under the privileges of whoever ran the command, and a process
they detach can outlive the grade (on macOS undetected) and rewrite this directory: the exit status is the verdict,
GRADE.json is not evidence against the candidate it graded; `scope` — the product roots and tests enforced, and the
human's signed scope approval that binds the bundle (bundle_hash, who, which key, when) and the trust anchor it verified
under (`--trusted-approver`, required): an edit of the bundle after it was signed is refused at load, a signature the
anchor does not accept at authentication, both before anything is written. That authentication is the invoker's: on a
host the developer shares it is advisory (aisef2/app/scope_signature.py; `trusted_by` names the key that was accepted),
and a grade directory has no `aisef run --verify`, so a grade is the Owner's check only when the Owner runs `aisef
grade` itself, with its own --trusted-approver value, from outside the developer's reach.

Exit status: 0 the verdict is PASS; 1 FAIL (the failing obligation under `failing`); 2 refused, or any error — an
unexpected exception is never a verdict, and the record it leaves is never PASS."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import re
import shutil
import sys
import time

from aisef2.app import adapters as ad
from aisef2.app import bundle, diagnostics, scope_signature, tripwire
from aisef2.app import run as R
from aisef2.app.bundle import Project
from aisef2.arch.enums import Enforcement, Owner
from aisef2.invariants import registry as invariants
from aisef2.orchestrate import story_runner as sr
from aisef2.orchestrate.quality import TestsPolicy
from aisef2.orchestrate.workspace import GitMerger, GitWorkspace, git
from aisef2.probe import catalog
from aisef2.probe.calibration import executing
from aisef2.probe.protocol import FULL_SHA, ExecutionEnv
from aisef2.product.contract import plain
from aisef2.quality import test_execution as te
from aisef2.runtime.capability import opaque, verified
from aisef2.runtime.run_scope import RunScope
from aisef2.runtime.runspec import resolve

FORMAT = "aisef-v2-grade-record/1"
RECORD = "GRADE.json"
RUN_ID = "aisef-grade"
#: fixed in this slice: a grade has no settings document (the probes' and the tools' deadlines, in seconds)
TIMEOUTS_S = {"probe": 60.0, "tool": 120.0}
REVIEW = {"ran": False, "statement": "no review ran: grade mode has no reviewer and sends no provider request"}
AUTHENTICITY = ("consistent, not authenticated: the verdict is re-derived from this directory's journal; this record and "
                "the journal are not signed (only the bundle's scope approval is) and there is no evidence anchor — "
                "whoever can write this directory can rewrite both")
CONFINEMENT = ("none: the candidate's tests and the code the probes exercise ran unconfined, under the privileges of "
               "the user who ran `aisef grade`; a process they detach (setsid) is not stopped and, on macOS, not "
               "detected: it can outlive the grade and rewrite this directory, this record included — the exit status "
               "of `aisef grade` is the verdict, this file is not evidence against the candidate it graded")
VERIFY = "not supported: `aisef run --verify` refuses a grade directory in this release"
SCOPE_BOUND = ("a human's signed scope approval binds it (bundle_hash: every key of the bundle but the approval — "
               "contract approvals included — and product_roots explicitly), verified at grade time against the "
               "operator's --trusted-approver: an edit after the signature is refused at load. That check is the "
               "invoker's, under the anchor the invoker gave (trusted_by): it is the Owner's only when the Owner runs "
               "`aisef grade` with its own --trusted-approver value, from outside the developer's reach — a grade "
               "directory has no `aisef run --verify`")
#: what the probe observations are to a grade: the first clause of diagnostics.AUTHORITY holds; its --verify clause does not
DIAGNOSTICS_AUTHORITY = (diagnostics.AUTHORITY.split(";", 1)[0] + "; nothing checks them against the journal: "
                         "`aisef run --verify` refuses a grade directory")


def _candidate(repo: pathlib.Path, head: str) -> str:
    """The full SHA `head` names in the clone: a branch of the source (origin/<head>), a tag, or a commit SHA — a name,
    never a revision expression (`~`, `^`, `@{`, `:`, `..` fail git's ref-name rules; HEAD is no branch)."""
    if head == "HEAD" or git(repo, "check-ref-format", f"refs/heads/{head}").returncode != 0:
        raise R.RunRefused(f"--head {head!r} is not the name of a branch, a tag or a commit: no revision expression "
                           "(HEAD, ~n, ^, @{...}, :path, a..b) is accepted")
    names = [f"refs/remotes/origin/{head}", f"refs/tags/{head}"] + ([head] if re.fullmatch(r"[0-9a-f]{7,40}", head) else [])
    for name in names:
        p = git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        if p.returncode == 0 and FULL_SHA.fullmatch(p.stdout.strip()):
            return p.stdout.strip()
    raise R.RunRefused(f"--head {head!r} names no branch, tag or commit of the repository (resolved in the grade's own "
                       "clone: a branch, a tag, or 7 to 40 hex digits of a commit)")


def _diff_paths(project: Project, repo: pathlib.Path, candidate: str) -> list[str]:
    """The paths the candidate's own change touches — refused unless it is a change (not empty), it is the baseline's
    descendant, and every path lies under the bundle's product roots (contract §3, rules 10–12)."""
    base = project.plan.baseline
    if git(repo, "merge-base", "--is-ancestor", base, candidate).returncode != 0:
        raise R.RunRefused(f"the plan's baseline {base[:12]} is not an ancestor of the candidate {candidate[:12]}: the "
                           "diff would not be the candidate's own change")
    p = git(repo, "diff", "--name-only", "--no-renames", "-z", base, candidate)
    if p.returncode != 0:
        raise R.RunRefused(f"the candidate's diff could not be read (git diff exited {p.returncode})")
    paths = sorted(x for x in p.stdout.split("\0") if x)
    if not paths:
        raise R.RunRefused(f"the candidate {candidate[:12]} does not differ from the baseline {base[:12]}: there is no "
                           "diff to grade")
    outside = [x for x in paths if x.split("/")[0] not in project.product_roots]
    if outside:
        raise R.RunRefused(f"the candidate changes {len(outside)} path(s) outside the bundle's product roots "
                           f"{sorted(project.product_roots)}: {outside[:10]}")
    return paths


def _runspec(project: Project, candidate: str, python: str, scanner):
    """The grade's RunSpec: `run.runspec_of` without a model — no developer, no reviewer capability — and with the
    candidate and the mode among the settings its hash binds; the revision is the baseline."""
    scan = (verified("scanner", pathlib.Path(scanner.exe), Enforcement.PARTIAL, tool="ruff") if scanner.name == "ruff"
            else opaque("scanner", Enforcement.PARTIAL, tool="none"))
    caps = [verified("kernel", R.kernel_digest().encode(), Enforcement.FULL),
            verified("python", pathlib.Path(sys.executable), Enforcement.PARTIAL, version=platform.python_version()),
            verified("test-python", pathlib.Path(python), Enforcement.PARTIAL),
            verified("git", pathlib.Path(shutil.which("git")), Enforcement.PARTIAL),
            *[verified(e.probe_id, executing(e.factory).encode(), Enforcement.PARTIAL) for e in catalog.CATALOG if e.active],
            scan]
    layers = {"mode": {"value": "grade", "layer": "grade"}, "candidate": {"value": candidate, "layer": "grade"},
              "timeouts_s": {"value": TIMEOUTS_S, "layer": "grade"},
              "workload": {"value": project.name, "layer": "bundle"},
              "bundle_digest": {"value": project.digest, "layer": "bundle"},
              "plan_hash": {"value": project.plan.plan_hash, "layer": "plan"},
              "requirements_sha256": {"value": project.requirements_sha256, "layer": "bundle"}}
    return resolve(caps, layers, project.plan.baseline)


def _write_record(out: pathlib.Path, rec: dict) -> None:
    """The record, whole or not at all: written beside its name, then renamed onto it."""
    partial = out / (RECORD + ".partial")
    partial.write_text(json.dumps(rec, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(partial, out / RECORD)


def grade(project: Project, source: pathlib.Path, head: str, out: pathlib.Path, *, clock=time.time) -> dict:
    """Grade `head` of the repository `source` against `project`; the record (also <out>/GRADE.json, whatever happens
    once <out> exists). Raises `run.RunRefused` for an input that does not hold."""
    if project.scope_trusted_by is None:    # no signed scope approval authenticated (scope_signature): a bundle of
        # aisef-v2-project/1 read for identity, one loaded without a trust anchor, or a Project no load made
        raise R.RunRefused("the project's scope approval is not authenticated (`--trusted-approver`): nothing is graded")
    out, source = pathlib.Path(out).absolute(), pathlib.Path(source).absolute()
    stories = project.order()
    if len(stories) != 1:
        raise R.RunRefused(f"the plan holds {len(stories)} stories: this release grades a bundle of exactly one story")
    if not project.stories[stories[0]]["tests"]:
        raise R.RunRefused(f"story {stories[0]} names no tests: the kernel judges a candidate's tests (RFC §15), and "
                           "there are none to judge")
    src = source.resolve()
    if out.resolve().is_relative_to(src.parent if src.name == ".git" else src):     # REPO/.git: its work tree too
        raise R.RunRefused(f"{out} lies inside the repository {source}: a grade never writes there")
    if out.exists():
        raise R.RunRefused(f"{out} exists: a grade directory is never reused or overwritten")
    R.check_git()
    out.mkdir(parents=True)
    rec: dict = {"format": FORMAT, "mode": "grade", "project": project.name, "bundle_digest": project.digest,
                 "plan_hash": project.plan.plan_hash, "baseline": project.plan.baseline, "head": head, "candidate": None,
                 "scope": {"product_roots": sorted(project.product_roots), "tests": list(project.stories[stories[0]]["tests"]),
                           "bound": SCOPE_BOUND, "bundle_hash": project.scope_approval.bundle_hash,
                           "approved_by": project.scope_approval.approver,
                           "key_fingerprint": project.scope_approval.key_fingerprint,
                           "approved_at": project.scope_approval.approved_at, "trusted_by": project.scope_trusted_by},
                 "started": clock(), "stage": "invariants", "kernel_digest": R.kernel_digest(),
                 "platform": {"system": platform.system().lower(), "python": platform.python_version()},
                 "review": REVIEW, "authenticity": AUTHENTICITY, "confinement": CONFINEMENT, "verify": VERIFY}
    run = sink = None
    results: dict = {}
    failure: BaseException | None = None
    try:
        armed = invariants.arm_runtime()    # as a run: the kernel's invariants, armed in this process, or nothing begins
        rec["invariants"] = {"armed": sorted(i.value for i in armed.invariants), "registry_digest": armed.registry_digest,
                             "code_mechanism_digest": armed.code_mechanism_digest,
                             "statement": invariants.RUNTIME_STATEMENT}
        rec["stage"] = "repository"
        repo = out / "repo"
        cloned = git(out, "clone", "--quiet", "--no-hardlinks", str(source.resolve()), str(repo))
        if cloned.returncode != 0:
            raise R.RunRefused(f"the project repository could not be cloned: {cloned.stderr.strip()[:200]}")
        R.check_repository(project, repo, clone=False)
        if git(repo, "checkout", "-q", "-B", "main", project.plan.baseline).returncode != 0:
            raise R.RunRefused("the baseline could not be checked out as main")
        rec["stage"] = "stimulus tripwire"
        rec["stimulus_tripwire"] = tripwire.scan_repo(repo, project, tripwire.needles_of(project))
        if rec["stimulus_tripwire"]["hits"]:
            raise R.RunRefused(tripwire.refusal(rec["stimulus_tripwire"]["hits"], "the repository tree at the baseline"))
        rec["stage"] = "admission"
        rec["admission"] = R.admit(project, R.calibrations())
        if not rec["admission"]["admitted"]:
            raise R.RunRefused(f"the plan is not admitted (RFC §12): {rec['admission']['failed']}")
        rec["stage"] = "candidate"
        candidate = rec["candidate"] = _candidate(repo, head)
        rec["diff"] = {"files": _diff_paths(project, repo, candidate)}
        rec["stage"] = "test interpreter"
        python = R.probe_interpreter(out / "test-python")
        scanner = ad.scanner()
        spec = _runspec(project, candidate, python, scanner)
        rec.update(runspec_hash=spec.runspec_hash, aggregate_min_grade=spec.aggregate_min_grade.value, scanner=scanner.name)
        rec["stage"] = "run"
        run = RunScope(out / "run", RUN_ID, spec=lambda: spec, clock=clock)
        run.begin()
        work = out / "work"
        (work / "ws").mkdir(parents=True)
        (work / "merge").mkdir()
        sink = diagnostics.Sink(out)
        story = stories[0]
        tests = te.DeveloperTests(story, tuple(project.stories[story]["tests"]))
        inputs = sr.StoryInputs(project.specs, R.probe_factories(sink, R.story_where(run, project, story)),
                                ExecutionEnv(sys.executable, TIMEOUTS_S["probe"], Enforcement.PARTIAL), tests, tests,
                                te.Dependencies(frozenset(), frozenset(project.product_roots)), te.UNITTEST,
                                test_interpreter=python, candidate=candidate)
        # no developer, no reviewer (the given candidate reaches neither); no retry count for any owner: the candidate
        # is fixed, so a failure is the story's rollback
        adapters = sr.Adapters(None, None, scanner, GitMerger(repo, "main", work / "merge"), GitWorkspace(repo, work / "ws"))
        policy = sr.Policy({o: None for o in Owner}, TestsPolicy(True), tool_timeout_s=TIMEOUTS_S["tool"])
        results[story] = [a.outcome for a in sr.run_story(run, project.plan, story, inputs, adapters, policy).attempts]
        rec["stage"] = "finished"
    except BaseException as e:      # recorded by the `finally` below as it propagates
        failure = e
        raise
    finally:
        closed = None
        try:
            closed = R._close_run(run)
        finally:    # the record is written even when closing the run raises; that exception then propagates
            rec["journal"] = R._journal_info(run, closed if closed is not None or run is None
                                             else f"closing failed in state {run._state}")
            events = [{"seq": e.seq, "type": e.type, "data": plain(e.data)} for e in run.events] if run is not None else []
            requests = sum(1 for e in events if e["type"] == "provider/request")
            if failure is not None:     # what the journal decided before the raise, in its words (as run.execute's E5)
                results = results or R.outcomes_from(events)
            verdict, blocked, committed = R.delivery(project, events, results, None, [])
            if failure is not None:
                blocked.append(f"the grade did not finish: {type(failure).__name__} at stage {rec.get('stage')!r}")
            if requests:    # cannot happen on this path; if it ever does, it is not a grade and never a PASS
                blocked.append(f"the journal holds {requests} provider request(s): not a grade")
            if run is not None and closed != "SHUTDOWN":
                blocked.append(f"the run did not end in a normal shutdown: {rec['journal']['closed']}")
            # never PASS when the run raised, when it did not end in a normal shutdown (closing raised: `closed` is still
            # None; or the shutdown was refused and the run interrupted), or on a provider request
            if verdict == "PASS" and (failure is not None or closed != "SHUTDOWN" or requests):
                verdict = "FAIL"
            final = git(out / "repo", "rev-parse", "main").stdout.strip() if (out / "repo").exists() else None
            rec.update(finished=clock(), story_outcomes=results, final_main=final or None, delivery_verdict=verdict,
                       delivery_blocked_by=blocked, provider_requests=requests,
                       failing=[{"check": e["data"]["check"], "detail": e["data"]["detail"]} for e in events
                                if e["type"] == "gate/check" and not e["data"]["passed"]],
                       plan_quality_verdict="NOT_CLAIMED", generalization_claim="NONE",
                       productproof=R.productproof(project, events, committed) if events else None,
                       failure=None if failure is None else {"type": type(failure).__name__, "detail": str(failure)[:2000],
                                                             "stage": rec.get("stage")})
            if sink is not None:    # the operator's probe observations; its `authority` text speaks of a run's --verify
                rec["diagnostics"] = {**sink.report(), "authority": DIAGNOSTICS_AUTHORITY}
            _write_record(out, rec)
    return rec


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aisef grade", description="Grade a candidate that already exists (the diff bundle "
                                "baseline .. REF) against an approved bundle: no developer, no reviewer, no provider.")
    p.add_argument("--project", required=True, type=pathlib.Path, help="the signed project bundle (aisef-v2-project/2)")
    p.add_argument("--trusted-approver", action="append", metavar="human:NAME=PUBLIC_KEY",
                   help="an approver whose scope signature you accept (repeatable): a value kept where the developer "
                        "cannot write, never a path")
    p.add_argument("--repo", required=True, type=pathlib.Path, help="the project's git repository (cloned; never written)")
    p.add_argument("--head", required=True, metavar="REF", help="the candidate: a branch, a tag or a commit SHA of REPO")
    p.add_argument("--out", required=True, type=pathlib.Path, help="the grade directory (a new one; it stays as the record)")
    a = p.parse_args(argv)
    try:
        rec = grade(scope_signature.read(a.project, a.trusted_approver), a.repo, a.head, a.out)
    except (bundle.BundleError, R.RunRefused) as e:
        print(f"aisef grade: refused: {e}", file=sys.stderr)
        return 2
    except SystemExit as e:     # raised inside the grade (argparse's own exit is above): never a verdict's exit status
        print(f"aisef grade: error: SystemExit({e.code!r}) raised inside the grade", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 — fail closed: an error is exit 2, never a verdict
        print(f"aisef grade: error: {type(e).__name__}: {e}"[:2000], file=sys.stderr)
        return 2
    print(json.dumps({k: rec.get(k) for k in ("project", "mode", "baseline", "candidate", "delivery_verdict",
                                              "delivery_blocked_by", "failing", "story_outcomes", "provider_requests",
                                              "review", "authenticity", "confinement", "scope")}
                     | {"record": str(a.out / RECORD)}, indent=1, sort_keys=True, default=str))
    return 0 if rec["delivery_verdict"] == "PASS" else 1
