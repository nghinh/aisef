"""Verify a finished run directory from its own evidence: the raw journal reconstructs (format 3: every line's hash
chains to the one before), it is the journal RUN.json names (digest and length), and the record's delivery verdict and
ProductProof account are what the journal and the project bundle re-derive.

V2.1 (V2-02, backlog V21-30): nothing that could RAISE a verdict is taken from the record. The story outcomes are the
journal's decisions; the settings the record names are bound to the journal by re-deriving the RunSpec hash the
journal chained (capability/resolved + run/spec-resolved); the spend is re-derived from the session streams and the
preflight ledger with those settings' ceilings; a story the journal shows begun and never ended is a refused story.
What the record alone says can only LOWER the verdict (a run failure, a refused story, a budget stop) — and the
record and every evidence file are bound by EVIDENCE.json, whose digest is the anchor the run printed: given that
anchor (`expect_anchor`), a consistent rewrite of the whole directory is refuted too. Without it, verification proves
consistency, not authenticity: the run directory is writable by its operator's user. A file that is damaged, or is not
what a run writes, is a finding — REFUTED with its cause — never a traceback in place of a verdict.

The journal's boundary (B-03 round 3): the reader checks each event and the hash chain, and not the lifecycle the
control projections enforce when the kernel writes — a story that commits twice, an event of a story after its commit.
A journal the six projections refuse is not one the kernel could have written: it is REFUTED naming the projection and
the event, and nothing is re-derived from it (as for a journal that does not reconstruct).

X3 (Delivery Gate 1): the final `main` is re-derived from the journal too (`run.main_problems`): a record whose
`final_main` is not the main the journal leaves — a commit the developer's code or a process it left put on main, one
with a proved commit's tree included — is REFUTED, whatever its verdict; with the run's repo/ there, so is a repository
whose branch main is not that commit (read by its full name, its objects without replacement) or that would show a reader
of main other content (a replace ref, a graft, a HEAD that is not main). Without repo/, a record that names a final_main
and says PASS or whose journal committed a story is checked against the journal alone; the verification says what it
checked. What VERIFIED attests is `SCOPE`."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re

from aisef2.app import client, diagnostics, preflight, review_verify, settings, usage
from aisef2.app import run as R
from aisef2.invariants import registry as invariants
from aisef2.app.bundle import Project
from aisef2.arch.enums import Enforcement, IdentityGrade
from aisef2.journal import format3
from aisef2.journal.fold import Folder, ProjectionError
from aisef2.journal.projections import PROJECTIONS
from aisef2.orchestrate.workspace import tip
from aisef2.product.contract import plain
from aisef2.runtime.capability import CapabilityIdentity
from aisef2.runtime.runspec import resolve


def _projection_refusal(events) -> tuple[str, str, int, str] | None:
    """The first event of the reconstructed journal that one of the six control projections refuses, as (projection id,
    event type, seq, why) — else None. The authority is the writer's own (`Authority.append`): each projection's
    `Folder` is advanced over the events in seq order, so a journal is admitted here exactly when the kernel's writer
    could have written it."""
    folders = [(p.id, Folder(p)) for p in PROJECTIONS.values()]
    for e in events:
        for pid, folder in folders:
            try:
                folder.advance(e)
            except ProjectionError as err:
                return pid, e.type, e.seq, str(err)
    return None


def _runspec_problems(project: Project, rec: dict, events: list[dict]) -> tuple[list[str], settings.Settings | None]:
    """The record's settings, bound to the journal: the RunSpec hash re-derived from the journal's capabilities and the
    record's settings is the hash the journal chained. The settings when they are bound, else why not."""
    spec = next((e["data"] for e in events if e["type"] == "run/spec-resolved"), None)
    if spec is None:
        return [], None     # the run ended before its RunSpec: nothing ran under settings
    try:
        s = settings.load(rec.get("settings") or {})
    except settings.SettingsError as e:
        return [f"the record's settings do not load: {e}"], None
    try:
        caps = [CapabilityIdentity(d["name"], IdentityGrade(d["grade"]), d["binding"], Enforcement(d["enforcement"]))
                for d in (e["data"] for e in events if e["type"] == "capability/resolved")]
        derived = resolve(caps, R.layers_of(project, s), spec["revision"]).runspec_hash
    except (KeyError, TypeError, ValueError) as e:
        return [f"the RunSpec does not re-derive from the journal's capabilities: {type(e).__name__}: {e}"[:300]], None
    if derived != spec["runspec_hash"]:
        return ["the record's settings are not the ones the journal's runspec hash binds (re-derived "
                f"{derived[:12]}, journaled {spec['runspec_hash'][:12]})"], None
    return [], s


def _spend(out: pathlib.Path, s: settings.Settings, events: list[dict], rec: dict) -> tuple[dict, str | None, str | None]:
    """What the evidence says was spent (the session streams, the preflight ledger, the journal's provider requests,
    and — V2.1, a continuation — the lineage's, re-derived from the predecessor's evidence as it is now), whether it
    broke a ceiling or cannot be accounted for — the run's own Budget, re-derived — and, when part of the lineage's
    evidence cannot be read now, why the inherited share the record states cannot be re-derived (a finding: it is not
    0, and not what the readable parts sum to)."""
    from aisef2.app import lineage
    base = preflight.accounting(out / "preflight" / "LEDGER.jsonl")
    requests = sum(1 for e in events if e["type"] == "provider/request")
    c = rec.get("continues") or {}
    inherited = lineage.lineage_account(pathlib.Path(c["path"]), out) if c.get("account") else None
    b = client.Budget(s.budget, base, out / "sessions", lambda: requests, inherited)
    cannot = None
    if inherited is not None and inherited["unread"]:
        cannot = ("the lineage's evidence cannot be read now (or is gone: its run's own record shows more than it holds), "
                  "so the spend the record inherited cannot be re-derived "
                  f"(restore it — its permissions, or a faithful copy of the run directories at {lineage.unread_runs(inherited)}"
                  " — and verify again): " + "; ".join(inherited["unread"])[:600])
    return b.spend(), None if cannot else b.exceeded(), cannot


_HEX64 = re.compile(r"[0-9a-f]{64}")

#: X3 (Delivery Gate 1): what VERIFIED attests, and what it does not
SCOPE = ("VERIFIED attests the run directory as its journal decided it: the journal reconstructs and is the one "
         "RUN.json names; the record's verdict, ProductProof account, spend, settings and usage re-derive from it (story "
         "outcomes, a budget stop and story errors are also read from RUN.json, where they can only lower the verdict: "
         "V21-30); and the record's final_main is the main the journal leaves - its last committed revision, or past it "
         "at most the kernel's own merge of a story refused after that merge, before its commit. Where the run's repo/ "
         "is there, that main is also reached from the plan baseline only through the kernel's merges of candidates the "
         "journal proved, and is that repository's refs/heads/main now - read by that full name, its objects without "
         "replacement, in a repository holding no replace ref or graft and whose HEAD is that branch (a record there that "
         "names no final_main is refuted); without repo/ only the journal is checked, and only for a record that names "
         "a final_main and says PASS or whose journal committed a story (a note says what was checked). It is evidence about the journaled revisions only: no probe "
         "runs here, and it says nothing of a later HEAD, another repository or a commit the journal does not name. "
         "Consistency, not authenticity: a consistent rewrite of the record, the journal and the manifest is refuted "
         "only against the anchor the run printed (--expect-anchor).")


def _invariant_problems(rec: dict) -> tuple[list[str], list[str]]:
    """ROADMAP-2.2 A1: the record's invariant arming against what THIS process re-derives — the VALUES are comparable
    only when the verifying kernel is the run's (the run's enforcement bytes are not in the run directory; what a
    verifier can recompute is its own), but the SHAPE of a recorded digest is checkable under any kernel: a digest
    that is not a 64-hex sha256 (None, "", truncated) is malformed provenance and fails closed — a defective kernel
    must not verify its own garbage (B1: 18/19 registry_digest mutants survived the self-referential comparison).
    An absent invariants field is a run of an earlier release (the EVIDENCE.json precedent): a note, never a
    problem. Nothing here can raise a verdict."""
    inv = rec.get("invariants")
    if inv is None:
        return [], ["no invariants field: a run of a release before runtime invariant arming was recorded"]
    if not isinstance(inv, dict):
        return ["RUN.json's invariants field is not an object"], []
    problems = []
    for field in ("registry_digest", "code_mechanism_digest"):
        d = inv.get(field)
        if not (isinstance(d, str) and _HEX64.fullmatch(d)):
            problems.append(f"the record's invariant {field} is not a 64-hex sha256: {d!r}")
    if problems:
        return problems, []
    if rec.get("kernel_digest") != R.kernel_digest():
        return [], ["invariant digests not compared: the verifying kernel is not the run's (kernel_digest differs)"]
    if inv.get("registry_digest") != invariants.registry_digest():
        problems.append("the record's invariant registry digest is not this kernel's (same kernel_digest)")
    if inv.get("code_mechanism_digest") != invariants.runtime_mechanism_digest():
        problems.append("the record's invariant enforcement digest is not this kernel's (same kernel_digest)")
    return problems, []


def verify(project: Project, out: pathlib.Path, expect_anchor: str | None = None) -> dict:
    problems: list[str] = []
    notes: list[str] = []
    try:
        rec = json.loads((out / "RUN.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:     # no record, or not one: nothing to verify against
        return {"verdict": "REFUTED", "problems": [f"{out / 'RUN.json'}: no readable run record ({type(e).__name__})"]}
    if not isinstance(rec, dict) or rec.get("format") != R.FORMAT:
        return {"verdict": "REFUTED", "problems": [f"RUN.json is not a run record of format {R.FORMAT}"]}
    anchor = None
    try:
        stored = json.loads((out / R.MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:     # only an absent file is a run of an older release; one that is there is evidence
        stored = None
        notes.append(f"no {R.MANIFEST}: a run of a release before 2.1 — its record is bound by nothing but itself")
    except ValueError:
        stored = None
        problems.append(f"{R.MANIFEST} is not JSON")
    except OSError as e:
        stored = None
        problems.append(f"{R.MANIFEST} cannot be read ({type(e).__name__})")
    else:
        if not isinstance(stored, dict) or not isinstance(stored.get("files", {}), dict):    # `null` is not "no manifest"
            stored = None
            problems.append(f"{R.MANIFEST} is not an evidence manifest (a JSON object holding its files)")
    if stored is not None:
        anchor = R.anchor_of(stored)
        try:
            fresh = R.evidence_manifest(out)
        except OSError as e:     # a file the manifest binds cannot be read: the finding, with the file
            problems.append(f"an evidence file cannot be read ({type(e).__name__}): {e.filename}")
        else:
            if stored != fresh:
                changed = sorted(k for k in set(stored.get("files", {})) | set(fresh["files"])
                                 if stored.get("files", {}).get(k) != fresh["files"].get(k))
                problems.append(f"the evidence manifest does not match the run directory: {changed[:5]}")
    if expect_anchor is not None and anchor != expect_anchor:
        problems.append(f"the evidence anchor is {anchor and anchor[:12]}, not the {expect_anchor[:12]} the run printed")
    elif expect_anchor is not None:     # the match proves integrity against the value given, nothing about its source
        notes.append("the anchor matches the expected value: authentic only as far as that value came from a store the "
                     "developer cannot write (docs/v2.1/ANCHOR-THREAT-MODEL.md); it does not prove the run happened as "
                     "its journal says")
    if rec.get("bundle_digest") != project.digest:
        problems.append("the run is not of this project bundle")
    j = rec.get("journal")
    events: list[dict] = []
    if not j:
        problems.append("the run has no journal (it ended before the run began)")
    elif not isinstance(j, dict):
        problems.append("RUN.json's journal reference is not an object")
    else:
        try:
            data = (out / j["path"]).read_bytes()
        except (OSError, KeyError, TypeError, ValueError) as e:
            data = b""
            problems.append(f"the journal RUN.json names cannot be read ({type(e).__name__})")
        if hashlib.sha256(data).hexdigest() != j.get("sha256") or data.count(b"\n") != j.get("lines"):
            problems.append("the journal is not the one RUN.json names (digest or length)")
        try:
            journal = format3.reconstruct(data.decode("utf-8"))
            refused = _projection_refusal(journal.events)
            if refused is None:
                events = [{"seq": e.seq, "type": e.type, "data": plain(e.data)} for e in journal.events]
            else:     # not a journal the kernel could have written: nothing is re-derived from it
                pid, kind, seq, why = refused
                problems.append(f"the journal violates the control projections the kernel's writer enforces: {pid} "
                                f"refuses {kind} at seq {seq}: {why}"[:500])
            if journal.torn_tail:
                problems.append("the journal ends in a torn line")
        except Exception as e:  # noqa: BLE001 — any refusal of the reader is the finding
            problems.append(f"the journal does not reconstruct: {type(e).__name__}: {e}"[:500])
    # what follows re-derives from the record's fields and the evidence's files: a field of another type than the run
    # writes, a stream or a ledger that does not read, is a finding — never a traceback in place of a verdict
    verdict = None
    try:
        found, said = review_verify.artifact_problems(out, events)     # a review row binds its artifact's bytes
        problems += found
        notes += said
        found, said = diagnostics.artifact_problems(out, events, rec)  # PM-8: the operator's probe observations; no verdict
        problems += found
        notes += said
        outcomes = R.outcomes_from(events)
        recorded = rec.get("story_outcomes") or {}
        differ = sorted(s for s in outcomes if recorded.get(s) != outcomes[s])
        if differ:
            problems.append(f"the record's story outcomes are not the journal's for {differ}")
        refused = R.unfinished(events)
        bound, s = _runspec_problems(project, rec, events)
        problems += bound
        found, said = _invariant_problems(rec)   # ROADMAP-2.2 A1: the record's invariant arming, re-derived
        problems += found
        notes += said
        stop = None
        if s is not None:
            spent, stop, cannot = _spend(out, s, events, rec)
            claimed = (rec.get("budget") or {}).get("spent") or {}
            off = [k for k in client.Budget.KEYS if claimed.get(k) != spent[k]]
            if cannot:
                problems.append(cannot)
            elif off:
                problems.append(f"the record's spend is not what the evidence re-derives for {off}")
            accepted = (rec.get("continues") or {}).get("accepted_unaccounted")
            if accepted:    # the ceilings were enforced against the known part of the lineage: said, not hidden
                notes.append(f"the run continued a lineage with spend no evidence accounts for ({len(accepted)} listed in "
                             "continues.accepted_unaccounted), accepted by name: its ceilings were enforced against the "
                             "known part, and the lineage's total is not known")
        # what can only lower the verdict is taken from the record too; nothing in it can raise one
        errors = [{"story": x, "error": "begun and never ended in the journal"} for x in refused] + list(rec.get("story_errors") or [])
        verdict, _, committed = R.delivery(project, events, outcomes, stop or rec.get("budget_stop"), errors)
        if rec.get("failure") and verdict == "PASS":
            verdict = "FAIL"
        repo = out / "repo" if (out / "repo").exists() else None
        delivers = "PASS" in (verdict, rec.get("delivery_verdict")) or any(e["type"] == "story/commit" for e in events)
        if events and repo is None and delivers:     # X3 without the repository: what the journal alone decides
            notes.append("no repo/: final_main is checked against the journal alone (its last committed revision, or the "
                         "journaled merge of a story never ended) - not how main got there, nor any repository"
                         if rec.get("final_main") else "no repo/ and no final_main: the record names no main, and no "
                         "main is verified")
        if events and (repo is not None or (delivers and rec.get("final_main"))):   # X3: the record's main, from the journal
            moved = R.main_problems(repo, events, project.plan.baseline, rec.get("final_main"))
            problems += moved
            verdict = "FAIL" if moved and verdict == "PASS" else verdict
        if rec.get("delivery_verdict") != verdict:
            problems.append(f"the record says {rec.get('delivery_verdict')}; the journal re-derives {verdict}")
        if events and rec.get("productproof") != R.productproof(project, events, committed):
            problems.append("the record's ProductProof account is not the one the journal re-derives")
        if isinstance(rec.get("usage"), dict) and "error" not in rec["usage"]:     # V2.1: the account is the evidence's
            try:
                prices = settings.load(rec.get("settings") or {}).prices
            except settings.SettingsError:
                prices = None
            if rec["usage"] != json.loads(json.dumps(usage.usage(out, events, prices, rec), default=str)) \
                    or rec.get("no_progress") != usage.no_progress(events):
                problems.append("the record's usage is not what the evidence re-derives")
        if rec.get("final_main") and (out / "repo").exists():
            if tip(out / "repo", "main") != rec["final_main"]:     # X3: the branch, by its full name
                problems.append("the run's repository main is not the record's final main")
    except Exception as e:  # noqa: BLE001 — whatever the reader refuses is the finding
        problems.append(f"the record cannot be re-derived from the evidence: {type(e).__name__}: {e}"[:500])
    return {"verdict": "REFUTED" if problems else "VERIFIED", "problems": problems, "delivery_verdict": verdict,
            "journal_events": len(events), "evidence_anchor": anchor, "notes": notes, "scope": SCOPE}
