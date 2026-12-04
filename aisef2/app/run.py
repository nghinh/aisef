"""The run driver: one project bundle, one settings document, one run directory that nothing removes.

    <out>/repo         the project cloned at the plan's baseline: main, every candidate and every merge
    <out>/run          the kernel's RunScope: the raw hash-chained journal (journals/<run_id>.jsonl), lease, sentinel
    <out>/work         the kernel's worktrees (each released by the story that owns it)
    <out>/test-python  the interpreter the developer's tests run with: a venv of its own, no site packages (B6). The
                       probes never run on it (V2.1): they run on the interpreter this kernel runs on, -I -S, so what
                       test code writes into its own interpreter's tree (a `.pth`, the interpreter) reaches no proof
    <out>/preflight    the provider preflight's ledger and observation
    <out>/sessions     one event stream per model session
    <out>/confinement  V2.1 (F), when the settings ask for it: the measurement's canary (its report is RUN.json's
                       `confinement`; its workspace, a worktree of <out>/repo, is removed after it)
    <out>/RUN.started.json  V2.1: the run's identities written once before anything runs (format, bundle and kernel
                       digests, plan hash, the settings' digest, the lineage) — so a run the operating system killed (no
                       `finally` runs on SIGKILL) still says what it was; never rewritten
    <out>/RUN.json     the record — written in a `finally`, so a run that breaks (an exception, an invariant failure,
                       a refused shutdown, an interruption) still leaves it beside its journal (B3)
    <out>/CONTINUED-BY.json  V2.1: created (exclusively) in a run directory when another run continues it: one
                       continuation per run, the claimant named; a later generation (CONTINUED-BY.<n>.json) only
                       supersedes a claim whose child never began (with evidence) or whose child's evidence cannot be
                       read (UNREAD: only on the operator's assertion) (app/lineage); nothing is deleted
    <out>/review-findings  V2.1: one file per review finding, whole and secret-redacted (app/review_verify.preserve);
                       the journal row of the finding names it by sha256, so what a verifier needs to reproduce a
                       finding is never only in the row's bounded statement
    <out>/probe-observations  PM-8: what a probe saw of each proof that was not SATISFIED — the step, the file and line,
                       the exception — one file each, secret-redacted, bound to the sealed record the journal holds
                       (app/diagnostics). For the operator, never read by a verdict, a retry, a budget or a prompt;
                       readable by any process of the operator's user (RUN.json `diagnostics.access` says what is and is
                       not enforced)
    <out>/EVIDENCE.json the evidence manifest (V2.1): the sha256 of the record, the journal, every session stream, the
                       preflight's files, the review findings' files and the probe observations', written after the
                       record; its own digest is
                       the run's evidence anchor, printed for the operator to keep outside the run directory
                       (`aisef run --verify --expect-anchor`)

Order: the bundle and the settings load (every seal re-checked); when the review is Open Code Review (settings
review.finder "ocr", whatever review.policy: a binary that fails at use ends every story under either), its binary is
checked — the pin, then what it says it is — before anything else is started or sent (`ocr_identity`; RUN.json
`ocr_identity` says which level was established; refused otherwise, with no claim on a predecessor, no session and no
provider request; the review checks both again at the moment of use); a predecessor is claimed (`--parent`); the
repository is cloned and its requirements document checked against the bundle; the plan is admitted (RFC §12); the test
interpreter is made; the route is attested by the preflight (an identity stop otherwise); the RunSpec is resolved and the run
begins; the stories run in dependency order through the kernel's story runner while the budget holds. The delivery
verdict comes from the journal only; plan quality is NOT_CLAIMED (no PlanQualityPolicy is preregistered by a run)."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

from aisef2.app import adapters as ad
from aisef2.app import client, confine, diagnostics, lineage, preflight, review_ocr, review_verify, tripwire, usage
from aisef2.invariants import registry as invariants
from aisef2.app.bundle import Project
from aisef2.app.settings import Settings
from aisef2.arch.enums import Enforcement, ObligationRole
from aisef2.orchestrate import story_runner as sr
from aisef2.orchestrate.quality import TestsPolicy
from aisef2.orchestrate.workspace import REFUSED, GitMerger, GitWorkspace, git, tip
from aisef2.plan import static_admission as sa
from aisef2.probe import catalog
from aisef2.probe.calibration import ProbeCapabilityCalibration, executing
from aisef2.probe.protocol import FULL_SHA, ExecutionEnv
from aisef2.product.contract import plain
from aisef2.quality import test_execution as te
from aisef2.runtime.capability import attested, opaque, verified
from aisef2.runtime.run_scope import RunScope, ShutdownRefused
from aisef2.runtime.runspec import resolve

FORMAT = "aisef-v2-run-record/1"
STARTED, CLAIM = lineage.STARTED, lineage.CLAIM
MANIFEST = "EVIDENCE.json"
MANIFEST_FORMAT = "aisef-v2-evidence/1"


class RunRefused(Exception):
    """The run cannot start as given: nothing was sent to a provider."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def kernel_digest() -> str:
    """The digest of the kernel this process runs: every .py file of the installed `aisef2` package, LF-normalized,
    by relative path."""
    root = pathlib.Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.py")):
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def calibrations(rows=None) -> tuple:
    """The probe capability calibrations this release ships (aisef2/app/calibrations.py), or `rows` given."""
    if rows is None:
        try:
            from aisef2.app.calibrations import CALIBRATIONS as rows
        except ImportError:     # an install without them admits no plan: check 9 names every spec
            return ()
    return tuple(ProbeCapabilityCalibration(r["probe_id"], r["probe_digest"], r["observation_class"], r["positive_fixture"],
                                            r["negative_fixture"], float(r["demonstrated_at"])) for r in rows)


def admit(project: Project, cals: tuple) -> dict:
    """RFC §12: a plan runs only if the StaticPlanAdmissionEngine admits it; re-derived here, never taken on trust."""
    inputs = sa.AdmissionInputs(project.requirements, project.contracts, project.approvals, project.specs,
                                catalog.catalogue(), cals, catalog.registry())
    result = sa.StaticPlanAdmissionEngine().admit(project.plan, inputs)
    out = {"admitted": result.admitted, "engine_digest": result.engine_digest, "result_digest": result.result_digest,
           "failed": [{"check": f"{c.number}. {c.name}", "problems": list(c.problems[:5])} for c in result.checks if not c.passed]}
    return out


#: B4 holds only on a git that takes command-scope settings (GIT_CONFIG_COUNT, 2.31) and lists scopes (2.26): an older one
#: would run with the repository's own configuration in force
MIN_GIT = (2, 31)


def client_on_path(settings: Settings) -> str | None:
    """The client on exactly the PATH the run gives it: none given, nothing found (never the os.defpath fallback)."""
    return shutil.which("opencode", path=client.environment(settings.client_env, {}).get("PATH", ""))


def check_git() -> None:
    """The git on PATH is one B4 holds on; refused before the run's first git command otherwise."""
    try:
        v = subprocess.run(["git", "--version"], capture_output=True, encoding="utf-8", errors="replace", timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        v = f"unavailable: {type(e).__name__}"
    m = re.match(r"git version (\d+)\.(\d+)", v)
    if not m or (int(m[1]), int(m[2])) < MIN_GIT:
        raise RunRefused(f"git {MIN_GIT[0]}.{MIN_GIT[1]} or newer is required (B4): found {v or 'nothing'}")


#: how to compute a sha256 on any machine that has the operator's Python
SHA256_OF = ("`shasum -a 256 <exe>`, or with Python on any system: `python -c \"import hashlib,sys;"
             "print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())\" <exe>`")
#: the end of every operator text: the other reviewer, and what a second run needs
OCR_INSTEAD = ('Or have the model review instead of Open Code Review, a different reviewer (remove review.ocr and set '
               'review.finder to "model"). Then run again; give it a new --out: a refused run keeps its directory as its '
               'record, and a run directory is never reused.')
#: what each OCR identity check is, and what the operator does when it fails
OCR_CHECKS = {
    "pinned": ("pinned: review.ocr.exe is an absolute path, readable, and its sha256 is review.ocr.sha256",
               "Find out why before changing the pin: a wrong path, a file that cannot be read, a binary that was "
               "replaced or rebuilt. Re-pin only a file you have checked against validation/v21/ocr/BUILD-RECIPE.md "
               "(in the AISEF repository): set review.ocr.exe to its absolute path and review.ocr.sha256 to its sha256 "
               f"({SHA256_OF}). {OCR_INSTEAD}"),
    "declared": ("declared: `<exe> version`, run alone in a clean environment, prints the pinned release and commit",
                 "The file's bytes are the ones review.ocr.sha256 pins, but `<exe> version` did not print the version "
                 f"line of Open Code Review {review_ocr.OCR['version']} ({review_ocr.OCR['commit'][:7]}); what it did "
                 "instead is the observed value above (another release or commit, an error, no answer in time, no "
                 "version line, or it could not be started). Run `<exe> version` yourself. If it names another "
                 f"release, pin the sha256 of a build of Open Code Review {review_ocr.OCR['version']} "
                 f"({review_ocr.OCR['commit'][:7]}) in review.ocr.sha256 and point review.ocr.exe at it; if it cannot "
                 "be started, fails or hangs, that file does not run as the pinned release on this machine (is it "
                 f"executable, and built for this platform?). {OCR_INSTEAD}")}
OCR_STATEMENT = ("levels: sha256_matches_pin — the file's bytes are the operator's pin; declared_matches_release — the "
                 "binary's own `version` line names the pinned release and commit (a self-declaration: a binary prints "
                 "what it was built or edited to print); build_provenance — NOT_ESTABLISHED: never established by a run, "
                 "and not stated here. The two looks are separate observations of the path, not a proof that the "
                 "bytes hashed are the bytes later started. This is an earlier look, not the control: the review makes "
                 "both checks again at the moment of use")
#: true of `aisef run` and of `aisef run --check` alike (the run's own order is in the module docstring)
OCR_WHEN = "before any session is opened or any provider request is sent"


def ocr_identity(settings: Settings) -> dict | None:
    """V2.1 (owner 2026-10-15, item 5): what a run whose review is Open Code Review (settings review.finder "ocr")
    knows of the binary before it starts anything or sends anything; None for a run whose review is not (finder
    "model", or no `review`: nothing here concerns it).

    The two checks are the review stage's own, the same functions in the same order (`Reviewer._ocr`):
    `review_ocr.pinned` (absolute path, readable, sha256 = review.ocr.sha256), then `adapters._declared` (`<exe>
    version` in a clean environment, its first line the pinned release and commit). This is an earlier look and
    replaces nothing: the review makes both again at the moment of use, so a binary replaced since is refused there.

    The policy does not decide it: a binary that fails either check at the moment of use is CapabilityUnrunnable under
    `advisory` as under `fix-loop`, and that ends every story — so with finder "ocr" the run refuses at once, under
    either policy, instead of after the developer sessions. (What `advisory` does not stop is another case: an
    incomplete review is recorded, not blocking.)

    The record: `status`, `levels` (what was established; `build_provenance` never is), `expected`, `observed`
    (`asked`: whether `<exe> version` was run at all; `declared`: what it said, None when it said nothing), and when
    refused `check`, `reason` and `operator`."""
    review = getattr(settings, "review", None) or {}
    if review.get("finder") != "ocr":
        return None
    pin = review.get("ocr") or {}
    exe, want, release = pin.get("exe"), pin.get("sha256"), review_ocr.OCR
    levels = {"sha256_matches_pin": False, "declared_matches_release": False, "build_provenance": "NOT_ESTABLISHED"}
    seen, check, asked = None, "pinned", False
    if not (isinstance(exe, str) and exe and isinstance(want, str) and want):
        why = "review.ocr.exe and review.ocr.sha256 name no binary"
    else:
        why = review_ocr.pinned(exe, want)
        if why is None:
            levels["sha256_matches_pin"], check, asked = True, "declared", True
            seen, why = ad._declared(exe, review_ocr.VERSION_TIMEOUT_S)
            levels["declared_matches_release"] = why is None
    out = {"finder": "ocr", "exe": exe, "when": OCR_WHEN, "status": "PASSED" if why is None else "REFUSED",
           "levels": levels, "statement": OCR_STATEMENT,
           "expected": {"sha256": want, "version": release["version"], "commit": release["commit"]},
           "observed": {"asked": asked, "declared": seen}}
    if why is not None:
        out |= {"check": OCR_CHECKS[check][0], "reason": why, "operator": OCR_CHECKS[check][1]}
    return out


def ocr_refusal(ident: dict) -> str:
    """The refusal of a run whose OCR identity check failed: the check, what it expected, what it saw, what to do."""
    exp = ident["expected"]
    return (f"review.finder is ocr and its binary fails the identity check before the run — check {ident['check']}; "
            f"expected sha256 {exp['sha256'] or '(none given)'} and a `version` line naming {exp['version']} "
            f"({str(exp['commit'])[:7]}); observed {ident['reason']}. {ident['operator']} "
            "No session was started and no provider request was sent.")


def check_repository(project: Project, repo: pathlib.Path, *, clone: bool = True, shown: pathlib.Path | None = None) -> None:
    """The project's repository holds the plan's baseline, and its requirements document there is the bundle's.
    Checked as the run applies it — on a clone of `repo` (`clone`; the run passes its own clone with `clone=False`) —
    so a key of the source's own configuration that a clone does not carry neither refuses `--check` nor goes
    unnoticed. A repository git refuses (B4: its own configuration names a key that is not inert) says so — never
    that the baseline is missing."""
    if clone:
        if not pathlib.Path(repo).is_dir():
            raise RunRefused(f"{repo} is not a directory")
        with tempfile.TemporaryDirectory(prefix="aisef-check-") as tmp:
            cloned = git(tmp, "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(pathlib.Path(repo).resolve()), "repo")
            if cloned.returncode != 0:
                raise RunRefused(f"the project repository could not be cloned: {cloned.stderr.strip()[:200]}")
            return check_repository(project, pathlib.Path(tmp) / "repo", clone=False, shown=repo)
    held = git(repo, "cat-file", "-e", f"{project.plan.baseline}^{{commit}}")
    if held.returncode == REFUSED and held.stderr.startswith("refused:"):
        raise RunRefused(held.stderr)
    if held.returncode != 0:
        raise RunRefused(f"{shown or repo} does not hold the plan's baseline {project.plan.baseline}")
    blob = git(repo, "cat-file", "blob", f"{project.plan.baseline}:{project.requirements_path}")   # text: LF line endings
    if blob.returncode != 0 or _sha(blob.stdout.encode("utf-8")) != project.requirements_sha256:
        raise RunRefused(f"the requirements document {project.requirements_path} at the baseline is not the bundle's")


def probe_interpreter(where: pathlib.Path, python: str = sys.executable) -> str:
    """B6: the interpreter the developer's tests run with — a fresh venv of this run's own, without pip and without the
    host's site packages. V2.1: the probes do not run on it (360° security W1: test code wrote a `.pth` into it, which
    the probes' `-I` interpreter then ran): they run on `sys.executable` with `-I -S`, outside the run directory."""
    subprocess.run([python, "-I", "-m", "venv", "--without-pip", str(where)], check=True, capture_output=True)
    exe = where / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.exists():
        raise RunRefused(f"the probe interpreter was not created at {exe}")
    return str(exe)


def regression_tests(repo: pathlib.Path, project: Project, story: str, delivered: dict[str, bool]) -> tuple[str, ...]:
    """H-REGRESSION-001: the tests of every earlier committed story that produced them or that main holds now; with
    none, the story's own."""
    def held(p: str) -> bool:
        return git(repo, "cat-file", "-e", f"refs/heads/main:{p}").returncode == 0
    named = tuple(p for s, produced in delivered.items() for p in project.stories[s]["tests"] if produced or held(p))
    return named or tuple(project.stories[story]["tests"])


def story_where(run, project: Project, story: str):
    """What the diagnostic sink (app/diagnostics) names a probe observation of `story` by, read when it is made: the
    attempt the kernel's projection holds, the parent the attempt began at (the journal's `story/begin`) and whether
    its admission is over (a `story/admitted` of the story after that `story/begin`: what is measured after it is the
    candidate's or the merge's, whatever commit it is at) and — fixed by the plan — the specs the story introduces or
    verifies and the criteria each spec answers. Read-only: nothing here writes the journal or reaches a decision."""
    mine = [o for o in project.plan.obligations if o.story_id == story]
    criteria: dict[str, list[str]] = {}
    for o in mine:
        criteria.setdefault(o.product_proof_spec_id, []).append(o.criterion_id)
    introduces = frozenset(o.product_proof_spec_id for o in mine if o.role is ObligationRole.INTRODUCE)
    verifies = frozenset(o.product_proof_spec_id for o in mine if o.role is ObligationRole.VERIFY)

    def where() -> dict:
        began, admitted = None, False
        for e in reversed(run.events):      # back to the attempt's own `story/begin`; an admission met on the way is its
            if e.type == "story/admitted" and e.data.get("story_id") == story:
                admitted = True
            elif e.type == "story/begin" and e.data.get("story_id") == story:
                began = e.data.get("parent")
                break
        return {"origin": "proof", "story_id": story, "attempt": ad.attempt_of(run, story)[0], "parent": began,
                "introduces": introduces, "verifies": verifies, "admitted": admitted, "criteria": criteria}
    return where


def probe_factories(sink, where) -> dict:
    """The harness's probe factories by probe id — each probe class as the catalog gives it, tapped by the diagnostic
    `sink` (app/diagnostics: `observe()` overridden, its result returned unchanged; identity, digest and execution
    digest are the catalog's). `where` names what its observations are of."""
    def maker(factory):
        probe = diagnostics.tapped(factory, sink, where)
        return lambda on_range, scratch: probe(on_range=on_range, scratch=scratch)
    return {e.probe_id: maker(e.factory) for e in catalog.CATALOG}


def client_identity(exe: str | None) -> str:
    if not exe:
        return "opencode (absent)"
    try:
        version = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        version = f"unavailable: {type(e).__name__}"
    return f"opencode {version} binary-sha256:{_sha(pathlib.Path(exe).read_bytes())}"


def layers_of(project: Project, settings: Settings) -> dict:
    """The RunSpec's settings layers (everything but the revision): what `runspec_hash` binds of the bundle and the
    settings — and so what `verify` re-derives the hash from to bind RUN.json's settings to the journal."""
    return {"workload": {"value": project.name, "layer": "bundle"}, "bundle_digest": {"value": project.digest, "layer": "bundle"},
            "plan_hash": {"value": project.plan.plan_hash, "layer": "plan"},
            "requirements_sha256": {"value": project.requirements_sha256, "layer": "bundle"},
            "settings_sha256": {"value": _sha(json.dumps(settings.content, sort_keys=True).encode()), "layer": "settings"},
            "limits": {"value": {k.value: v for k, v in settings.limits.items()}, "layer": "settings"},
            "budget": {"value": settings.budget, "layer": "settings"},
            "max_turns_per_session": {"value": settings.max_turns_per_session, "layer": "settings"},
            "timeouts_s": {"value": settings.timeouts_s, "layer": "settings"},
            # V2.1: bound only when the settings name it, so a 2.0.0 run's RunSpec re-derives unchanged — as given
            # (policy and floor, and the finder with its pinned binary when named)
            **({"review": {"value": dict(settings.content["review"]), "layer": "settings"}}
               if settings.review and settings.review.get("given") else {})}


def runspec_of(project: Project, settings: Settings, pre: dict, client_id: str, python: str, scanner):
    """The run's RunSpec. `python` is the developer tests' interpreter; the probes' is this process's (V2.1), and each
    active probe is bound by the digest of the bytes that run (its EXECUTION_DIGEST, V2-007)."""
    obs = pre["observation"]
    identity = {"provider": settings.provider, "endpoint": settings.endpoint, "declared_model": settings.model,
                "route": settings.route, "client": client_id}
    models = [attested(n, preflight=preflight.fingerprint_fields(obs), enforcement=Enforcement.PARTIAL,
                       deployment=preflight.deployment(obs), **identity) for n in ("developer", "reviewer")]
    scan = (verified("scanner", pathlib.Path(scanner.exe), Enforcement.PARTIAL, tool="ruff") if scanner.name == "ruff"
            else opaque("scanner", Enforcement.PARTIAL, tool="none"))
    caps = [verified("kernel", kernel_digest().encode(), Enforcement.FULL),
            verified("python", pathlib.Path(sys.executable), Enforcement.PARTIAL, version=platform.python_version()),
            verified("test-python", pathlib.Path(python), Enforcement.PARTIAL),
            verified("git", pathlib.Path(shutil.which("git")), Enforcement.PARTIAL),
            *[verified(e.probe_id, executing(e.factory).encode(), Enforcement.PARTIAL) for e in catalog.CATALOG if e.active],
            *models, scan]
    return resolve(caps, layers_of(project, settings), project.plan.baseline)


def productproof(project: Project, events: list[dict], committed: set[str]) -> dict:
    proofs = {}
    for e in events:
        if e["type"] == "proof/verified":
            proofs[(e["data"].get("story_id"), e["data"].get("criterion_id"))] = {
                "candidate": e["data"].get("candidate"), "seq": e["seq"], "agreement": e["data"].get("agreement"),
                "verdict": e["data"].get("verdict")}
    rows = []
    for o in project.plan.obligations:
        spec = project.specs[o.product_proof_spec_id]
        proof = proofs.get((o.story_id, o.criterion_id))
        satisfied = bool(proof and proof["agreement"] and proof["verdict"] == spec.candidate_expectation.value)
        rows.append({"story": o.story_id, "criterion": o.criterion_id, "role": o.role.value, "spec": spec.id,
                     "probe_id": spec.probe_id, "expected": spec.candidate_expectation.value, "last_proof": proof,
                     "satisfied_at_last_proof": satisfied, "delivered": satisfied and o.story_id in committed})
    return {"obligations": rows, "total": len(rows), "satisfied_at_last_proof": sum(r["satisfied_at_last_proof"] for r in rows),
            "delivered": sum(r["delivered"] for r in rows)}


def delivery(project: Project, events: list[dict], results: dict, budget_stop: str | None, errors: list) -> tuple[str, list[str], set[str]]:
    """From the journal: PASS only when every plan story's last outcome is its commit, the budget stopped nothing and
    no story was refused; NOT_REACHED when no story reached its gate. `budget_stop` is an actual stop (`budget_stops`),
    never spend that merely sits at a ceiling (review IR-02)."""
    last, decided = {}, False
    for e in events:
        if e["type"] == "gate/decision":
            decided = True
        if e["type"] in ("story/commit", "story/rollback", "story/retry"):
            last[e["data"]["story_id"]] = e["type"]
    committed = {s for s, v in results.items() if v[-1:] == ["COMMIT"] and last.get(s) == "story/commit"}
    missing = sorted({o.story_id for o in project.plan.obligations} - committed)
    blocked = ([f"{len(missing)} of the plan's stories did not commit: {missing}"] if missing else []) \
        + ([f"the budget ended the run: {budget_stop}"] if budget_stop else []) \
        + ([f"{len(errors)} stories were refused"] if errors else [])
    verdict = "NOT_REACHED" if not decided else ("FAIL" if blocked else "PASS")
    return verdict, blocked, committed


def outcomes_from(events: list[dict]) -> dict[str, list[str]]:
    """Each story's outcomes, in order, as the journal records its decisions (story/commit, story/rollback,
    story/retry) — the story_state projection's words."""
    word = {"story/commit": "COMMIT", "story/rollback": "ROLLBACK", "story/retry": "RETRY"}
    out: dict[str, list[str]] = {}
    for e in events:
        if e["type"] in word:
            out.setdefault(e["data"]["story_id"], []).append(word[e["type"]])
    return out


def unfinished(events: list[dict]) -> list[str]:
    """Stories the journal shows begun more often than ended: an attempt that broke off (a refused story)."""
    begun: dict[str, int] = {}
    for e in events:
        if e["type"] in ("story/begin", "story/end"):
            s = e["data"]["story_id"]
            begun[s] = begun.get(s, 0) + (1 if e["type"] == "story/begin" else -1)
    return sorted(s for s, n in begun.items() if n > 0)


def main_problems(repo: pathlib.Path | None, events: list[dict], baseline: str, final: str) -> list[str]:
    """X3 (Delivery Gate 1): why `final` is not the main this run's journal leaves — none when it is. Read-only.

    The journal leaves main at its last `story/commit` revision, the plan baseline before any. Each story begins at
    that main; each committed revision is the kernel's merge of the attempt — first parent the attempt's `story/begin`
    parent, second a candidate the attempt proved — or that parent itself (a merge git made no commit for). Past them
    main may hold only the merge (its `merge` check) of the last attempt of a story begun and never ended, made the same
    way: refused after its merge, before its commit (`lineage.reconcile` names it so). Any other commit on main — even
    one with a proved commit's tree, or a merge an earlier attempt made and reverted — is one no journaled operation of
    the run accounts for. The repository's objects are read as they are (no replace ref stands in for one), and one
    that would show a reader of its main anything else is named too (`repository_problems`).

    With no repository (`repo` None: a run directory kept without repo/) only what the journal alone decides is
    checked: `final` is its last committed revision (the baseline before any), or the journaled merge of a story never
    ended; how main got there is not."""
    def parents(c) -> list[str] | None:
        if not isinstance(c, str) or not FULL_SHA.fullmatch(c):
            return None
        p = git(repo, "rev-list", "--parents", "-n", "1", c, "--")
        line = p.stdout.split() if p.returncode == 0 else []
        return line[1:] if line[:1] == [c] else None

    last_merge: dict = {}       # story -> the merge its last attempt made
    depth: dict = {}            # story -> attempts begun and not ended
    for e in events:
        d, t = e["data"], e["type"]
        if t == "gate/check" and d.get("passed") and str(d.get("check")).endswith(":merge") \
                and str(d.get("detail")).startswith("merged at "):
            last_merge[d["check"][:-len(":merge")]] = d["detail"][len("merged at "):]
        elif t in ("story/begin", "story/end"):
            depth[d.get("story_id")] = depth.get(d.get("story_id"), 0) + (1 if t == "story/begin" else -1)
            if t == "story/begin":
                last_merge.pop(d.get("story_id"), None)
    unended = {m: s for s, m in last_merge.items() if depth.get(s, 0) > 0}
    if repo is None:
        commits = [e["data"].get("revision") for e in events if e["type"] == "story/commit"]
        left = commits[-1] if commits else baseline
        return [] if final == left or final in unended else [
            f"main holds a commit no journaled operation of this run accounts for: main is {final}, the journal leaves {left}"]
    began: dict = {}
    proved: dict = {}           # story -> the candidates its current attempt proved

    def merge_of(c, s) -> bool:     # the kernel's merge of a candidate `s`'s attempt proved, onto the parent it began at
        ps = parents(c)
        return ps is not None and len(ps) == 2 and ps[0] == began.get(s) and ps[1] in proved.get(s, ())

    def reaches(tip, main) -> bool:   # tip is main, or above it only by such merges of stories never ended
        while tip != main:
            s = unended.get(tip) if isinstance(tip, str) else None
            if s is None or not merge_of(tip, s):
                return False
            tip = parents(tip)[0]
        return True

    problems, main = repository_problems(repo), baseline
    for e in events:
        d, t = e["data"], e["type"]
        s = d.get("story_id")
        if t == "story/begin":
            began[s], proved[s] = d.get("parent"), set()
            if not reaches(began[s], main):
                problems.append(f"{s} began at {str(began[s])[:12]}, not at the main the journal leaves ({str(main)[:12]})")
        elif t == "proof/verified":
            proved.setdefault(s, set()).add(d.get("candidate"))
        elif t == "story/commit":
            r = d.get("revision")
            if r != began.get(s) and not merge_of(r, s):
                problems.append(f"{s} committed {str(r)[:12]}, not the kernel's merge of a candidate its attempt "
                                f"proved onto the main it began at ({str(began.get(s))[:12]})")
            main = r
    if not reaches(final, main):
        problems.append(f"main holds a commit no journaled operation of this run accounts for: main is {final}, the "
                        f"journal leaves {main}")
    return problems


def repository_problems(repo: pathlib.Path) -> list[str]:
    """X3: what would make the run's repository show a reader of its main another product than the commit main names: a
    replace ref or a graft (a checkout, an archive or a `git show` there takes them; aisef's own git does not), or a HEAD
    that is not the branch main (a clone checks out the branch HEAD names). Read-only."""
    found = []
    replaced = git(repo, "for-each-ref", "--format=%(refname)", "refs/replace/").stdout.split()
    if replaced:
        found.append(f"the run's repository holds replace refs, so git there shows other content for the commits they "
                     f"name: {', '.join(replaced[:5])}")
    grafts = git(repo, "rev-parse", "--git-path", "info/grafts").stdout.strip()
    if grafts and (pathlib.Path(repo) / grafts).exists():
        found.append(f"the run's repository has a graft file ({grafts}): git there shows commits with parents they do not have")
    head = git(repo, "symbolic-ref", "-q", "HEAD").stdout.strip()
    if head != "refs/heads/main":
        found.append(f"the run's repository HEAD is {head or 'no branch'}, not refs/heads/main: a clone of it checks out "
                     f"another commit than main")
    return found


def _content_sha(p: pathlib.Path) -> str:
    """A file's sha256 — for the record, of its canonical JSON content (a re-serialised identical record is the same
    record; any changed value is not)."""
    data = p.read_bytes()
    if p.name == "RUN.json":
        try:
            data = json.dumps(json.loads(data), sort_keys=True, separators=(",", ":")).encode("utf-8")
        except ValueError:
            pass
    return _sha(data)


def evidence_manifest(out: pathlib.Path) -> dict:
    """The sha256 of every file a verification re-derives from (the repository aside: `final_main` is checked in it):
    the record, the journal, each session stream, the preflight's ledger and observation, the review findings'
    artifacts and the probe observations' (a run directory without any lists exactly what it always did)."""
    files = [out / "RUN.json", out / STARTED, *sorted((out / "run" / "journals").glob("*.jsonl")),
             *sorted((out / "sessions").glob("*.jsonl")), *sorted((out / "preflight").glob("*")),
             *sorted((out / review_verify.ARTIFACT_DIR).glob("*.json")),
             *sorted((out / diagnostics.ARTIFACT_DIR).glob("*.json"))]
    return {"format": MANIFEST_FORMAT,
            "files": {p.relative_to(out).as_posix(): _content_sha(p) for p in files if p.is_file()}}


def anchor_in(out: pathlib.Path) -> str | None:
    """The evidence anchor of the run directory `out` as its manifest says, or None (no manifest)."""
    try:
        return anchor_of(json.loads((out / MANIFEST).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def anchor_of(manifest: dict) -> str:
    """The run's evidence anchor: the digest of its manifest's canonical JSON."""
    return _sha(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def budget_stops(not_run: list[str], sessions: list[dict], budget) -> str | None:
    """What the budget actually stopped: a story not started for it, a session it refused or ended, spend past a ceiling
    or unaccounted. A session's own turn cap is not a run budget stop (the story is judged by its proofs)."""
    stops = list(not_run)
    stops += [f"{s.get('role')} {s.get('story_id')}: {s['stopped']}" for s in sessions
              if str(s.get("stopped") or "").startswith(("max_", "unaccounted"))]
    exceeded = budget.exceeded() if budget is not None else None
    return "; ".join(stops + ([exceeded] if exceeded else [])) or None


def execute(project: Project, settings: Settings, source: pathlib.Path, out: pathlib.Path, *, transport=None,
            client_exe: str | None = None, cals: tuple | None = None, clock=time.time,
            predecessor: pathlib.Path | None = None, accept_unaccounted: bool = False,
            supersede_claim: str | None = None) -> dict:
    """Run the project; the record (also written to <out>/RUN.json, whatever happens). `predecessor`: the run this one
    continues (`aisef run --parent`, V2.1, app/lineage): claimed before the first provider request, its path and
    evidence anchor recorded, its lineage's spend counted against this run's ceilings; a lineage with unaccounted spend
    starts nothing unless `accept_unaccounted` — and one with evidence that cannot be read, or that the run's own record
    shows and is gone (`unread`, app/lineage), starts nothing at all: no flag accepts spend not even a request count is
    known for. Nothing of the predecessor's evidence
    is written — a run refused after the claim leaves its own record and the one claim generation it took (append-only
    history on the predecessor, with the operator's `supersede_claim` assertion if given), never a rewrite — and it is a
    run, never a revision: nothing runs at it."""
    # every path the run hands git or records is absolute: a relative --out given to `git -C out clone ... out/repo`
    # would clone into out/out/repo (found by the CLI integration run, V2.1)
    out, source = pathlib.Path(out).absolute(), pathlib.Path(source).absolute()
    predecessor = pathlib.Path(predecessor).absolute() if predecessor is not None else None
    if out.exists():
        raise RunRefused(f"{out} exists: a run directory is never reused or overwritten")
    continues = None
    if predecessor is not None:
        try:    # a directory this process may not search is a refusal that says so, not "no record" (or a traceback)
            recorded = lineage.is_file(predecessor / "RUN.json")
            if not recorded and not lineage.is_file(predecessor / STARTED):
                raise RunRefused(f"--parent {predecessor}: no run record there")
        except lineage.LineageRefused as e:
            raise RunRefused(f"--parent {predecessor}: {e}") from None
        continues = {"path": str(predecessor), "evidence_anchor": anchor_in(predecessor)}
        if not recorded:    # killed before its record: what it spent is re-derived from its streams, marked so
            continues["recorded"] = False
    out.mkdir(parents=True)
    rec: dict = {"format": FORMAT, "bundle_digest": project.digest, "project": project.name, "plan_hash": project.plan.plan_hash,
                 "settings": settings.content, "started": clock(), "stage": "repository", "kernel_digest": kernel_digest(),
                 "platform": {"system": platform.system().lower(), "python": platform.python_version()},
                 **({"continues": continues} if continues else {})}
    with (out / STARTED).open("x", encoding="utf-8") as f:
        f.write(json.dumps({k: rec[k] for k in ("format", "bundle_digest", "project", "plan_hash", "started",
                                                 "kernel_digest", "platform") if k in rec}
                           | {"settings_sha256": _sha(json.dumps(settings.content, sort_keys=True).encode()),
                              **({"continues": continues} if continues else {})}, indent=1, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    inherited = None
    run = None
    developer = reviewer = budget = sink = None
    results: dict = {}
    errors: list = []
    not_run: list[str] = []
    failure: BaseException | None = None
    try:
        # ROADMAP-2.2 A1: the nine invariants are armed in THIS process before anything else of the run — the runtime
        # registration resolves and digests every CODE enforcement mechanism of the installed kernel; a registry that
        # does not register fails the run closed (RegistrationError is an InvariantError: uncontainable, and the
        # finally still writes the record, B3). What this does and does not establish: invariants.RUNTIME_STATEMENT.
        rec["stage"] = "invariants"
        armed = invariants.arm_runtime()
        rec["invariants"] = {"armed": sorted(i.value for i in armed.invariants),
                             "registry_digest": armed.registry_digest,
                             "code_mechanism_digest": armed.code_mechanism_digest,
                             "statement": invariants.RUNTIME_STATEMENT}
        # V2.1: before the claim on a predecessor, the clone, the test interpreter, the route's preflight and any
        # session; a run whose review is not OCR has no such record
        rec["stage"] = "ocr identity"
        ident = ocr_identity(settings)
        if ident is not None:
            rec["ocr_identity"] = ident
            if ident["status"] != "PASSED":
                raise RunRefused(ocr_refusal(ident))
        # ROADMAP-2.2 D4: the pinned client binary, checked before anything is started or sent (and re-checked by
        # every session at the moment of use) — the review_ocr pattern; a run with no pin resolves the client on the
        # PATH it gives, 2.0.0's rule. Byte identity, never build provenance (review_ocr's own caveat).
        client_pin = getattr(settings, "client_pin", None)    # a settings stand-in may not carry it (S2 kill test)
        if client_pin is not None:
            rec["stage"] = "client identity"
            pin = client_pin
            why = review_ocr.pinned(pin["exe"], pin["sha256"])
            rec["client_pin"] = {"exe": pin["exe"], "sha256": pin["sha256"], "when": OCR_WHEN,
                                 "status": "PASSED" if why is None else "REFUSED",
                                 "statement": "sha256 byte identity against the operator's pin; not build provenance"}
            if why is not None:
                raise RunRefused(f"client_pin: the client binary fails the identity check before the run — {why}. "
                                 f"Find out why before changing the pin: a wrong path, a file that cannot be read, a "
                                 f"binary that was replaced or updated. Re-pin only a file you have checked: set "
                                 f"client_pin.exe to its absolute path and client_pin.sha256 to its sha256 "
                                 f"({SHA256_OF}). No session was started and no provider request was sent.")
        if predecessor is not None:     # V2.1: before any provider request — a run that loses the claim spends nothing
            rec["stage"] = "claim"
            try:
                rec["continues"]["claim"] = lineage.claim(predecessor, out, clock(), supersede_claim)
            except lineage.LineageRefused as e:
                raise RunRefused(str(e)) from None
            inherited = lineage.lineage_account(predecessor, out)
            # the four counters are what the readable parts spent (a lower bound while `total` is None: no sum stands for
            # the lineage's total), `runs` which part spent what, `unaccounted` and `unread` what is not known
            rec["continues"]["account"] = {k: inherited[k] for k in (*lineage.SPEND, "unaccounted", "unread", "total",
                                                                   "runs")}
            if inherited["unread"]:     # a part not reconciled at all: nothing the operator names accepts it
                raise RunRefused(f"the lineage of {predecessor} has evidence that is there and cannot be read, or that the "
                                 f"run's own record or journal shows was there and is gone, so what it "
                                 f"spent is not known (not 0): no paid work starts, and --accept-unaccounted does not "
                                 f"cover it (it accepts spend the evidence reads as sent and never answered, not "
                                 f"evidence that cannot be read or is gone; --supersede-claim does not either). Make it "
                                 f"readable again — its permissions, or a faithful "
                                 f"copy of the run directory at {lineage.unread_runs(inherited)} (a sessions directory, a "
                                 f"session stream or the preflight's ledger that is gone comes back from such a copy, "
                                 f"never from a rebuilt or edited file) — and run again; where that cannot be "
                                 f"done this lineage cannot be continued (`aisef run` without --parent inherits nothing, "
                                 f"its ceilings are its own). This run began nothing and nothing earlier was written or "
                                 f"changed (the claim it took stays as history, superseded by evidence on the next run): "
                                 f"{'; '.join(inherited['unread'])[:1500]}")
            if inherited["unaccounted"]:
                if not accept_unaccounted:
                    raise RunRefused(f"the lineage of {predecessor} has spend no evidence accounts for — no paid work "
                                     f"starts until it is reconciled or accepted (--accept-unaccounted): "
                                     f"{'; '.join(inherited['unaccounted'])[:1500]}")
                rec["continues"]["accepted_unaccounted"] = list(inherited["unaccounted"])
        rec["stage"] = "repository"
        check_git()
        repo = out / "repo"
        cloned = git(out, "clone", "--quiet", "--no-hardlinks", str(source.resolve()), str(repo))
        if cloned.returncode != 0:
            raise RunRefused(f"the project repository could not be cloned: {cloned.stderr.strip()[:200]}")
        check_repository(project, repo, clone=False)     # the run's own clone
        if git(repo, "checkout", "-q", "-B", "main", project.plan.baseline).returncode != 0:
            raise RunRefused("the baseline could not be checked out as main")
        # ROADMAP-2.2 G1: the serve-surface tripwire — the tree the developer will be served, scanned for the sealed
        # stimulus/observable content and for the project's own bundle before anything is served; every session's
        # prompt and environment are scanned again at its start (client.session). tripwire.STATEMENT says what this
        # does and does not establish.
        rec["stage"] = "stimulus tripwire"
        wire = tripwire.needles_of(project)
        rec["stimulus_tripwire"] = tripwire.scan_repo(repo, project, wire)
        if rec["stimulus_tripwire"]["hits"]:
            raise RunRefused(tripwire.refusal(rec["stimulus_tripwire"]["hits"], "the repository tree at the baseline"))
        rec["stage"] = "admission"
        rec["admission"] = admit(project, calibrations() if cals is None else cals)
        if not rec["admission"]["admitted"]:
            raise RunRefused(f"the plan is not admitted (RFC §12): {rec['admission']['failed']}")
        rec["stage"] = "test interpreter"
        python = probe_interpreter(out / "test-python")
        # D4: a declared pin names the binary; the PATH lookup (and the test-only client_exe override) is the unpinned rule
        exe = (client_pin["exe"] if client_pin is not None else None) or client_exe or client_on_path(settings)
        if settings.confinement is not None:    # V2.1 (F): measured before the first provider request, never assumed —
            rec["stage"] = "confinement"        # with the sessions' client and a worktree of the run's repository
            rec["confinement"] = confine.measure(settings.confinement, out / "confinement", exe, repo)
            if rec["confinement"]["problems"]:
                raise RunRefused("confinement was asked for and is not provided: " + "; ".join(rec["confinement"]["problems"]))
        rec["stage"] = "preflight"
        if not exe:
            raise RunRefused("the client (opencode) is not on the PATH the run gives it")
        # the client's own configuration decides where its sessions go: it must be the endpoint the preflight attests
        configured, config_key = client.configured_provider(settings.provider)
        if configured != settings.endpoint:
            raise RunRefused(f"the client's configuration sends provider {settings.provider} to {configured}, not to the "
                             f"attested endpoint {settings.endpoint}")
        key = os.environ.get(settings.api_key_env, "") if settings.api_key_env else config_key
        transport = transport or preflight.http_transport(settings.endpoint, key)
        pre = preflight.run(settings.route, settings.chat_probes, transport, out / "preflight", settings.served_model,
                            settings.listed_owner)
        rec["preflight"] = pre
        if pre["verdict"] != "ATTESTED":
            raise preflight.IdentityStop("the route is not attested: " + "; ".join(pre["problems"]))
        if pre["accounting"]["unaccounted"]:
            raise preflight.IdentityStop(f"preflight requests unaccounted: {pre['accounting']['unaccounted']}")
        scanner = ad.scanner()
        spec = runspec_of(project, settings, pre, client_identity(exe), python, scanner)
        rec.update(runspec_hash=spec.runspec_hash, aggregate_min_grade=spec.aggregate_min_grade.value, scanner=scanner.name)
        rec["stage"] = "run"
        run = RunScope(out / "run", "aisef-run", spec=lambda: spec, clock=clock)
        run.begin()
        work = out / "work"
        (work / "ws").mkdir(parents=True)
        (work / "merge").mkdir()
        ws, merger = GitWorkspace(repo, work / "ws"), GitMerger(repo, "main", work / "merge")
        logs = out / "sessions"
        budget = client.Budget(settings.budget, pre["accounting"], logs,
                               lambda: sum(1 for e in run.events if e.type == "provider/request"), inherited,
                               prices=settings.prices, max_cost=getattr(settings, "max_cost", None))   # C2: dollar ceiling
        # ROADMAP-2.2 G2: the fence the settings declare — run-scoped XDG data/state/cache (never CONFIG, which
        # resolves the provider key), a per-worktree OPENCODE_PERMISSION composed in client.session where the cwd is
        # known (the run's repo is allowed: a worktree's .git file points into it), and an output-token ceiling
        fence = getattr(settings, "client_fence", None)       # a settings stand-in may not carry it
        xdg_home = None
        if fence is not None and fence.get("xdg") == "run-scoped":
            xdg_home = out / "client-xdg"
            for sub in ("data", "state", "cache"):
                (xdg_home / sub).mkdir(parents=True, exist_ok=True)
        kw = {"model": settings.route,
              "env": client.environment(settings.client_env, client.overlay(settings.route, settings.model_limit),
                                        xdg_home=str(xdg_home) if xdg_home is not None else None),
              "budget": budget, "turn_cap": settings.max_turns_per_session, "exe": exe,
              # the operator's values the client receives, and the provider key: never left in a session's evidence
              "secrets": tuple(v for v in (*(os.environ.get(n, "") for n in settings.client_env), key) if len(v) >= 8),
              **({"confine": settings.confinement} if settings.confinement is not None else {}),
              **({"fence": {**fence, "allow": (str(repo),)}} if fence is not None else {}),
              **({"pin_sha256": client_pin["sha256"]} if client_pin is not None else {}),
              **({"needles": wire["needles"]} if wire["needles"] else {})}   # G1: scanned again at every session
        # PM-8: what a probe saw, for the operator (app/diagnostics) — the directory beside the run's other evidence,
        # outside every checkout; whether the sessions' sandbox mounts it is read from the wrapper's own command line
        sink = diagnostics.Sink(out, kw["secrets"], diagnostics.access_of(
            out / diagnostics.ARTIFACT_DIR, settings.confinement, kw["env"], exe))
        developer = ad.Developer(run, project, logs, kw, settings.timeouts_s["developer"])
        # V2.1 (F): confined, the model reviewer's checkout is bound read-only — it writes nothing of the host
        rkw = {**kw, "workspace_writable": False} if settings.confinement is not None else kw
        reviewer = ad.Reviewer(run, project, logs, rkw, settings.timeouts_s["reviewer"], review=settings.review,
                               probe_timeout_s=settings.timeouts_s["probe"], interpreter=sys.executable,
                               route={"url": settings.endpoint, "token": key, "model": settings.model,
                                      "env": {k: v for k, v in client.environment(settings.client_env, {}).items()
                                              if k != "OPENCODE_CONFIG_CONTENT"}}, diagnostics=sink)
        adapters = sr.Adapters(developer, reviewer, scanner, merger, ws)
        env = ExecutionEnv(sys.executable, settings.timeouts_s["probe"], Enforcement.PARTIAL)   # V2.1: never the tests' venv
        policy = sr.Policy(settings.limits, TestsPolicy(True), tool_timeout_s=settings.timeouts_s["tool"])
        delivered: dict[str, bool] = {}
        for story in project.order():
            why = budget.reached()
            if why:
                results[story] = [f"NOT_RUN: {why}"]
                not_run.append(f"{story} not run: {why}")
                continue
            tests = tuple(project.stories[story]["tests"])
            inputs = sr.StoryInputs(project.specs, probe_factories(sink, story_where(run, project, story)), env,
                                    te.DeveloperTests(story, tests),
                                    te.DeveloperTests(story, regression_tests(repo, project, story, delivered)),
                                    te.Dependencies(frozenset(), frozenset(project.product_roots)), te.UNITTEST,
                                    test_interpreter=python)
            try:
                r = sr.run_story(run, project.plan, story, inputs, adapters, policy)
                results[story] = [a.outcome for a in r.attempts]
                if results[story][-1:] == ["COMMIT"]:
                    delivered[story] = all(git(repo, "cat-file", "-e", f"refs/heads/main:{p}").returncode == 0 for p in tests)
            except Exception as e:  # noqa: BLE001 — a typed refusal of one story is recorded; the run goes on
                errors.append({"story": story, "error": f"{type(e).__name__}: {e}"[:2000]})
                results[story] = [f"REFUSED: {type(e).__name__}"]
                if run._state != "RUNNING":
                    break
        rec["stage"] = "finished"
    except BaseException as e:      # recorded by the `finally` below as it propagates: nothing of the run is lost to it
        failure = e
        raise
    finally:
        closed = None
        try:
            closed = _close_run(run)
        finally:    # B3: the record is written even when closing the run raises; that exception then propagates
            rec["journal"] = _journal_info(run, closed if closed is not None or run is None else f"closing failed in state {run._state}")
            events = [{"seq": e.seq, "type": e.type, "data": plain(e.data)} for e in run.events] if run is not None else []
            sessions = (developer.sessions if developer else []) + (reviewer.sessions if reviewer else [])
            stop = budget_stops(not_run, sessions, budget)
            verdict, blocked, committed = delivery(project, events, results, stop, errors)
            final = tip(out / "repo", "main") if (out / "repo").exists() else None   # X3: the branch, by its full name
            if events:    # X3: PASS only while main is the main the journal leaves (an unread main is not); nothing re-pointed
                try:
                    moved = main_problems(out / "repo", events, project.plan.baseline, final)
                except Exception as e:  # noqa: BLE001 — never costs the record (B3); an unchecked main is no PASS
                    moved = [f"main could not be checked against the journal: {type(e).__name__}: {e}"[:500]]
                blocked += moved
                verdict = "FAIL" if moved and verdict == "PASS" else verdict
            rec.update(finished=clock(), story_outcomes=results, story_errors=errors, final_main=final or None,
                       delivery_verdict="FAIL" if failure is not None and verdict == "PASS" else verdict, delivery_blocked_by=blocked,
                       plan_quality_verdict="NOT_CLAIMED", generalization_claim="NONE",
                       productproof=productproof(project, events, committed) if events else None,
                       budget=budget.account() if budget else None, budget_stop=stop,
                       sessions=[{k: v for k, v in s.items() if k != "text"} for s in sessions],
                       failure=None if failure is None else {"type": type(failure).__name__, "detail": str(failure)[:2000],
                                                             "stage": rec.get("stage")})
            if sink is not None:     # PM-8: the operator's diagnostics: where, for whom, what is and is not enforced
                rec["diagnostics"] = sink.report()
            try:    # V2.1 (D): what the run used, from its evidence; a fault here never costs the record
                rec["usage"], rec["no_progress"] = usage.usage(out, events, settings.prices, rec), usage.no_progress(events)
                if continues:     # each run of the lineage once: the predecessor's lineage, then this run's own
                    rec["lineage_usage"] = lineage.usage_lineage(predecessor, out, rec["usage"], settings.prices)
            except Exception as e:  # noqa: BLE001 — named in the record, re-derived by --verify
                rec["usage"] = {"error": f"{type(e).__name__}: {e}"[:500]}
            (out / "RUN.json").write_text(json.dumps(rec, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
            try:    # after the record: the manifest binds it; its digest is the anchor the operator keeps
                (out / MANIFEST).write_text(json.dumps(evidence_manifest(out), indent=1, sort_keys=True) + "\n", encoding="utf-8")
            except OSError:
                if failure is None:
                    raise
    return rec


def _close_run(run) -> str | None:
    """Close the RunScope however the run ended: a normal shutdown, or — if the kernel refuses it (an open story) —
    its interruption. How it closed."""
    if run is None:
        return None
    closed = run._state
    if run._state == "RUNNING":
        try:
            run.shutdown()
            closed = "SHUTDOWN"
        except ShutdownRefused as e:
            run.interrupt()
            closed = f"INTERRUPTED after a refused shutdown: {e}"
    return closed


def _journal_info(run, closed: str | None) -> dict | None:
    """The journal's location (relative to the run directory), digest and length, as it is on disk now."""
    if run is None:
        return None
    path = run.journal_path
    data = path.read_bytes() if path.exists() else b""
    return {"path": path.relative_to(path.parents[2]).as_posix(), "sha256": _sha(data), "lines": data.count(b"\n"),
            "closed": closed}


def _close(run) -> dict:
    """Close the run and name its journal (used where the closing and the record are one step)."""
    return {"journal": _journal_info(run, _close_run(run))}
