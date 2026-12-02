"""The trusted publish controller: the only code that decides a production PyPI upload (owner rulings "TRUSTED PUBLISH
BOUNDARY CORRECTION" and "... G14 RESOLUTION", 2026-12-01). .github/workflows/publish-controller.yml runs it from ITS OWN
checkout of master, after proving it is master's head NOW (`revision_problems`): a later master commit (a HOLD, a
revocation) fails every older run, re-run and retry. The trust root is master, never a variable or secret: the owner's
keys and signed statements (KEYS_REL, CHAIN_REL; `authority`). The release commit is data: `fetch` copies its git objects
into a new bare repository, which is only read (NO_FORGERY); nothing of the release is checked out or executed.

    python3 -I    validation/publish_controller.py fetch   SHA GITDIR [--shallow]          # --shallow: the OIDC job
    python3 -I    validation/publish_controller.py verify  VERSION SHA GITDIR RUN_ID       # unprivileged; verified=
    python3 -I -S validation/publish_controller.py publish VERSION SHA GITDIR DIST VERIFIED  # the OIDC job, stdlib only
    python3 -I    validation/publish_controller.py draft   VERSION SHA GITDIR              # owner: entry + statement

The authority core is pub2's (ledger `state`, DOMAIN message, `bindings`, `off_rc`, NO_FORGERY). Ed25519 and master's
whole commit graph are checked only in `verify` (a full-history checkout); `publish` (a one-commit checkout, two release
commits by SHA, no tag) re-checks the rest with the standard library and accepts that verdict only for the `binding` it
recomputes: master's head, commit, ledger state, latest statement, artifacts.

SELF-CONTAINED: this file imports nothing of the tree it sits in. `publish` runs on the standard library alone; `verify`
adds one import, the hash-pinned `cryptography` backend (publish_controller.requirements.txt), inside `_ed25519`. The
strict Ed25519 check (`fingerprint`, `verify`) and the ruling's canonical form (`canonical`) are lifted from the v2.3
line (aisef2/journal/sign.py, validation/v23/ledger_digest.py), their logic unchanged.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tomllib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]    # the TRUSTED checkout this file came from, never the release
DECISIONS = "closure-evidence/v2/cycle2/RELEASE-DECISIONS.json"   # == v2_release_gate.DECISIONS_REL (pinned by test)
RELEASE_DIR = "closure-evidence/v2/release"
SHIPPED = ("aisef", "aisef2", "pyproject.toml", "MANIFEST.in", "README.md")   # == release_rc.SHIPPED (pinned by test)
DOMAIN, SCOPE, ENVIRONMENT = b"aisef-production-publish/1\n", "pypi:aisef", "pypi"
AUTH_DOMAIN = b"aisef-publish-authority/1\n"     # what the owner signs over a statement (never a ledger entry's DOMAIN)
KEYS_REL, CHAIN_REL = "release-authority/OWNER-KEYS.json", "release-authority/AUTHORITY.json"
#: sha256(canon(s1)), the owner's signed genesis statement (= s2's `prev`), set by the owner's reviewed genesis PR. "" =
#: none yet: fail closed. Only a chain starting with it is the owner's (N6: a self-signed genesis anywhere is foreign).
GENESIS = ""
API = "https://api.github.com"    # hard-coded: no variable redirects a read or its token
REPOSITORY, REPOSITORY_ID, BRANCH = "nghinh/aisef", "1358825357", "refs/heads/master"   # G14 read-only inspection
WORKFLOW, OWNERS = ".github/workflows/publish-controller.yml", ".github/CODEOWNERS"
WORKFLOW_REF = f"{REPOSITORY}/{WORKFLOW}@{BRANCH}"
#: N17: the exact reviewed bytes of WORKFLOW (pinned by test); any other text at master's head is refused at run time
WORKFLOW_SHA256 = "7ca17e82f15ba353254316ef95e55a93f44a5ddc9258f08a0d3c79b84f64a8c9"
#: master's pull_request rule, effective (N16): every one of these, in one rule (rules/branches, active rules only)
PULL_REQUEST = {"require_code_owner_review": True, "dismiss_stale_reviews_on_push": True,
                "require_last_push_approval": True}
BYPASS_OK = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]   # DESIGN G1; admin = 5 [I]
BUILD = {"path": ".github/workflows/release.yml", "event": "push", "conclusion": "success"}
NO_FORGERY = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull, "GIT_NO_LAZY_FETCH": "1",
              "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.commitGraph",
              "GIT_CONFIG_VALUE_0": "false", "GIT_CONFIG_KEY_1": "core.fsmonitor", "GIT_CONFIG_VALUE_1": "false",
              "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
_HEX40, _HEX64, _STABLE = re.compile(r"[0-9a-f]{40}"), re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_RUN = re.compile(r"[1-9][0-9]{0,19}")      # one spelling of a run id, the one download-artifact reads (CE-3)
_HEX128 = re.compile(r"[0-9a-f]{128}")
#: the Ed25519 group order (RFC 8032 section 5.1); a signature's s MUST be < L or the encoding is malleable
_L = 2 ** 252 + 27742317777372353535851937790883648493
FIELDS = ("seq", "id", "decision", "subject_to", "cost")    # a ledger ruling's content: what the owner's key signs


class SigningUnavailable(RuntimeError):
    """The Ed25519 backend is not installed: fail closed, never an unsigned fallback."""


def _ed25519():
    """aisef2/journal/sign.py `_ed25519` (v2.3 line): the ONLY import outside the standard library, verify leg only."""
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
    except ImportError as e:
        raise SigningUnavailable(
            "the Ed25519 check needs the 'cryptography' package (validation/publish_controller.requirements.txt); "
            "there is no unsigned fallback") from e
    return ed25519


def fingerprint(pubkey_hex: str) -> str:
    """aisef2/journal/sign.py `fingerprint`, verbatim: sha256 of the 32 RAW key bytes, hex64."""
    if not isinstance(pubkey_hex, str) or not _HEX64.fullmatch(pubkey_hex):
        raise ValueError(f"not an Ed25519 public key (64 lowercase hex): {pubkey_hex!r}")
    return hashlib.sha256(bytes.fromhex(pubkey_hex)).hexdigest()


def verify(pubkey_hex: str, message: bytes, sig_hex: str) -> bool:
    """aisef2/journal/sign.py `verify`, verbatim. Strict RFC 8032 verification. Malformed input (wrong types, wrong
    lengths, non-hex, s >= L, a public key that does not decode to a canonical point) is False, never an exception. A
    missing backend is not an input: it raises `SigningUnavailable` (fail closed; a False there would read as 'forged')."""
    if not isinstance(pubkey_hex, str) or not isinstance(sig_hex, str) or not isinstance(message, bytes):
        return False
    if not _HEX64.fullmatch(pubkey_hex) or not _HEX128.fullmatch(sig_hex):
        return False
    raw_sig = bytes.fromhex(sig_hex)
    if int.from_bytes(raw_sig[32:], "little") >= _L:  # explicit, backend-independent (N2)
        return False
    e = _ed25519()
    try:
        e.Ed25519PublicKey.from_public_bytes(bytes.fromhex(pubkey_hex)).verify(raw_sig, message)
        return True
    except Exception:
        return False


def canonical(entry: dict) -> bytes:
    """validation/v23/ledger_digest.py `canonical`, verbatim: the ruling's content only (FIELDS), canonical JSON."""
    missing = [k for k in FIELDS if k not in entry]
    if missing:
        raise KeyError(f"not a ruling entry: missing {missing}")
    return json.dumps({k: entry[k] for k in FIELDS}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def git(gd: pathlib.Path, *args: str, data: bytes | None = None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "LD_"))}    # CE-5: no inherited override
    return subprocess.run(["git", f"--git-dir={gd}", *args], input=data, capture_output=True, check=True,
                          env={**env, **NO_FORGERY}).stdout


def rev(gd: pathlib.Path, spec: str) -> str:
    return git(gd, "rev-parse", "--verify", spec).decode().strip()


def blob(gd: pathlib.Path, sha: str, rel: str) -> bytes:
    return git(gd, "cat-file", "blob", f"{sha}:{rel}")


def canon(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def state(entries: list) -> str:
    """What a statement and a signed entry bind (ledger_state, LEDGER_PREV_STATE): sha256 of the canonical entries."""
    return hashlib.sha256(canon(entries)).hexdigest()


def digest(statement: dict) -> str:
    """A statement's identity, signature included: the next statement's `prev`, the token verify hands to publish."""
    return hashlib.sha256(canon(statement)).hexdigest()


def message(statement: dict) -> bytes:
    """The bytes the owner signs: AUTH_DOMAIN + the canonical statement without its signature."""
    return AUTH_DOMAIN + canon({k: v for k, v in statement.items() if k != "signature"})


def binding(head: str, sha: str, entries: list, latest: dict, artifacts) -> str:
    """verify's verdict, recomputed by publish from its own data: master's head, the release commit, its ledger state,
    the owner's latest statement and the artifact set (name -> sha256). Any difference refuses the upload."""
    return ":".join((head, sha, state(entries), digest(latest), hashlib.sha256(canon(artifacts)).hexdigest()))


def pinned(chain) -> bool:
    """The statements start with the owner's genesis (GENESIS), the only chain this controller recognizes."""
    try:
        return bool(GENESIS) and digest(chain[0]) == GENESIS
    except Exception:
        return False


def status_rel(version: str) -> str:
    return f"{RELEASE_DIR}/V{version}-STATUS.json"


def freeze_re(version: str) -> re.Pattern:
    return re.compile(rf"{RELEASE_DIR}/V{re.escape(version)}-RC([1-9][0-9]*)-FREEZE\.json")


def fetch(sha: str, gd: pathlib.Path, source: str, shallow: bool = False) -> None:
    """The commit and its history (the RC is an ancestor) into a NEW bare repository: no checkout, ref, tag or hook.
    `shallow` (the OIDC job): exactly two commits by SHA, depth 1: the release and the RC its ledger head names."""
    if not _HEX40.fullmatch(sha) or gd.exists():
        raise ValueError(f"release {sha!r} is not a 40-hex commit id, or {gd} is not a new directory")
    git(gd, "init", "-q", "--bare", str(gd))
    depth = ["--depth=1"] if shallow else []
    git(gd, "fetch", "-q", "--no-tags", *depth, source, sha)
    if rev(gd, f"{sha}^{{commit}}") != sha:
        raise ValueError(f"{sha} is not a commit")
    rc = (json.loads(blob(gd, sha, DECISIONS))["entries"][-1].get("decision") or {}).get("RC_COMMIT") if shallow else 0
    if isinstance(rc, str) and _HEX40.fullmatch(rc):
        git(gd, "fetch", "-q", "--no-tags", *depth, source, rc)


def bindings(gd: pathlib.Path, sha: str, version: str, freeze: str) -> dict:
    """What an authorization of `version` signs, from the release's own objects: action, scope, the RC commit and tree
    (the freeze record cannot redefine them), the artifact sha256 and each evidence file's sha256."""
    blobs = {rel: blob(gd, sha, rel) for rel in (freeze, status_rel(version))}
    rec = json.loads(blobs[freeze])
    rc = rec["rc"]["sha"]
    if not isinstance(rc, str) or not _HEX40.fullmatch(rc) or rev(gd, f"{rc}^{{commit}}") != rc:
        raise ValueError(f"{freeze}: rc.sha {rc!r} is not a commit of this release's history")
    trees = {rel: rev(gd, f"{rc}:{rel}") for rel in SHIPPED}
    if (rec["rc"]["version"], rec["rc"]["shipped_trees"], rec["kernel"]["tree"]) != (version, trees, trees["aisef2"]):
        raise ValueError(f"{freeze}: its version, shipped or kernel trees are not RC {rc}'s own")
    return {"PRODUCTION_PUBLISH": "AUTHORIZED", "VERSION": version, "SCOPE": SCOPE, "RC_COMMIT": rc,
            "RC_TREE": rev(gd, f"{rc}^{{tree}}"), "ARTIFACTS": rec["artifacts"]["sha256"],
            "EVIDENCE": {rel: hashlib.sha256(b).hexdigest() for rel, b in blobs.items()}}


def off_rc(gd: pathlib.Path, sha: str, rc_tree: str, after_rc: tuple[str, ...]) -> list[str]:
    """CX-1: [] iff the release tree is the RC tree entry for entry (mode, type, object), but for the post-RC files."""
    tree = {t: {p: m for m, p in (e.split(b"\t", 1) for e in git(gd, "ls-tree", "-r", "-z", t).split(b"\0") if e)}
            for t in (sha, rc_tree)}
    skip = {p.encode() for p in after_rc}
    moved = sorted(p.decode("utf-8", "replace") for p in tree[sha].keys() | tree[rc_tree].keys()
                   if p not in skip and tree[sha].get(p) != tree[rc_tree].get(p))
    return [f"the release tree is not the signed RC tree {rc_tree}: {moved[:20]} differ"] if moved else []


def audit(gd: pathlib.Path, sha: str, version: str) -> tuple[list[str], list]:
    """Both jobs, stdlib + git: [] iff the ledger head is the owner's AUTHORIZED of exactly what `bindings` derives from
    the same objects, at its own position, the status is ready, pyproject says `version`, and `off_rc` holds."""
    if not _HEX40.fullmatch(sha) or not _STABLE.fullmatch(version):
        raise ValueError(f"release {sha!r} / version {version!r}: not a 40-hex commit id and a stable X.Y.Z")
    entries = json.loads(blob(gd, sha, DECISIONS))["entries"]
    head, out, n = entries[-1], [], len(entries)
    d = head.get("decision")
    if head.get("seq") != n or head.get("subject_to") != {"LEDGER_PREV_STATE": state(entries[:-1])}:
        out.append(f"seq {n} was signed for another position or ledger state (a replay)")
    if head.get("approver") != "human:owner":
        out.append(f"seq {n} is not labelled the owner's ruling (approver {head.get('approver')!r})")
    freeze = [p for p in (d.get("EVIDENCE") if isinstance(d, dict) else None) or {}
              if isinstance(p, str) and freeze_re(version).fullmatch(p)]
    want = bindings(gd, sha, version, freeze[0]) if len(freeze) == 1 else None
    if d != want:
        return out + [f"seq {n} does not authorize exactly this release: it rules {json.dumps(d, sort_keys=True)}, "
                      f"this release needs {json.dumps(want, sort_keys=True)}"], entries
    status = json.loads(blob(gd, sha, status_rel(version)))
    if (status.get("FINAL_RELEASE_READY"), status.get("OPEN_BLOCKERS")) != ("PASS", []):
        out.append(f"{status_rel(version)}: not FINAL_RELEASE_READY PASS with OPEN_BLOCKERS []")
    if tomllib.loads(blob(gd, sha, "pyproject.toml").decode())["project"]["version"] != version:
        out.append(f"pyproject.toml does not say {version}")
    arts = want["ARTIFACTS"]
    if set(arts) != {f"aisef-{version}-py3-none-any.whl", f"aisef-{version}.tar.gz"} or \
            not all(isinstance(h, str) and _HEX64.fullmatch(h) for h in arts.values()):      # CE-2
        out.append(f"the signed artifacts are not exactly the {version} wheel and sdist, each a sha256")
    return out + off_rc(gd, sha, want["RC_TREE"], (*want["EVIDENCE"], DECISIONS)), entries


def unavailable(gd: pathlib.Path, history: bool = False) -> list[str]:
    """H12: [] iff what is judged from this repository is all there. A partial clone leaves objects out on purpose (a
    promisor remote or a filter in its configuration, a promisor pack): refused, whatever it holds. `history` (verify):
    a shallow repository has no complete graph, and EVERY commit, tree and blob reachable from HEAD must be present
    (rev-list names the missing ones; NO_FORGERY: no lazy fetch) and READABLE: git answers `missing` for an object whose
    file is there but damaged (empty, truncated, not zlib) and rev-list does not list it, so `git fsck` reads every
    object. Only then does `<commit>:<path> missing` mean "the path is absent from a present tree": an unavailable
    object is never read as "no authority chain"."""
    keys = {kv.split("\n", 1)[0] for kv in git(gd, "config", "-z", "--list").decode().split("\0")}
    marks = sorted({k for k in keys if k == "extensions.partialclone" or
                    k.startswith("remote.") and k.endswith((".promisor", ".partialclonefilter"))} |
                   {f.name for f in (gd / "objects" / "pack").glob("*.promisor")})
    if marks:
        return [f"the master checkout is a partial clone ({', '.join(marks)}): objects are left out of it, nothing is "
                "judged from it"]
    if not history:
        return []
    if git(gd, "rev-parse", "--is-shallow-repository") != b"false\n":
        return ["the master checkout is shallow: its history cannot be judged"]
    gone = [ln[1:] for ln in git(gd, "rev-list", "--objects", "--missing=print", rev(gd, "HEAD")).decode().splitlines()
            if ln.startswith("?")]
    if gone:
        return [f"the master checkout misses {len(gone)} object(s) of its own history ({gone[0]} ...): an unavailable "
                "object is not an absent one, its history cannot be judged"]
    try:
        git(gd, "fsck", "--no-dangling")
    except subprocess.CalledProcessError as e:
        return [f"the master checkout holds objects git cannot read (git fsck: exit {e.returncode}): an unreadable "
                "object is not an absent one, its history cannot be judged"]
    return []


def authority(root: pathlib.Path, sha: str, entries: list) -> tuple[list[str], list]:
    """Both jobs, stdlib + git: the owner's statements as THIS master checkout's head holds them (never the release's):
    [] iff epochs count 1..n each naming the previous statement's digest from the pinned GENESIS, the controller
    workflow is the reviewed bytes (WORKFLOW_SHA256), CODEOWNERS gives every path to the owner, the key file is the key
    set the latest statement names, and the latest AUTHORIZES exactly this release (commit, ledger state, decision).
    History: `history_problems` (verify). Signatures: `verify`."""
    gd = root / ".git"
    chain = json.loads(blob(gd, "HEAD", CHAIN_REL))["statements"]     # an unavailable blob raises: fail closed (H12)
    out = unavailable(gd) + [
        f"statement {i + 1} is not epoch {i + 1} naming the previous statement's digest (rewritten)"
        for i, s in enumerate(chain) if [type(s["epoch"]), s["epoch"], s["prev"]] != [int, i + 1, digest(chain[i - 1])
                                                                                   if i else "0" * 64]]
    if not pinned(chain):
        out.append("statement 1 is not the genesis this controller pins (GENESIS): a foreign or replaced trust root")
    if hashlib.sha256(blob(gd, "HEAD", WORKFLOW)).hexdigest() != WORKFLOW_SHA256:
        out.append(f"{WORKFLOW} at master's head is not the reviewed workflow (WORKFLOW_SHA256)")
    if [ln.strip() for ln in blob(gd, "HEAD", OWNERS).decode().splitlines() if ln.strip()[:1] not in ("", "#")] != \
            [f"* @{REPOSITORY.split('/')[0]}"]:
        out.append(f"{OWNERS} at master's head does not give every path, the trust root included, to the owner alone")
    last = chain[-1]
    if json.loads(blob(gd, "HEAD", KEYS_REL))["keys"] != last["keys"]:
        out.append(f"{KEYS_REL} is not the key set the owner's latest signed statement names")
    bound = {"release": sha, "ledger_state": state(entries), "decision": entries[-1].get("decision")}
    if last["decision"].get("PRODUCTION_PUBLISH") != "AUTHORIZED" or {k: last.get(k) for k in bound} != bound:
        out.append("the release's ledger is not the one the owner's anchor names now (the latest signed statement on "
                   "master: revoked, moved, another)")
    return out, chain


def history_problems(gd: pathlib.Path) -> list[str]:
    """verify only, over the COMPLETE commit graph (no path filter, no history simplification; NO_FORGERY: no replace
    object, graft or commit-graph file): for EVERY commit reachable from master's head and EVERY parent edge, a parent
    whose statements start with GENESIS must hold a prefix of the child's statements. So no merge (any parent of a
    two-parent or octopus merge, -s ours), rollback, deletion or replaced genesis drops a statement (a HOLD) once on
    master; statements without GENESIS never grant. A shallow or partial checkout, or one that misses any object of
    this graph, has no such graph: refused (`unavailable`), so a `missing` below is a path absent from a present tree."""
    if bad := unavailable(gd, history=True):
        return bad
    edges = [ln.split() for ln in git(gd, "rev-list", "--parents", rev(gd, "HEAD")).decode().splitlines()]
    found = git(gd, "cat-file", "--batch-check=%(objectname) %(objecttype)",
                data="".join(f"{c}:{CHAIN_REL}\n" for c, *_ in edges).encode()).decode().splitlines()
    parsed, chains = {}, {}
    for (c, *_), line in zip(edges, found, strict=True):
        oid, kind = line.rsplit(" ", 1)
        if kind == "blob" and oid not in parsed:
            raw = git(gd, "cat-file", "blob", oid)      # a blob that cannot be read raises: fail closed (H12)
            try:
                parsed[oid] = json.loads(raw)["statements"]
            except (ValueError, KeyError, TypeError):
                parsed[oid] = None      # not statements: never the owner's, and no parent's statements survive in it
        chains[c] = parsed.get(oid) if kind == "blob" else None
    return [f"master once held owner statements this chain does not extend: a rollback or a rewrite (commit {c} drops "
            f"or rewrites what its parent {p} holds)" for c, *ps in edges for p in ps
            if pinned(chains[p]) and (chains[c] if isinstance(chains[c], list) else [])[:len(chains[p])] != chains[p]][:5]


def verify_problems(version: str, sha: str, gd: pathlib.Path, run: dict, root: pathlib.Path) -> tuple[list[str], str]:
    """Unprivileged: `audit`, `authority`, `history_problems`, then Ed25519: each statement by a key the previous one
    names (the first by one of its own), the ledger head by a key the latest names; the build run (informative).
    Returns its verdict, the `binding` publish recomputes."""
    out, entries = audit(gd, sha, version)
    bad, chain = authority(root, sha, entries)
    bad += history_problems(root / ".git")

    def signed(keys: list, sig: dict, msg: bytes) -> bool:
        ks = {fingerprint(k): k for k in keys}
        return sig.get("key") in ks and verify(ks[sig["key"]], msg, sig.get("sig"))

    head = entries[-1]
    if not signed(chain[-1]["keys"], head.get("signature") or {}, DOMAIN + canonical(head)):
        out.append(f"seq {len(entries)} is not signed by a trusted owner key: it never authorizes")
    out += bad + [f"statement {i + 1} is not signed by a key the owner trusted at its epoch" for i, s in enumerate(chain)
                  if not signed((chain[i - 1] if i else s)["keys"], s.get("signature") or {}, message(s))]
    got = {k: run.get(k) for k in ("head_sha", *BUILD)}
    if got != {"head_sha": sha, **BUILD}:   # provenance, informative: release.yml is the tag's own code
        out.append(f"build run {run.get('unreadable') or got} is not release.yml's successful tag push of {sha}")
    d = head.get("decision")
    arts = d.get("ARTIFACTS") if isinstance(d, dict) else None
    return out, binding(rev(root / ".git", "HEAD"), sha, entries, chain[-1], arts)


def publish_problems(version: str, sha: str, gd: pathlib.Path, dist: pathlib.Path, verified: str,
                     root: pathlib.Path) -> list[str]:
    """The OIDC job's last step before the upload, every attempt and re-run (after `revision_problems`): [] iff
    `authority` and `audit` pass, the ledger head's signer is a key the latest statement names, `dist` is exactly the
    signed regular files, and `verified` is verify's verdict (signatures, the whole history) for exactly the `binding`
    this job recomputes from its own one-commit checkout of master's head, the release objects and `dist`."""
    try:
        if not _HEX40.fullmatch(sha):
            raise ValueError(f"release {sha!r} is not a 40-hex commit id")
        entries = json.loads(blob(gd, sha, DECISIONS))["entries"]
        out, chain = authority(root, sha, entries)
        trusted = {hashlib.sha256(bytes.fromhex(k)).hexdigest() for k in chain[-1]["keys"] if _HEX64.fullmatch(k)}
        if (entries[-1].get("signature") or {}).get("key") not in trusted:
            out.append(f"seq {len(entries)} is not signed by a key the owner trusts now (revoked)")
        try:
            out += audit(gd, sha, version)[0]
        except Exception as e:
            out.append(f"the release's objects cannot be audited ({type(e).__name__}: {e}) — fail closed")
        if out:
            return out
        have = {e.name: e.is_file(follow_symlinks=False) and hashlib.sha256(pathlib.Path(e.path).read_bytes()).hexdigest()
                for e in os.scandir(dist)}
        if have != entries[-1]["decision"]["ARTIFACTS"] or not all(have.values()):     # CE-2: non-regular = refused
            out.append(f"{dist} is not exactly the signed artifacts: have {have}")
        if verified != binding(rev(root / ".git", "HEAD"), sha, entries, chain[-1], have):
            out.append(f"verify's Ed25519 verdict {verified!r} is not for this master head, commit, ledger state, "
                       "statement and artifact set")
        return out
    except Exception as e:      # any failure to establish the owner's authority NOW
        return [f"the owner's authority cannot be established at publication ({type(e).__name__}: {e}) — fail closed"]


def revision_problems(env, head: str, root: pathlib.Path) -> list[str]:
    """Both jobs: this run is THE controller (repository name and id, workflow ref, branch master, a dispatch) at
    master's head NOW (`head`, read fresh), and its own checkout is that commit: another ref, a tag named master, another
    repository or workflow, or any run, re-run or retry after master moved (a HOLD, a revocation) is refused."""
    want = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": BRANCH, "GITHUB_REPOSITORY": REPOSITORY,
            "GITHUB_REPOSITORY_ID": REPOSITORY_ID, "GITHUB_WORKFLOW_REF": WORKFLOW_REF, "GITHUB_SHA": head}
    out = [f"{k} is {env.get(k)!r}, not {v!r}" for k, v in want.items() if env.get(k) != v]
    if rev(root / ".git", "HEAD") != head:
        out.append(f"the controller's checkout is not master's head {head} now (stale)")
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):      # a redirect is an error: the token never travels to another location
        return None


def get(url: str, token: str) -> dict:
    if not token:
        raise ValueError(f"no token to read {url}")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
                                               "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=30) as r:
        if r.status != 200:
            raise ValueError(f"{url}: HTTP {r.status}")
        return json.loads(r.read())


def master_now(token: str) -> tuple[str, list[str]]:
    """Fresh reads (GITHUB_TOKEN; contents and metadata read): master's head commit, and the EFFECTIVE protection of
    master's trust root from its active ruleset rules (N16): deletion and force push blocked, one pull_request rule with
    >= 1 approval, code-owner review, stale approvals dismissed and the last push approved; each ruleset of them read
    for the bypass this token can see. That read is REFUSAL-ONLY: GitHub shows a ruleset's bypass list only to its
    administrators, so "the bypass list is [] or exactly BYPASS_OK" is an owner prerequisite enforced outside this run;
    each run records that on stderr (NOTE) when the list is not visible. Anything but a 200 of that shape raises."""
    ref = get(f"{API}/repos/{REPOSITORY}/git/ref/heads/master", token)
    if ref.get("ref") != BRANCH or ref["object"].get("type") != "commit" or not _HEX40.fullmatch(ref["object"]["sha"]):
        raise ValueError(f"not master's head: {ref}")
    rules = get(f"{API}/repos/{REPOSITORY}/rules/branches/master?per_page=100", token)
    if not isinstance(rules, list) or not all(isinstance(r, dict) and type(r.get("ruleset_id")) is int for r in rules):
        raise ValueError(f"master's rules are not a list of ruleset rules: {rules}")
    out = [f"master has no active {k} rule" for k in ("deletion", "non_fast_forward", "pull_request")
           if k not in {r.get("type") for r in rules}]
    if not any(r.get("type") == "pull_request" and isinstance(p := r.get("parameters"), dict) and
               type(p.get("required_approving_review_count")) is int and p["required_approving_review_count"] >= 1 and
               all(p.get(k) is v for k, v in PULL_REQUEST.items()) for r in rules):
        out.append("master's pull requests do not require, in one rule, an approval, code-owner review, stale-approval "
                   "dismissal and approval of the last push")
    for rid in sorted({r["ruleset_id"] for r in rules}):
        rs = get(f"{API}/repos/{REPOSITORY}/rulesets/{rid}", token)
        if rs.get("current_user_can_bypass", "never") != "never" or rs.get("bypass_actors", []) not in ([], BYPASS_OK):
            out.append(f"ruleset {rid} can be bypassed: this token {rs.get('current_user_can_bypass')!r}, actors "
                       f"{rs.get('bypass_actors')}")
        if "bypass_actors" not in rs:
            print(f"NOTE  ruleset {rid}: its bypass list is not visible to this token; that nobody but the owner can "
                  "bypass it is a prerequisite enforced outside this run", file=sys.stderr)
    return ref["object"]["sha"], out


def draft(version: str, sha: str, gd: pathlib.Path, root: pathlib.Path) -> dict:
    """Owner tooling: for `sha`'s newest RC, the ledger entry to sign (DOMAIN + `canonical`) and the statement
    to sign (`message`) that authorizes `sha` as it is; a ledger that does not extend the ledger the owner's latest
    statement on master (`root`) names is refused (A39)."""
    entries = json.loads(blob(gd, sha, DECISIONS))["entries"]
    if bad := unavailable(root / ".git"):
        raise ValueError(bad[0])
    # H12: "no statement yet" (the owner's first one names its own keys) only when ls-tree, which reads HEAD's trees,
    # does not list the path; an unavailable tree fails ls-tree and an unavailable blob fails `blob`: both raise
    held = git(root / ".git", "ls-tree", "HEAD", "--", CHAIN_REL)
    chain = json.loads(blob(root / ".git", "HEAD", CHAIN_REL))["statements"] if held else []
    named = chain[-1].get("ledger_state") if chain else None
    if named and not any(state(entries[:n]) == named for n in range(len(entries) + 1)):
        raise ValueError(f"the release's ledger does not extend the ledger the owner's latest statement names {named}")
    names = git(gd, "ls-tree", "--name-only", sha, f"{RELEASE_DIR}/").decode().splitlines()
    rcs = sorted((int(m.group(1)), n) for n in names if (m := freeze_re(version).fullmatch(n)))
    return {"next_entry_to_sign": {"seq": len(entries) + 1, "id": "<id>", "approver": "human:owner",
                                   "decision": bindings(gd, sha, version, rcs[-1][1]),
                                   "subject_to": {"LEDGER_PREV_STATE": state(entries)}, "cost": "<cost>"},
            "statement_to_sign": {"epoch": len(chain) + 1, "prev": digest(chain[-1]) if chain else "0" * 64,
                                  "keys": chain[-1]["keys"] if chain else ["<owner Ed25519 public key, 64 hex>"],
                                  "decision": entries[-1].get("decision"), "release": sha, "ledger_state": state(entries)}}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd, args, env = (argv or [""])[0], argv[1:], os.environ
    verified, found = "", []
    try:
        if cmd == "fetch" and args[2:] in ([], ["--shallow"]) and len(args) >= 2:
            fetch(args[0], pathlib.Path(args[1]), f"https://github.com/{REPOSITORY}", shallow=len(args) == 3)
        elif (cmd, len(args)) in (("verify", 4), ("publish", 5)):
            try:
                head, found = master_now(env.get("GITHUB_TOKEN", ""))
                found += revision_problems(env, head, ROOT)
            except Exception as e:      # no fresh head: refused; every other check still runs
                found = [f"master's head or rules are unreadable now ({type(e).__name__}: {e}) — fail closed"]
            if cmd == "verify":
                if not _RUN.fullmatch(args[3]):
                    raise ValueError(f"build run id {args[3]!r} is not one canonical decimal id")
                try:
                    run = get(f"{API}/repos/{REPOSITORY}/actions/runs/{args[3]}", env.get("GITHUB_TOKEN", ""))
                except Exception as e:      # the run check fails below; every other check still runs
                    run = {"unreadable": f"{type(e).__name__}: {e}"}
                more, verified = verify_problems(args[0], args[1], pathlib.Path(args[2]), run, ROOT)
                found += more
            else:
                if set(os.listdir()) != {"trusted", args[2], args[3]}:      # R-CWD: nothing else where pypa's python runs
                    found.append(f"the workspace holds {sorted(os.listdir())}, not exactly trusted, {args[2]}, {args[3]}")
                found += publish_problems(args[0], args[1], pathlib.Path(args[2]), pathlib.Path(args[3]), args[4], ROOT)
        elif cmd == "draft" and len(args) == 3:
            print(json.dumps(draft(*args[:2], pathlib.Path(args[2]), ROOT), indent=1, ensure_ascii=False))
            return 0
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except Exception as e:
        found = [f"{type(e).__name__}: {e} — fail closed"]
    for p in found:
        print(f"FAIL  {p}", file=sys.stderr)
    print(f"publish controller {cmd}: " + ("FAIL — do not publish" if found else "PASS"), file=sys.stderr)
    if verified and not found:
        print(f"verified={verified}")
    return 1 if found else 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):    # the same bytes on any console code page (cp1252 wrote U+2014 as 0x97)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
