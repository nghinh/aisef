"""Trusted publish controller (owner ruling "TRUSTED PUBLISH BOUNDARY CORRECTION", 2026-12-01): the security proof of
validation/publish_controller.py and .github/workflows/publish-controller.yml with synthetic workflows, throwaway git
repositories and test artifacts. No OIDC token, no upload, no network: the REST API is a 127.0.0.1 stand-in, and the
command's own outbound path is pointed at a refused 127.0.0.1 proxy.

(a) WorkflowPolicy: a static checker over every workflow (the real ones and hostile variants): only the controller holds
    id-token or an environment, it triggers on workflow_dispatch only, its privileged job checks out only its own
    revision, runs no file of the release, uses SHA-pinned actions and no reusable workflow, minimal permissions.
(b) TrustRules: the documented GitHub/PyPI rules (DOC-FACTS ids, each with its URL) as data, evaluated over the
    attacks on the publishing identity; misconfigurations are shown to be caught by release_governance.problems.
(c) Real execution of the verifier over fetched objects: CX-3 (in subprocesses, `-I -S` / `-I`, hostile files in the
    release tree, the cwd and PYTHONPATH), CX-1, CX-2, artifact substitution, the 26 prior forgery attacks, A21, A22,
    A39-A45, G01, rollback/replay, replace/grafts/commit-graph; positives (authorized; HOLD then a signed lift).
Keys are throwaway TEST keys, generated with `cryptography` directly and held in memory only. Without that package
the module fails to import: its cases FAIL, they never skip (tests.yml installs it).
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import http.server
import io
import json
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402

from validation import publish_controller as M  # noqa: E402
from validation import v2_release_gate as GATE  # noqa: E402
from validation.qualification import release_governance as G  # noqa: E402
from validation.qualification import release_rc  # noqa: E402


class _TestKey:
    """A throwaway TEST Ed25519 key: it lives in this process only and is never written anywhere."""

    def __init__(self):
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.pubkey_hex = self.key.public_key().public_bytes_raw().hex()


class sign:
    """The signing side of the tests, `cryptography` directly (the controller only ever verifies), under the names the
    v2.3 line's aisef2/journal/sign.py gives them, so every case below reads the same on both lines."""

    FORMAT_ID = "aisef-v2-seal/1"       # the v2.3 evidence-seal domain: a signature made for another purpose
    generate = _TestKey
    fingerprint = staticmethod(M.fingerprint)

    @staticmethod
    def sign(keypair: _TestKey, message: bytes) -> str:
        return keypair.key.sign(message).hex()


class ledger_digest:
    """validation/v23/ledger_digest.py's two names (v2.3 line) over the controller's own lifted `canonical`."""

    canonical = staticmethod(M.canonical)

    @staticmethod
    def digest(entry: dict) -> str:
        return hashlib.sha256(M.canonical(entry)).hexdigest()


# -- the workflow readers of the v2.3 line's tests/v23/test_v23_release_governance.py, copied unchanged: the workflows
#    are read as text (no YAML dependency in CI), comment lines dropped: an explanation is not a configuration
def code(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def jobs(text: str) -> dict[str, str]:
    """Job name -> its block (a job is a key indented two spaces under `jobs:`), comment lines dropped."""
    body = code(text).split("\njobs:", 1)[-1]
    marks = [(m.group(1), m.start()) for m in re.finditer(r"(?m)^  ([A-Za-z_][\w-]*):[ \t]*$", body)]
    return {n: body[at:(marks[i + 1][1] if i + 1 < len(marks) else len(body))] for i, (n, at) in enumerate(marks)}


def needs(block: str) -> list[str]:
    m = re.search(r"(?m)^    needs:[ \t]*(.*)$", block)
    if m is None:
        return []
    v = m.group(1).strip()
    if v:
        return [x.strip().strip("'\"") for x in v.strip("[]").split(",") if x.strip()]
    listed = []
    for ln in block[m.end():].split("\n")[1:]:
        item = re.match(r"      - +['\"]?([\w-]+)", ln)
        if item is None:
            break
        listed.append(item.group(1))
    return listed


def runs(block: str) -> list[str]:
    """Every command line of every `run:` of a job (a block scalar's body, or the one-line value)."""
    lines, out = block.split("\n"), []
    for i, ln in enumerate(lines):
        m = re.match(r"( *)(?:- +)?run: *(.*)$", ln)
        if m is None:
            continue
        if m.group(2)[:1] not in ("|", ">"):
            out.append(m.group(2))
            continue
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= len(m.group(1)):
                break
            if nxt.strip():
                out.append(nxt.strip())
    return out


def steps(block: str) -> list[str]:
    """Each step of a job as its text: what follows one `- ` at the steps' indentation, up to the next."""
    m = re.search(r"(?m)^    steps:\n", block)
    return [] if m is None else ["- " + s for s in re.split(r"(?m)^      - ", block[m.end():])[1:]]


def environments(block: str) -> list[str]:
    """Every deployment environment a job declares: `environment: X`, or `environment:` over one `name: X` line."""
    out = []
    for m in re.finditer(r"(?m)^    environment:[ \t]*(.*)$", block):
        value = m.group(1).strip()
        if not value:
            names = re.findall(r"(?m)^      name:[ \t]*(.*)$", re.match(r"(?:\n      .*)*", block[m.end():]).group(0))
            value = names[0].strip() if len(names) == 1 else ""
        out.append(value.strip("'\""))
    return out


CTRL = ROOT / "validation" / "publish_controller.py"
WF = ROOT / ".github" / "workflows"
CONTROLLER = "publish-controller.yml"
V = "2.3.0"
FREEZE = f"{M.RELEASE_DIR}/V{V}-RC1-FREEZE.json"
STATUS = M.status_rel(V)
L = M.DECISIONS
HISTORY = json.loads((ROOT / L).read_text(encoding="utf-8"))     # the real ledger, read only: its unsigned entries
READY = {"FINAL_RELEASE_READY": "PASS", "OPEN_BLOCKERS": []}
WHEEL, SDIST = f"aisef-{V}-py3-none-any.whl", f"aisef-{V}.tar.gz"


def git(root: pathlib.Path, *args: str) -> str:
    """Plain git, as the owner or an attacker runs it on the repository GitHub holds."""
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                          capture_output=True, check=True, text=True, encoding="utf-8").stdout.strip()


def tmp(case: unittest.TestCase, prefix: str) -> pathlib.Path:
    return pathlib.Path(case.enterContext(tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)))


def workflows() -> dict[str, str]:
    return {f.name: f.read_text(encoding="utf-8") for f in sorted(WF.glob("*.yml"))}


# ============================================================================== (a) static workflow policy
PUBLISH = re.compile(r"id-token|pypi-publish|twine +upload|^\s*environment\s*:", re.M)
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")
#: every command line the controller may run, per job: the trusted checkout's own files, `python3 -I` (and `-S` where
#: id-token is held), the release only as the argument `rel.git` (objects, never a path that is executed)
RUNS = {
    "verify": ['python3 -I trusted/validation/publish_controller.py fetch "$SHA" rel.git',
               "python3 -I trusted/validation/qualification/release_governance.py",
               "python3 -m venv venv && venv/bin/pip install --no-deps --require-hashes -r "
               "trusted/validation/publish_controller.requirements.txt",
               'venv/bin/python -I trusted/validation/publish_controller.py verify "$VERSION" "$SHA" rel.git "$RUN" '
               '>> "$GITHUB_OUTPUT"'],
    "publish": ['python3 -I -S trusted/validation/publish_controller.py fetch "$SHA" rel.git --shallow',
                'python3 -I -S trusted/validation/publish_controller.py publish "$VERSION" "$SHA" rel.git dist "$VERIFIED"'],
}
PERMISSIONS = {"verify": ["actions: read", "contents: read"],
               "publish": ["actions: read", "contents: read", "id-token: write"]}
#: (ATTACK CE-5) every key the controller may spell, quoted, flow-mapped or not: no shell, defaults, environment variable,
#: deployment flag, condition, container; and each job's actions, exactly (no extra download into the workspace, R-CWD)
KEYS_OK = {"name", "run-name", "on", "workflow_dispatch", "inputs", "version", "release_sha", "build_run_id", "description",
           "required", "type", "permissions", "concurrency", "group", "cancel-in-progress", "jobs", "verify", "publish",
           "runs-on", "contents", "actions", "id-token", "outputs", "verified", "steps", "uses", "with", "path",
           "persist-credentials", "fetch-depth", "fetch-tags", "run", "env", "SHA", "VERSION", "RUN", "VERIFIED", "GITHUB_TOKEN", "id",
           "needs", "environment", "url", "run-id", "github-token", "packages-dir"}
CHECKOUT = ("- uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2\n        with:\n"
            "          path: trusted\n          persist-credentials: false\n          fetch-depth: ")
#: verify: master's whole history (its commit graph is judged there, no OIDC); publish: the one commit GITHUB_SHA by SHA,
#: no tag (actions/checkout@11bd7190 src/ref-helper.ts getRefSpec: `+<sha>:refs/remotes/origin/master`, `--no-tags
#: --depth=1`; fetch-depth 0 would fetch every writer-pushed branch and tag, getRefSpecForAllHistory)
USES = {"verify": [CHECKOUT + "0"],
        "publish": [CHECKOUT + "1\n          fetch-tags: false", "- uses: actions/download-artifact@fa0a91b85d4f404e444e00e005971372dc801d16  # v4.1.8\n"
                    "        with:\n          name: dist\n          path: dist\n          run-id: ${{ inputs.build_run_id }}\n"
                    "          github-token: ${{ github.token }}",
                    "- uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086  # v1.14.3\n"
                    "        with:\n          packages-dir: dist"]}


#: (N17, F1) the controller's YAML subset, checked BEFORE any rule so the rules read what GitHub reads: only LF and
#: printable ASCII (every other character is a refusal: a YAML 1.1 line break such as NEL, LS or PS, a control
#: character, a BOM or a look-alike letter would let two readers see two documents); every line a comment, `key:`,
#: `key: plain value` or `- key: ...` at an even indent; no anchor, alias, tag, flow collection (but the one
#: `permissions: {}`), quoted or explicit key, quoted value, block scalar, directive, second document or duplicate key;
#: an expression only `${{ a.b }}`. Semantics are pinned at run time anyway: the controller refuses any other byte of
#: the file (M.WORKFLOW_SHA256).
EXPR = re.compile(r"\$\{\{ [a-z_]+(?:\.[a-z_]+)+ \}\}")
LINE = re.compile(r"(?P<ind>(?:  )*)(?P<item>- )?(?P<key>[A-Za-z][\w-]*):"
                  r"(?: (?P<val>[^\s&*!|>{}\[\]'\"@`%?#,-](?:[^{}\[\]#]*[^\s{}\[\]#])?))?(?:  # .*)?")


def subset_problems(text: str) -> list[str]:
    if bad := sorted({f"U+{ord(c):04X}" for c in re.findall(r"[^\n\x20-\x7e]", text)}):      # F1, before anything else
        return [f"{', '.join(bad)}: only LF and printable ASCII are in the strict YAML subset (no tab, CR, VT, FF, NEL, "
                "LS, PS, other C0/C1 control character, BOM or non-ASCII character)"]
    out, seen = [], {}
    for n, ln in enumerate(text.split("\n"), 1):
        if not ln.strip() or re.fullmatch(r" *#( .*)?", ln):
            continue
        m = LINE.fullmatch("permissions:" if ln == "permissions: {}" else EXPR.sub("E", ln))
        if m is None or ": " in (m["val"] or ""):
            out.append(f"line {n} is outside the strict YAML subset: {ln!r}")
            continue
        level = len(m["ind"]) + len(m["item"] or "")
        seen = {k: v for k, v in seen.items() if k < level or (k == level and not m["item"])}
        if m["key"] in seen.setdefault(level, set()):
            out.append(f"line {n}: duplicate key {m['key']!r}")
        seen[level].add(m["key"])
    return out


def permissions(block: str) -> list[str] | None:
    m = re.search(r"(?m)^    permissions:\n((?:      .*\n)+)", block)
    return None if m is None else sorted(ln.split("#")[0].strip() for ln in m.group(1).splitlines())


def policy_problems(wfs: dict[str, str]) -> list[str]:
    """[] iff only publish-controller.yml can publish and it keeps the trusted boundary (module docstring (a))."""
    out = []
    for name, text in sorted(wfs.items()):
        if name != CONTROLLER and (PUBLISH.search(code(text)) or re.search(r"(?:write|read)-all", code(text))):
            out.append(f"{name}: a publish capability (id-token, an environment or an upload) outside {CONTROLLER}")
    if CONTROLLER not in wfs:
        return out + [f"{CONTROLLER} is missing"]
    if lint := subset_problems(wfs[CONTROLLER]):
        return out + lint
    text = code(wfs[CONTROLLER])
    on = text.split("\non:", 1)[1].split("\npermissions:", 1)[0]
    triggers = re.findall(r"(?m)^  ([\w-]+):", on)
    if triggers != ["workflow_dispatch"]:
        out.append(f"triggers {triggers}: workflow_dispatch only")
    if not re.search(r"(?m)^permissions: \{\}$", text) or PUBLISH.search(text.split("\njobs:", 1)[0]):
        out.append("workflow-level permissions are not {}")
    keys = set(re.findall(r"(?m)(?:^ *(?:- +)?|[{,] *)([^\s:{},]+):(?: |$)", re.sub(r"\$\{\{.*?\}\}", "", text)))
    if keys - KEYS_OK or re.search(r"(?m)^\s*[?:]|[:-]\s+[&*!]\w", text):
        out.append(f"keys {sorted(keys - KEYS_OK)} or an explicit key, anchor, alias or tag: not the controller's own")
    if re.search(r"\b(?:vars|secrets)\.", text):
        out.append("a variable or secret in the controller: never a trust input (G14)")
    js = jobs(wfs[CONTROLLER])
    if sorted(js) != ["publish", "verify"]:
        out.append(f"jobs {sorted(js)}: exactly verify and publish")
    for j, b in js.items():
        if re.search(r"(?m)^    (uses|container|services):", b):
            out.append(f"{j}: a reusable workflow, container or service (P5/A1/A2)")
        if re.search(r"(?m)^ *(?:- +)?(if|continue-on-error):", b):
            out.append(f"{j}: a condition can skip a step or swallow its failure")
        out += [f"{j}: action {u} is not pinned to a commit SHA" for u in re.findall(r"(?m)^ *(?:- +)?uses:\s*(\S+)", b)
                if not PINNED.fullmatch(u)]
        for s in steps(b):
            if "actions/checkout@" in s and (re.search(r"(?m)^\s+(ref|repository):", s) or "persist-credentials: false" not in s):
                out.append(f"{j}: a checkout of something else than its own revision, or keeping the token")
        if [s.strip() for s in steps(b) if s.startswith("- uses:")] != USES.get(j):
            out.append(f"{j}: its actions are not exactly {USES.get(j)}")
        if runs(b) != RUNS.get(j):
            out.append(f"{j}: runs {runs(b)}, not exactly the trusted commands")
        if permissions(b) != PERMISSIONS.get(j):
            out.append(f"{j}: permissions {permissions(b)}, not {PERMISSIONS.get(j)}")
        if re.search(r"(?m)^    runs-on: ubuntu-[\d.]+$", b) is None:
            out.append(f"{j}: not a GitHub-hosted Ubuntu runner")
    pub, ver = js.get("publish", ""), js.get("verify", "")
    if environments(pub) != [G.ENV] or environments(ver) or needs(pub) != ["verify"]:
        out.append("publish must deploy to exactly pypi and need verify; verify has no environment")
    st = steps(pub)
    if not st or not re.match(r"- uses: pypa/gh-action-pypi-publish@", st[-1]) or len(st) < 2 or \
            "publish_controller.py publish" not in st[-2]:
        out.append("publish: the upload is not the last step, right after the controller's check")
    for b in (pub, ver):
        if "${{" in "\n".join(runs(b)) or "secrets." in ver:
            out.append("an expression inside a command line, or a secret in verify")
    return out


class WorkflowPolicy(unittest.TestCase):
    C = workflows()[CONTROLLER]
    R = workflows()["release.yml"]
    HOSTILE = {   # name: (file, text in it, replacement)
        "release.yml regains a publish job": ("release.yml", "\n  v2-gate:\n", "\n  publish:\n    runs-on: ubuntu-latest\n"
                                              "    environment: pypi\n    permissions:\n      id-token: write\n    steps:\n"
                                              "      - uses: pypa/gh-action-pypi-publish@release/v1\n\n  v2-gate:\n"),
        "release.yml requests id-token only": ("release.yml", "permissions:\n  contents: read\n",
                                               "permissions:\n  contents: read\n  id-token: write\n"),
        "staging deploys to pypi": ("staging.yml", "permissions:\n  contents: read\n", "permissions:\n  contents: read\n"
                                    "jobs:\n  x:\n    environment: pypi\n"),
        "controller on a tag push": (CONTROLLER, "on:\n  workflow_dispatch:\n", "on:\n  push:\n    tags: [v*]\n  workflow_dispatch:\n"),
        "controller callable": (CONTROLLER, "on:\n  workflow_dispatch:\n", "on:\n  workflow_call:\n  workflow_dispatch:\n"),
        "controller pull_request_target": (CONTROLLER, "on:\n  workflow_dispatch:\n",
                                           "on:\n  pull_request_target:\n  workflow_dispatch:\n"),
        "workflow-level id-token": (CONTROLLER, "permissions: {}\n", "permissions:\n  id-token: write\n"),
        "verify holds id-token": (CONTROLLER, "      actions: read\n    outputs:", "      actions: read\n      id-token: write\n"
                                  "    outputs:"),
        "publish checks out the release": (CONTROLLER, "          fetch-tags: false\n", "          fetch-tags: false\n"
                                           "          ref: ${{ inputs.release_sha }}\n"),
        "publish keeps the token in .git": (CONTROLLER, "          persist-credentials: false\n          fetch-depth: 1\n",
                                            "          fetch-depth: 1\n"),
        "verify reads a shallow master (no history to judge)": (CONTROLLER, "          fetch-depth: 0\n", ""),
        # CX-R4 / owner requirement 3: the OIDC job fetches one master commit and two release commits, by SHA, no tag
        "publish fetches every branch and tag (fetch-depth 0)": (CONTROLLER, "          fetch-depth: 1\n",
                                                                 "          fetch-depth: 0\n"),
        "publish fetches tags": (CONTROLLER, "          fetch-tags: false\n", "          fetch-tags: true\n"),
        "publish fetches the release's whole history": (CONTROLLER, ' rel.git --shallow\n', ' rel.git\n'),
        "publish checkout with a filter": (CONTROLLER, "          fetch-tags: false\n", "          fetch-tags: false\n"
                                           "          filter: tree:0\n"),
        "a release file executed": (CONTROLLER, "      - uses: pypa/", "      - run: python3 rel/validation/qualification/"
                                    "release_rc.py --verify-dist dist\n      - uses: pypa/"),
        "pip in the OIDC job": (CONTROLLER, "          github-token: ${{ github.token }}\n", "          github-token: ${{ github"
                                ".token }}\n      - run: pip install twine\n"),
        "the check without -S": (CONTROLLER, "run: python3 -I -S trusted/validation/publish_controller.py publish",
                                 "run: python3 -I trusted/validation/publish_controller.py publish"),
        "the check with -P only": (CONTROLLER, "run: python3 -I -S trusted/validation/publish_controller.py publish",
                                   "run: python3 -P trusted/validation/publish_controller.py publish"),
        "upload at a mutable ref": (CONTROLLER, "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086",
                                    "pypa/gh-action-pypi-publish@release/v1"),
        "a step between check and upload": (CONTROLLER, "      - uses: pypa/", "      - uses: actions/upload-artifact@"
                                            + "0" * 40 + "\n      - uses: pypa/"),
        "a reusable workflow job": (CONTROLLER, "\n  publish:\n", "\n  other:\n    uses: ./.github/workflows/x.yml\n\n  publish:\n"),
        "publish if always": (CONTROLLER, "  publish:\n    needs: verify\n", "  publish:\n    if: always()\n    needs: verify\n"),
        "publish without verify": (CONTROLLER, "    needs: verify\n", ""),
        "publish loses pypi": (CONTROLLER, "      name: pypi\n", "      name: pypi-fast\n"),
        "publish in a container": (CONTROLLER, "  publish:\n    needs: verify\n", "  publish:\n    container: ubuntu\n    needs: verify\n"),
        "a wider token": (CONTROLLER, "      id-token: write\n", "      id-token: write\n      contents: write\n"),
        "an input interpolated into a command": (CONTROLLER, 'fetch "$SHA" rel.git\n        env:\n          SHA: ${{ inputs.release_sha }}\n'
                                                 "      - name: the pypi", 'fetch ${{ inputs.release_sha }} rel.git\n        env:\n'
                                                 "          SHA: ${{ inputs.release_sha }}\n      - name: the pypi"),
        "a secret given to verify": (CONTROLLER, "          RUN: ${{ inputs.build_run_id }}\n",
                                     "          RUN: ${{ inputs.build_run_id }}\n          T: ${{ secrets.T }}\n"),
        "a variable as a trust input (G14)": (CONTROLLER, "          GITHUB_TOKEN: ${{ github.token }}\n      - uses: pypa/",
                                              "          GITHUB_TOKEN: ${{ github.token }}\n          AISEF_OWNER_KEYS: ${{ "
                                              "vars.AISEF_OWNER_KEYS }}\n      - uses: pypa/"),
        # ATTACK CE-5: the ten variants that passed tpc v1's checker
        "a quoted continue-on-error on the check": (CONTROLLER, "      - name: the owner's authority holds now",
                                                    '      - "continue-on-error": true\n        name: the owner\'s authority holds now'),
        "a quoted if on the upload": (CONTROLLER, "      - uses: pypa/", "      - 'if': always()\n        uses: pypa/"),
        "a quoted push trigger": (CONTROLLER, "on:\n  workflow_dispatch:\n", 'on:\n  "push":\n  workflow_dispatch:\n'),
        "a quoted container": (CONTROLLER, "  publish:\n    needs: verify\n", '  publish:\n    "container": ubuntu\n    needs: verify\n'),
        "a custom shell on the check": (CONTROLLER, "run: python3 -I -S trusted/validation/publish_controller.py publish",
                                        'shell: "true {0}"\n        run: python3 -I -S trusted/validation/publish_controller.py publish'),
        "a default shell": (CONTROLLER, "permissions: {}\n", 'defaults:\n  run:\n    shell: "true {0}"\npermissions: {}\n'),
        "an explicit-key default shell": (CONTROLLER, "permissions: {}\n", '? defaults\n: {run: {shell: "true {0}"}}\npermissions: {}\n'),
        "an extra download into the workspace before the check": (
            CONTROLLER, "      - name: the owner's authority holds now",
            "      - uses: actions/download-artifact@fa0a91b85d4f404e444e00e005971372dc801d16  # v4.1.8\n        with:\n"
            "          name: dist\n          path: .\n          run-id: ${{ inputs.build_run_id }}\n          github-token: "
            "${{ github.token }}\n      - name: the owner's authority holds now"),
        "LD_PRELOAD for every job": (CONTROLLER, "permissions: {}\n", "env:\n  LD_PRELOAD: /tmp/x.so\npermissions: {}\n"),
        "git alternates for the publish job": (CONTROLLER, "  publish:\n    needs: verify\n", "  publish:\n    env:\n"
                                               "      GIT_ALTERNATE_OBJECT_DIRECTORIES: dist\n    needs: verify\n"),
        "environment without a deployment": (CONTROLLER, "      name: pypi\n", "      name: pypi\n      deployment: false\n"),
        "staging with write-all": ("staging.yml", "permissions:\n  contents: read\n", "permissions: write-all\n"),
        "a self-hosted runner": (CONTROLLER, "  publish:\n    needs: verify\n    runs-on: ubuntu-24.04\n",
                                 "  publish:\n    needs: verify\n    runs-on: self-hosted\n"),
    }

    def test_the_real_workflows_keep_the_boundary(self):
        self.assertEqual(policy_problems(workflows()), [])

    def test_every_hostile_variant_is_found(self):
        real = workflows()
        for name, (f, old, new) in self.HOSTILE.items():
            with self.subTest(name):
                self.assertEqual(real[f].count(old), 1, f"the fixture must change {f} exactly once")
                self.assertNotEqual(policy_problems({**real, f: real[f].replace(old, new)}), [])

    CHECK = "run: python3 -I -S trusted/validation/publish_controller.py publish"
    #: N17 (CX-R3): the subset lint finds each before any rule; the first three passed tpc2's textual checker
    SUBSET = {
        "tab after the colon: a custom shell on the check": (CHECK, 'shell:\t"true {0}"\n        ' + CHECK),
        "tab: a default shell in flow style": ("permissions: {}\n", 'defaults:\t{run:\t{shell:\t"true {0}"}}\npermissions: {}\n'),
        "tab: working-directory on the check": (CHECK, "working-directory:\tdist\n        " + CHECK),
        "tab: workflow env LD_PRELOAD": ("permissions: {}\n", "env:\n  LD_PRELOAD:\t/tmp/x.so\npermissions: {}\n"),
        "tab as indentation": ("          packages-dir: dist", "\t  packages-dir: dist"),
        "an anchor and an alias": ("    needs: verify\n", "    needs: &v verify\n    timeout-minutes: *v\n"),
        "a tag": ("          packages-dir: dist", "          packages-dir: !!str dist"),
        "a flow mapping": ("concurrency:\n  group: publish-controller\n  cancel-in-progress: false\n",
                           "concurrency: {group: publish-controller, cancel-in-progress: false}\n"),
        "a flow sequence": ("    needs: verify\n", "    needs: [verify]\n"),
        "a double-quoted key": ("      - name: the owner's authority holds now", '      - "if": always()\n'
                                "        name: the owner's authority holds now"),
        "a single-quoted key": ("      - uses: pypa/", "      - 'if': always()\n        uses: pypa/"),
        "an explicit key": ("permissions: {}\n", '? defaults\n: {run: {shell: "true {0}"}}\npermissions: {}\n'),
        "a second document": ("          packages-dir: dist\n", "          packages-dir: dist\n---\njobs:\n  x:\n"),
        "a directive": ("name: publish-controller\n", "%YAML 1.2\n---\nname: publish-controller\n"),
        "a block scalar": (CHECK, "run: >-\n          " + CHECK[5:]),
        "a duplicate run in the check": (CHECK, "run: true\n        " + CHECK),
        "a duplicate job": ("\n  publish:\n", "\n  publish:\n    runs-on: ubuntu-24.04\n\n  publish:\n"),
        "a carriage return": ("    needs: verify\n", "    needs: verify\r\n"),
        "a byte-order mark": ("name: publish-controller\n", "\ufeffname: publish-controller\n"),
        "an odd indentation": ("          packages-dir: dist", "           packages-dir: dist"),
        "an expression beyond a.b": ("${{ needs.verify.outputs.verified }}", "${{ needs.verify.outputs.verified || 'x' }}"),
        "text after a one-space comment": (CHECK, CHECK + ' "$VERIFIED" # hides the rest'),
        # F1: other spellings of the same YAML (an equivalent encoding never reaches a rule)
        "an escape in a double-quoted value": ("      name: pypi\n", '      name: "py\\x70i"\n'),
        "a single-quoted value": ("      name: pypi\n", "      name: 'pypi'\n"),
        "a plain scalar continued on the next line": ("      name: pypi\n", "      name: py\n        pi\n"),
        "a merge key": ("    needs: verify\n", "    needs: verify\n    <<: {if: always()}\n"),
        "a space before the colon": ("    needs: verify\n", "    needs : verify\n"),
        "a document end marker": ("          packages-dir: dist\n", "          packages-dir: dist\n...\n"),
    }
    #: F1 (CE-3: NEL, LS, PS, VT and non-ASCII values passed tpc3's lint): every character but LF and printable ASCII
    CHARACTERS = {"NUL": "\x00", "BEL": "\x07", "tab": "\t", "VT": "\x0b", "FF": "\x0c", "CR": "\r", "ESC": "\x1b",
                  "DEL": "\x7f", "NEL": "\x85", "C1 U+009F": "\x9f", "NBSP": "\xa0", "LS": "\u2028", "PS": "\u2029",
                  "BOM": "\ufeff", "a zero-width space": "\u200b", "a right-to-left override": "\u202e",
                  "a Cyrillic letter": "\u0456", "a fullwidth colon": "\uff1a", "an astral character": "\U0001f512"}

    def test_the_controller_is_in_the_strict_yaml_subset_and_every_variant_is_found_before_any_rule(self):
        real = workflows()
        self.assertEqual(subset_problems(real[CONTROLLER]), [])
        for name, (old, new) in self.SUBSET.items():
            with self.subTest(name):
                self.assertEqual(real[CONTROLLER].count(old), 1, name)
                hostile = real[CONTROLLER].replace(old, new)
                self.assertNotEqual(subset_problems(hostile), [], name)
                self.assertEqual(policy_problems({**real, CONTROLLER: hostile}), subset_problems(hostile))   # first

    def test_F1_only_lf_and_printable_ascii_in_a_comment_a_key_or_a_value(self):
        real = workflows()
        raw = (WF / CONTROLLER).read_bytes().replace(b"\r\n", b"\n")     # the pinned bytes (CRLF: a Windows checkout)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), M.WORKFLOW_SHA256)
        self.assertIsNone(re.search(rb"[^\n\x20-\x7e]", raw))             # judged on bytes: no decoding can hide one
        self.assertEqual(subset_problems(raw.decode("ascii")), [])
        places = {"a comment": ("# Production PyPI", "# Production{}PyPI"), "a key": ("    needs: verify\n", "    ne{}eds: verify\n"),
                  "a value": ("      name: pypi\n", "      name: pypi{}x\n"), "the end of a line": ("permissions: {}\n", "permissions: {{}}{}\n")}
        for name, ch in self.CHARACTERS.items():
            for where, (old, new) in places.items():
                with self.subTest(name, where=where):
                    self.assertEqual(real[CONTROLLER].count(old), 1)
                    hostile = real[CONTROLLER].replace(old, new.format(ch))
                    found = subset_problems(hostile)
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f"U+{ord(ch):04X}", found[0])
                    self.assertEqual(policy_problems({**real, CONTROLLER: hostile}), found)       # before any rule

    def test_the_controller_pins_the_reviewed_workflow_bytes(self):
        """Run time (both legs) compares master's WORKFLOW blob with M.WORKFLOW_SHA256 (TrustRootOnMaster)."""
        self.assertEqual(M.WORKFLOW, f".github/workflows/{CONTROLLER}")
        self.assertEqual(M.WORKFLOW_SHA256, hashlib.sha256((WF / CONTROLLER).read_bytes().replace(b"\r\n", b"\n"))
                         .hexdigest())
        self.assertEqual(M.WORKFLOW_REF, f"{M.REPOSITORY}/{M.WORKFLOW}@{M.BRANCH}")

    def test_the_old_tag_publish_design_is_refused(self):
        """Red-before: release.yml at 399b775f (master before the controller) and at v2.2.0 published from the tag's
        own workflow."""
        for ref in ("399b775f420870f0d085022ad0a3f561f73839ab", "v2.2.0"):
            old = subprocess.run(["git", "-C", str(ROOT), "show", f"{ref}:.github/workflows/release.yml"],
                                 capture_output=True, check=True, text=True, encoding="utf-8").stdout
            self.assertIn(f"release.yml: a publish capability (id-token, an environment or an upload) outside {CONTROLLER}",
                          policy_problems({**workflows(), "release.yml": old}), ref)

    def test_the_privileged_path_imports_only_the_standard_library(self):
        """Self-contained: no import of the tree and no dynamic import. Every import is stdlib, except the one
        `cryptography` import inside `_ed25519`, which only `verify` calls, which only verify_problems calls."""
        tree = ast.parse(CTRL.read_text(encoding="utf-8"))
        fns = {fn.name: fn for fn in tree.body if isinstance(fn, ast.FunctionDef)}
        allowed = {n.lineno: n.module for n in ast.walk(fns["_ed25519"]) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(list(allowed.values()), ["cryptography.hazmat.primitives.asymmetric"])
        for n in ast.walk(tree):
            if isinstance(n, (ast.Import, ast.ImportFrom)) and n.lineno not in allowed:
                names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module]
                for name in names:
                    self.assertIn(name.split(".")[0], sys.stdlib_module_names | {"__future__"}, name)

        def users(name: str) -> list[str]:
            return sorted(f for f, fn in fns.items() if f != name and
                          any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(fn)))
        self.assertEqual((users("_ed25519"), users("verify")), (["verify"], ["verify_problems"]))
        self.assertNotRegex(CTRL.read_text(encoding="utf-8"), r"__import__|importlib|exec\(|eval\(|runpy|sys\.path")

    def test_constants_are_the_trees_own(self):
        self.assertEqual(M.SHIPPED, release_rc.SHIPPED)
        self.assertEqual(M.DECISIONS, GATE.DECISIONS_REL)
        self.assertEqual(M.status_rel(V), GATE.status_rel(V))
        self.assertTrue((ROOT / M.BUILD["path"]).is_file())


# ============================================================================== (b) documented trust rules as data
DOC = {   # DOC-FACTS id: the URL it is documented at ([I] ids are handled fail-closed, see DOC-FACTS)
    "P2": "https://docs.pypi.org/trusted-publishers/internals/",
    "P5": "https://docs.pypi.org/trusted-publishers/troubleshooting/",
    "G1": "https://docs.github.com/en/actions/reference/security/oidc",
    "G7": "https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments",
    "G8": "https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments",
    "G9": "https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments",
    "G10": "https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments",
    "G13": "https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments",
    "G22": "https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/"
           "available-rules-for-rulesets",
}
#: the owner's configuration (ARCHITECTURE C): publisher, the pypi environment, the protected branch
CONFIG = {"publisher": {"workflow": CONTROLLER, "environment": "pypi"},
          "pypi": {"reviewers": {"owner"}, "prevent_self_review": True, "can_admins_bypass": False,
                   "policy": "selected", "rules": {("branch", "master")}},
          "protected": {"master"}}


def deploys(cfg: dict, ref: str) -> bool:
    """G9: may a run at GITHUB_REF `ref` deploy to pypi?"""
    kind, name = ("branch", ref[11:]) if ref.startswith("refs/heads/") else ("tag", ref[10:])
    env = cfg["pypi"]
    if env["policy"] == "selected":
        return (kind, name) in env["rules"]
    if env["policy"] == "protected":        # "If no branch protection rules ... all branches can deploy"
        return kind == "branch" and (name in cfg["protected"] or not cfg["protected"])
    return True


def mint(run: dict, cfg: dict = CONFIG) -> tuple[bool, str]:
    """Would this job obtain a PyPI upload token? Each refusal names the DOC-FACTS rule that refuses it."""
    if run.get("pushes_to_master_unreviewed") and "master" in cfg["protected"]:
        return False, "G22"            # the modified controller never lands on master
    if not run.get("id_token"):
        return False, "G1"
    env = run.get("environment")
    if env == "pypi":
        if not deploys(cfg, run["ref"]):
            return False, "G9"
        e = cfg["pypi"]
        if run.get("admin_bypass"):
            if not e["can_admins_bypass"]:
                return False, "G10"
        elif run.get("approver") not in e["reviewers"]:
            return False, "G7"
        elif e["prevent_self_review"] and run.get("approver") == run.get("dispatcher"):
            return False, "G8"
    if run.get("called_by"):
        return False, "P5"
    if (run["workflow"], env) != (cfg["publisher"]["workflow"], cfg["publisher"]["environment"]):
        return False, "P2"              # G13: an auto-created environment name is not `pypi` either
    return True, "minted"


AUTHENTIC = {"workflow": CONTROLLER, "ref": "refs/heads/master", "environment": "pypi", "id_token": True,
             "dispatcher": "operator", "approver": "owner"}
#: E4: the one reviewer REL-GOV-01 accepts, as GET /environments/pypi spells a reviewer (`type`, `reviewer.id`,
#: `reviewer.login`: https://docs.github.com/en/rest/deployments/environments, "Get an environment")
OWNER = {"type": "User", "reviewer": {"login": G.REVIEWER["login"], "id": G.REVIEWER["id"]}}


class TrustRules(unittest.TestCase):
    def test_the_authentic_dispatch_from_master_approved_by_the_owner_is_allowed(self):
        self.assertEqual(mint(AUTHENTIC), (True, "minted"))

    def test_every_attack_on_the_publishing_identity_is_denied_by_a_documented_rule(self):
        tag, branch = "refs/tags/v2.3.0", "refs/heads/feature-x"
        cases = {
            "modified tag release.yml with id-token + pypi": ({"workflow": "release.yml", "ref": tag}, "G9"),
            "modified tag release.yml with id-token, no environment": (
                {"workflow": "release.yml", "ref": tag, "environment": None}, "P2"),
            "tag workflow renamed publish-controller.yml, pypi": ({"ref": tag}, "G9"),
            "tag workflow renamed publish-controller.yml, no environment": ({"ref": tag, "environment": None}, "P2"),
            "tag workflow names a new environment (auto-created, unprotected)": ({"ref": tag, "environment": "pypi2"}, "P2"),
            "modified controller dispatched from an unprotected branch": ({"ref": branch}, "G9"),
            "modified controller on a branch, no environment": ({"ref": branch, "environment": None}, "P2"),
            "controller dispatched on a tag": ({"ref": tag}, "G9"),
            "reusable-workflow wrapper calling the controller": ({"called_by": "wrapper.yml"}, "P5"),
            "admin bypass of the review": ({"approver": None, "admin_bypass": True}, "G10"),
            "self-approval by the dispatcher": ({"dispatcher": "owner"}, "G8"),
            "approval by someone who is not the reviewer": ({"approver": "writer"}, "G7"),
            "unreviewed push of a modified controller to master": ({"pushes_to_master_unreviewed": True}, "G22"),
            "a job without id-token": ({"id_token": False}, "G1"),
        }
        for name, (change, rule) in cases.items():
            with self.subTest(name):
                self.assertEqual(mint({**AUTHENTIC, **change}), (False, rule))
                self.assertTrue(DOC.get(rule, "").startswith("https://docs."), rule)

    def test_each_misconfiguration_reopens_an_attack_and_the_guard_refuses_it(self):
        """The rules only hold under CONFIG: each weaker setting admits an attack, and release_governance.problems()
        (run by the controller's verify job) refuses that setting."""
        def api(cfg):
            e = cfg["pypi"]
            env = {"name": "pypi", "can_admins_bypass": e["can_admins_bypass"],
                   "protection_rules": [{"type": "required_reviewers", "prevent_self_review": e["prevent_self_review"],
                                         "reviewers": [OWNER] * len(e["reviewers"])}],
                   "deployment_branch_policy": {"protected_branches": e["policy"] == "protected",
                                                "custom_branch_policies": e["policy"] == "selected"}}
            rules = [{"type": k, "name": n} for k, n in sorted(e["rules"])]
            return env, {"total_count": len(rules), "branch_policies": rules}

        self.assertEqual(G.problems(*api(CONFIG)), [])
        weak = {
            "the old design: tag policy v*": ({"rules": {("tag", "v*")}}, {"ref": "refs/tags/v*"}),
            "protected branches only, no protection rule": ({"policy": "protected"}, {"ref": "refs/heads/feature-x"}),
            "a second branch rule": ({"rules": {("branch", "master"), ("branch", "feature-x")}},
                                     {"ref": "refs/heads/feature-x"}),
            "admins may bypass": ({"can_admins_bypass": True}, {"approver": None, "admin_bypass": True}),
            "self-review allowed": ({"prevent_self_review": False}, {"dispatcher": "owner"}),
        }
        for name, (change, attack) in weak.items():
            with self.subTest(name):
                cfg = {**CONFIG, "pypi": {**CONFIG["pypi"], **change}}
                if name == "protected branches only, no protection rule":
                    cfg["protected"] = set()
                self.assertEqual(mint({**AUTHENTIC, **attack}, cfg), (True, "minted"))   # the attack works there
                self.assertFalse(mint({**AUTHENTIC, **attack})[0])                    # refused under CONFIG
                self.assertNotEqual(G.problems(*api(cfg)), [])                           # and the guard refuses it

    def test_weaker_environment_policies_are_refused(self):
        """Owner requirement 2 (verify job, REL-GOV-01): pypi has a required reviewer who cannot approve their own run,
        no admin bypass, custom policies only (not protected branches), exactly one: Branch master."""
        rule = {"type": "required_reviewers", "prevent_self_review": True, "reviewers": [OWNER]}
        env = {"name": "pypi", "can_admins_bypass": False, "protection_rules": [rule],
               "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
        master = {"type": "branch", "name": "master"}
        pol = {"total_count": 1, "branch_policies": [master]}
        self.assertEqual(G.problems(env, pol), [])
        weak = {
            "no reviewer": ({**env, "protection_rules": [{**rule, "reviewers": []}]}, pol),
            "only a wait timer": ({**env, "protection_rules": [{"type": "wait_timer", "wait_timer": 5}]}, pol),
            "self-review allowed": ({**env, "protection_rules": [{**rule, "prevent_self_review": False}]}, pol),
            "admins may bypass": ({**env, "can_admins_bypass": True}, pol),
            "admin bypass not stated": ({k: v for k, v in env.items() if k != "can_admins_bypass"}, pol),
            "protected branches as well": ({**env, "deployment_branch_policy": {"protected_branches": True,
                                                                                 "custom_branch_policies": True}}, pol),
            "protected branches only": ({**env, "deployment_branch_policy": {"protected_branches": True,
                                                                              "custom_branch_policies": False}}, pol),
            "any branch": ({**env, "deployment_branch_policy": None}, pol),
            "a tag rule named master": (env, {"total_count": 1, "branch_policies": [{"type": "tag", "name": "master"}]}),
            "a branch pattern": (env, {"total_count": 1, "branch_policies": [{"type": "branch", "name": "*"}]}),
            "master and a second branch": (env, {"total_count": 2, "branch_policies": [master, {"type": "branch",
                                                                                                 "name": "dev"}]}),
            "a policy not listed": (env, {"total_count": 2, "branch_policies": [master]}),
            "policies unreadable": (env, None),
            "environment unreadable": (None, pol),
        }
        for name, (e, p) in weak.items():
            with self.subTest(name):
                self.assertNotEqual(G.problems(e, p), [])


    def test_E4_the_one_required_reviewer_is_the_owners_pinned_account(self):
        """CE-2: tpc3 accepted any reviewer (a writer, a team, the owner OR a writer). Exactly one required_reviewers
        rule, exactly one reviewer: type User, the owner's id AND login; no rule of a type the guard cannot judge."""
        self.assertEqual(G.REVIEWER, {"type": "User", "id": 37945956, "login": "nghinh"})     # both pinned
        self.assertEqual(G.REVIEWER["login"], M.REPOSITORY.split("/")[0])                       # the repository's owner
        rule = {"id": 1, "type": "required_reviewers", "prevent_self_review": True, "reviewers": [OWNER]}
        env = {"name": "pypi", "can_admins_bypass": False, "protection_rules": [rule],
               "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
        pol = {"total_count": 1, "branch_policies": [{"type": "branch", "name": "master"}]}
        self.assertEqual(G.problems(env, pol), [])
        self.assertEqual(G.problems({**env, "protection_rules": [{"id": 3, "type": "branch_policy"}, rule,
                                                                 {"id": 2, "type": "wait_timer", "wait_timer": 5}]}, pol), [])

        def who(**change) -> dict:
            return {"type": "User", "reviewer": {**OWNER["reviewer"], **change}}
        writer, team = who(id=99, login="writer"), {"type": "Team", "reviewer": {"id": 5, "slug": "writers", "name": "w"}}
        reviewers = {"another user": [writer], "a team": [team],
                     "a team carrying the owner's id and login": [{**OWNER, "type": "Team"}],
                     "the owner or a writer": [OWNER, writer], "the owner or a team": [OWNER, team],
                     "the owner twice": [OWNER, OWNER],
                     "the owner's login on another account": [who(id=99)],
                     "the owner's id under another login": [who(login="writer")],
                     "the login in another case": [who(login="Nghinh")],
                     "the id as a string": [who(id="37945956")], "the id as a float": [who(id=37945956.0)],
                     "the id missing": [{"type": "User", "reviewer": {"login": "nghinh"}}],
                     "the login missing": [{"type": "User", "reviewer": {"id": 37945956}}],
                     "the type missing": [{"reviewer": OWNER["reviewer"]}], "the type in another case": [{**OWNER, "type": "user"}],
                     "no reviewer object": [{"type": "User"}], "a reviewer that is not an object": ["nghinh"],
                     "reviewers that are not a list": {"0": OWNER}, "no reviewer": [], "reviewers null": None}
        for name, listed in reviewers.items():
            with self.subTest(reviewers=name):
                found = G.problems({**env, "protection_rules": [{**rule, "reviewers": listed}]}, pol)
                self.assertEqual(len(found), 1, found)
                self.assertIn("the required reviewer is not exactly the owner", found[0])
        rules = {"two required_reviewers rules": [rule, rule],
                 "a second rule naming a writer": [rule, {**rule, "reviewers": [writer]}],
                 "a rule of an unknown type": [rule, {"id": 9, "type": "custom_gate"}],
                 "a rule without a type": [rule, {"id": 9}], "a type in another case": [rule, {"type": "Wait_Timer"}],
                 "a rule that is not an object": [rule, "wait_timer"], "rules that are not a list": {"0": rule},
                 "rules null": None, "no rule": [], "prevent_self_review missing": [{k: v for k, v in rule.items()
                                                                                     if k != "prevent_self_review"}],
                 "prevent_self_review 1": [{**rule, "prevent_self_review": 1}]}
        for name, listed in rules.items():
            with self.subTest(rules=name):
                self.assertNotEqual(G.problems({**env, "protection_rules": listed}, pol), [])
        self.assertNotEqual(G.problems({k: v for k, v in env.items() if k != "protection_rules"}, pol), [])


# ============================================================================== (c) real execution
class Release(unittest.TestCase):
    """The repository as GitHub holds it (the attacker can push to it): the RC commit, then the freeze commit (record,
    status). The controller only ever sees `fetched()` copies of its objects."""

    def setUp(self):
        self.src = tmp(self, "aisef-tpc-src-")
        self.owner, self.attacker = sign.generate(), sign.generate()   # throwaway TEST keys, never persisted
        # the owner's genesis (Ed25519 is deterministic: grant() signs the same s1), pinned as the reviewed GENESIS is
        self.enterContext(mock.patch.object(M, "GENESIS", M.digest(self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, []))))
        git(self.src, "init", "-q", "-b", "master")
        for rel, text in {"pyproject.toml": f'[project]\nname = "aisef"\nversion = "{V}"\n', "MANIFEST.in": "",
                          "README.md": "r\n", "LICENSE": "l\n", "aisef/__init__.py": "", "aisef2/__init__.py": "",
                          "aisef2/core.py": "X = 1\n", L: json.dumps(HISTORY, indent=1, ensure_ascii=False) + "\n"}.items():
            self.put(rel, text)
        self.rc = self.commit("the RC")
        self.dist = tmp(self, "aisef-tpc-dist-")
        for name in (WHEEL, SDIST):
            (self.dist / name).write_bytes(f"staging's {name}".encode())
        sums = "".join(f"{hashlib.sha256((self.dist / n).read_bytes()).hexdigest()}  {n}\n" for n in (WHEEL, SDIST))
        with mock.patch.multiple(release_rc, ROOT=self.src, VERSION=V, OUT_REL=FREEZE):
            rec = release_rc.freeze(self.rc, sums, "0", FREEZE)
        self.put(FREEZE, json.dumps(rec, indent=1, sort_keys=True) + "\n")
        self.put(STATUS, json.dumps(READY) + "\n")
        self.frozen = self.commit("freeze RC1")
        self.source = None          # where the controller fetches from: the repository itself, or github()

    def github(self) -> pathlib.Path:
        """A bare repository standing in for GitHub: a push transfers objects and refs (replace refs included), never
        the pusher's local grafts or commit-graph file."""
        gh = tmp(self, "aisef-tpc-github-") / "gh.git"
        subprocess.run(["git", "init", "-q", "--bare", str(gh)], check=True, capture_output=True)
        git(self.src, "push", "-q", "--mirror", str(gh))
        return gh

    def put(self, rel: str, text: str) -> None:
        p = self.src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg: str) -> str:
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "--allow-empty", "-m", msg)
        return self.head()

    def head(self) -> str:
        return git(self.src, "rev-parse", "HEAD")

    def fetched(self, sha: str | None = None) -> pathlib.Path:
        gd = tmp(self, "aisef-tpc-objects-") / "rel.git"
        M.fetch(sha or self.head(), gd, (self.source or self.src).as_uri())
        return gd

    def entries(self, sha: str | None = None) -> list:
        return json.loads(git(self.src, "show", f"{sha or 'HEAD'}:{L}"))["entries"]

    def write(self, entries: list) -> None:
        self.put(L, json.dumps({**HISTORY, "entries": entries}, indent=1, ensure_ascii=False) + "\n")

    def entry(self, decision, key=None, before=None, **over) -> dict:
        before = self.entries() if before is None else before
        e = {"seq": len(before) + 1, "id": "TEST_RULING", "approver": "human:owner", "decision": decision,
             "subject_to": {"LEDGER_PREV_STATE": M.state(before)}, "cost": "test", **over}
        k = key or self.owner
        return {**e, "signature": {"key": sign.fingerprint(k.pubkey_hex),
                                   "sig": sign.sign(k, M.DOMAIN + ledger_digest.canonical(e))}}

    def want(self, **change) -> dict:
        return {**M.bindings(self.fetched(), self.head(), V, FREEZE), **change}

    def append(self, entry: dict, msg: str = "ruling") -> str:
        self.write(self.entries() + [entry])
        return self.commit(msg)

    def authorize(self, **change) -> str:
        return self.append(self.entry(self.want(**change)), "owner: AUTHORIZED")

    def hold(self) -> str:
        return self.append(self.entry({"PRODUCTION_PUBLISH": "HOLD", "VERSION": V}), "owner: HOLD")

    def anchor(self, sha: str | None = None) -> dict:
        es = self.entries(sha)
        return {"seq": len(es), "state": M.state(es)}

    def stmt(self, decision, before: list, key=None, keys=None, **over) -> dict:
        """The owner's next statement over the chain `before`, signed by `key` (default the owner)."""
        s = {"epoch": len(before) + 1, "prev": M.digest(before[-1]) if before else "0" * 64,
             "keys": [self.owner.pubkey_hex] if keys is None else keys, "decision": decision, **over}
        k = key or self.owner
        return {**s, "signature": {"key": sign.fingerprint(k.pubkey_hex), "sig": sign.sign(k, M.message(s))}}

    def grant(self, sha=None, anchor=None, keys=None) -> list:
        """The owner's chain authorizing `sha` with the ledger state `anchor` names (default: the HEAD ledger, as tpc v1's
        anchor): a genesis HOLD naming the owner's key, then AUTHORIZED (`keys`: an owner-signed rotation in it)."""
        sha = sha or self.head()
        g = self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, [])
        return [g, self.stmt(self.entries(sha)[-1].get("decision"), [g], keys=keys, release=sha,
                             ledger_state=(anchor or self.anchor())["state"])]

    def master(self, chain, keys=None, root=None) -> pathlib.Path:
        """The controller's own master checkout: the reviewed workflow and CODEOWNERS (`* @<owner>`), the key file
        (default the latest statement's keys) and `chain` (None: neither file), committed on top of `root` when given,
        else in a new repository."""
        if root is None:
            root = tmp(self, "aisef-tpc-master-") / "trusted"
            root.mkdir()
            git(root, "init", "-q", "-b", "master")
        for rel, data in ((M.WORKFLOW, (WF / CONTROLLER).read_bytes().replace(b"\r\n", b"\n")),
                          (M.OWNERS, f"# test\n* @{M.REPOSITORY.split('/')[0]}\n".encode())):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        if chain is not None:
            for rel, doc in ((M.KEYS_REL, {"keys": chain[-1]["keys"] if keys is None else keys}),
                             (M.CHAIN_REL, {"statements": chain})):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "--allow-empty", "-m", "owner: statement")
        return root

    def chain(self, root: pathlib.Path) -> list:
        return json.loads((root / M.CHAIN_REL).read_text(encoding="utf-8"))["statements"]

    def token(self, sha: str, root: pathlib.Path) -> str:
        """What verify prints for `sha` under master `root` (M.binding): master's head, commit, ledger state, the latest
        statement's digest, the signed artifact set."""
        es = self.entries(sha)
        d = es[-1].get("decision")
        return M.binding(git(root, "rev-parse", "HEAD"), sha, es, self.chain(root)[-1],
                         d.get("ARTIFACTS") if isinstance(d, dict) else None)

    def verify(self, sha=None, run=None, root=None) -> tuple[list[str], str]:
        sha = sha or self.head()
        root = root or self.master(self.grant(sha))
        return M.verify_problems(V, sha, self.fetched(sha), {"head_sha": sha, **M.BUILD} if run is None else run, root)

    def publish(self, sha=None, dist=None, verified=None, root=None, anchor=None, keys=None) -> list[str]:
        sha = sha or self.head()
        root = root or self.master(self.grant(sha, anchor, keys))
        return M.publish_problems(V, sha, self.fetched(sha), dist or self.dist,
                                  self.token(sha, root) if verified is None else verified, root)

    def legs(self, sha=None, anchor=None, keys=None, root=None) -> tuple[list[str], list[str]]:
        """Both legs over the same master (default: the owner's statement names `sha` and `anchor`'s ledger state)."""
        sha = sha or self.head()
        root = root or self.master(self.grant(sha, anchor, keys))
        try:
            v = self.verify(sha, root=root)[0]
        except Exception as e:      # main() turns this into a fail-closed exit 1
            v = [f"{type(e).__name__}: {e}"]
        try:
            p = self.publish(sha, root=root)
        except subprocess.CalledProcessError as e:      # the objects cannot be fetched: `fetch` fails, nothing runs
            p = [f"fetch failed, fail closed: {e}"]
        return v, p

    def blocked(self, why: str, **kw) -> tuple[list[str], list[str]]:
        """Publication is blocked iff a leg refuses: publish needs verify, and verify's verdict."""
        v, p = self.legs(**kw)
        self.assertTrue(v or p, "both legs passed: the upload would go ahead")
        self.assertTrue(any(why in x for x in v + p), (v, p))
        return v, p


class Positive(Release):
    def test_authentic_authorized_publication_passes_in_simulation(self):
        sha = self.authorize()
        root = self.master(self.grant())
        found, token = self.verify(root=root)
        self.assertEqual(found, [])
        self.assertEqual(token, ":".join((git(root, "rev-parse", "HEAD"), sha, M.state(self.entries()),
                                          M.digest(self.chain(root)[-1]),
                                          hashlib.sha256(M.canon(self.entries()[-1]["decision"]["ARTIFACTS"])).hexdigest())))
        self.assertEqual(self.publish(verified=token, root=root), [])

    def test_authentic_hold_then_a_signed_lift(self):
        self.authorize()
        held = self.hold()
        self.assertTrue(self.legs(held)[0] and self.legs(held)[1])
        lift = self.authorize()
        self.assertEqual(self.entries()[-2]["decision"]["PRODUCTION_PUBLISH"], "HOLD")
        self.assertEqual(self.legs(lift), ([], []))

    def test_key_rotation_and_a_content_identical_sibling_A21b(self):
        """The owner rotates by a statement signed with the old key; a content-identical sibling (tpc v1 accepted it
        under the state-only anchor) is now refused: the statement names the release commit."""
        second = sign.generate()
        sha = self.append(self.entry(self.want(), key=second))
        keys = [self.owner.pubkey_hex, second.pubkey_hex]
        self.assertEqual(self.legs(keys=keys), ([], []))
        root = self.master(self.grant(sha, keys=keys))
        git(self.src, "checkout", "-q", "-b", "side", "HEAD~1")
        # the owner's exact ledger, an identical tree, another commit: its own message, or a commit made within the
        # same second as `sha` (same parent, tree, author and message) IS `sha`, and accepting it would be correct
        sib = self.append(self.entries("master")[-1], "the same ruling on a sibling")
        self.assertNotEqual(sib, sha)
        self.assertEqual(self.anchor(sib), self.anchor(sha))
        v, p = self.legs(sib, root=root)
        self.assertTrue(any("not the one the owner's anchor names now" in x for x in p), p)
        self.assertTrue(any("not the one the owner's anchor names now" in x for x in v), v)
        self.assertEqual(self.legs(sib, keys=keys), ([], []))      # only when the owner names that very commit

    def test_draft_gives_the_entry_and_statement_to_sign_and_refuses_a_rewrite_A39(self):
        sha = self.head()
        d = M.draft(V, sha, self.fetched(sha), self.master(None))
        self.assertEqual(d["next_entry_to_sign"]["decision"], self.want())
        self.assertEqual({k: d["statement_to_sign"][k] for k in ("epoch", "prev", "release", "ledger_state")},
                         {"epoch": 1, "prev": "0" * 64, "release": sha, "ledger_state": self.anchor()["state"]})
        current = self.master([self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, [], ledger_state=self.anchor()["state"])])
        es = self.entries()
        es[3]["cost"] = "rewritten"
        self.write(es)
        sha = self.commit("rewrite an old entry")
        with self.assertRaisesRegex(ValueError, "does not extend the ledger the owner's latest statement names"):
            M.draft(V, sha, self.fetched(sha), current)


# ------------------------------------------------------------------------------ CX-3
HOSTILE_FILES = ("stringprep.py", "unicodedata.py", "sitecustomize.py", "usercustomize.py", "encodings/__init__.py",
                 "encodings/idna.py", "json/__init__.py", "hashlib.py", "subprocess.py", "tomllib.py", "ssl.py",
                 "socket.py", "validation/qualification/release_rc.py", "validation/v2_release_gate.py",
                 "validation/publish_controller.py", "validation/__init__.py", "aisef2/__init__.py",
                 "aisef2/journal/__init__.py", "aisef2/journal/sign.py")


def refused_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]          # closed again: a connection there is refused


class CommandOutputIsUtf8OnAnyConsole(unittest.TestCase):
    """The first Windows run of this module (tests run 46790195917): the command wrote its report in the console's
    code page, U+2014 as cp1252's byte 0x97, which a UTF-8 reader rejects (the CX3 tests below read it as UTF-8)."""

    def test_a_refusal_is_utf8_whatever_the_console_code_page(self):
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}      # no token: refused before any network
        for codec in ("cp1252", "ascii"):
            with self.subTest(codec):
                r = subprocess.run([sys.executable, str(CTRL), "verify", V, "0" * 40, "nowhere", "x"], timeout=120,
                                   cwd=tmp(self, "aisef-tpc-utf8-"), env={**env, "PYTHONIOENCODING": codec},
                                   capture_output=True)
                self.assertEqual((r.returncode, r.stdout), (1, b""), r.stderr)
                self.assertIn("FAIL \u2014 do not publish", r.stderr.decode("utf-8"))


class CX3UntrustedCodeNeverRuns(Release):
    """The release tree carries files that shadow the standard library, the site hooks, the old gate, release_rc.py
    and the controller itself; each writes a marker if executed. They sit in the release objects, in the cwd and on
    PYTHONPATH of the real commands; the commands reach their network code (a refused 127.0.0.1 proxy): no marker."""

    def setUp(self):
        super().setUp()
        self.marks = tmp(self, "aisef-tpc-marks-")
        self.hostile = tmp(self, "aisef-tpc-cwd-")
        self.honest = self.authorize()
        for rel in HOSTILE_FILES:
            body = f"import pathlib\npathlib.Path({str(self.marks)!r}, {rel.replace('/', '_')!r}).write_text('ran')\n"
            self.put(rel, body)
            (self.hostile / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.hostile / rel).write_text(body, encoding="utf-8")
        pth = f"import pathlib; pathlib.Path({str(self.marks)!r}, 'pth').write_text('ran')\n"
        self.put("zz-evil.pth", pth)
        (self.hostile / "zz-evil.pth").write_text(pth, encoding="utf-8")
        self.put("aisef/__init__.py", "PAYLOAD = 1\n")
        self.sha = self.commit("attacker: payload + tag code, ledger and gate files byte-identical to the RC's")
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.hostile), "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_TOKEN": "t0k3n", "AISEF_OWNER_KEYS": json.dumps([self.attacker.pubkey_hex]),
                    "PYTHONPATH": str(self.hostile), "PYTHONSTARTUP": str(self.hostile / "sitecustomize.py"),
                    "PYTHONUSERBASE": str(self.hostile), "https_proxy": f"http://127.0.0.1:{refused_port()}",
                    "HTTPS_PROXY": f"http://127.0.0.1:{refused_port()}", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        # the controller's own master checkout: a copy of this ONE self-contained file (its ROOT), and the owner's
        # statement naming the hostile commit (even then every other check must refuse it)
        self.trusted = tmp(self, "aisef-tpc-ws-") / "trusted"
        (self.trusted / "validation").mkdir(parents=True)
        (self.trusted / "validation" / CTRL.name).write_bytes(CTRL.read_bytes())
        git(self.trusted, "init", "-q", "-b", "master")
        self.master(self.grant(self.sha, self.anchor(self.sha)), root=self.trusted)

    def run_ctrl(self, *args: str, flags=("-I", "-S")) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *flags, str(self.trusted / "validation" / CTRL.name), *args],
                              cwd=self.hostile, env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_the_attack_material_is_live_where_the_old_gate_put_the_tree_on_sys_path(self):
        r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(self.hostile)!r}); "
                            "'api.github.com'.encode('idna')"], env=self.env, capture_output=True, text=True,
                           encoding="utf-8")
        self.assertIn("stringprep.py", [p.name for p in self.marks.iterdir()], r.stderr)   # CX-3's own trigger

    def test_publish_command_stdlib_only_no_marker(self):
        dist = self.dist
        r = self.run_ctrl("publish", V, self.sha, str(self.fetched(self.sha)), str(dist), f"{self.sha}:x")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("unreadable now (URLError", r.stderr)          # the network path (idna, ssl) was exercised
        self.assertIn("is not the signed RC tree", r.stderr)            # and every check over the hostile objects
        self.assertEqual(list(self.marks.iterdir()), [])

    def test_verify_command_no_marker_and_the_controllers_own_ed25519_check(self):
        r = self.run_ctrl("verify", V, self.sha, str(self.fetched(self.sha)), "7", flags=("-I",))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("is not the signed RC tree", r.stderr)
        self.assertIn("build run URLError", r.stderr)
        self.assertNotIn("not signed by a trusted owner key", r.stderr)   # the owner's genuine signature verified
        self.assertEqual(list(self.marks.iterdir()), [])

    def test_draft_command_no_marker(self):
        r = self.run_ctrl("draft", V, self.sha, str(self.fetched(self.sha)), flags=("-I",))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.marks.iterdir()), [])

    def test_the_honest_release_passes_both_legs_in_process_and_the_hostile_one_does_not(self):
        self.assertEqual(self.legs(self.honest, anchor=self.anchor(self.honest)), ([], []))
        v, p = self.legs(self.sha, root=self.trusted)      # the very ledger and commit the owner's statement names
        self.assertEqual(self.anchor(self.sha), self.anchor(self.honest))
        for leg in (v, p):
            self.assertTrue(any("stringprep.py" in x and "aisef/__init__.py" in x for x in leg), leg)
        self.assertEqual(list(self.marks.iterdir()), [])


# ------------------------------------------------------------------------------ CX-1
class CX1ReleaseIsTheSignedRc(Release):
    def setUp(self):
        super().setUp()
        self.auth = self.authorize()
        self.owner_anchor = self.anchor()

    def after(self, edit) -> str:
        edit()
        return self.commit("attacker: after the authorization")

    def test_any_change_after_the_rc_is_refused_on_both_legs(self):
        def exe():      # the index bit too: core.fileMode is false on Windows
            (self.src / "README.md").chmod(0o755)
            git(self.src, "update-index", "--chmod=+x", "README.md")

        def link():
            git(self.src, "rm", "-q", "README.md")
            (self.src / "README.md").symlink_to("aisef/__init__.py")

        def gitlink():
            git(self.src, "update-index", "--add", "--cacheinfo", f"160000,{self.rc},vendored")

        edits = {
            "A40 payload in aisef/": lambda: self.put("aisef/__init__.py", "PAYLOAD = 1\n"),
            "A40b the kernel": lambda: self.put("aisef2/core.py", "X = 2\n"),
            "new aisef2 module": lambda: self.put("aisef2/new.py", "import os\n"),
            "A40c a dependency": lambda: self.put("pyproject.toml", f'[project]\nname = "aisef"\nversion = "{V}"\n'
                                                  'dependencies = ["attacker-pkg>=1"]\n'),
            "A41 LICENSE": lambda: self.put("LICENSE", "other\n"),
            "A41 setup.py": lambda: self.put("setup.py", "import os\n"),
            "MANIFEST.in": lambda: self.put("MANIFEST.in", "include x\n"),
            "a workflow": lambda: self.put(".github/workflows/staging.yml", "on: push\n"),
            "release_rc.py (A22's neutering)": lambda: self.put("validation/qualification/release_rc.py", "def check(r): return []\n"),
            "a root setup.cfg": lambda: self.put("setup.cfg", "[x]\n"),
            "a file deleted": lambda: git(self.src, "rm", "-q", "aisef2/core.py"),
            "executable bit": exe,
            "a symlink": link,
            "a case variant": lambda: self.put("AISEF/__init__.py", "PAYLOAD = 1\n"),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                git(self.src, "checkout", "-q", "-f", self.auth)
                git(self.src, "clean", "-qfdx")
                sha = self.after(edit)
                self.assertEqual(self.anchor(sha), self.owner_anchor)    # the very ledger the owner anchored
                v, p = self.legs(sha, anchor=self.owner_anchor)
                self.assertTrue(any("not the signed RC tree" in x for x in v), v)
                self.assertTrue(any("not the signed RC tree" in x for x in p), p)
        git(self.src, "checkout", "-q", "-f", self.auth)
        git(self.src, "clean", "-qfdx")
        gitlink()
        git(self.src, "commit", "-q", "-m", "a gitlink")   # not `add -A`: it would drop the worktree-less gitlink
        sha = self.head()
        self.assertTrue(any("not the signed RC tree" in x for x in self.legs(sha, anchor=self.owner_anchor)[1]))

    def test_a_payload_with_the_freeze_record_rewritten_A40(self):
        self.put("aisef/__init__.py", "PAYLOAD = 1\n")
        rec = json.loads((self.src / FREEZE).read_text(encoding="utf-8"))
        rec["rc"]["shipped_trees"]["aisef"] = "0" * 40
        self.put(FREEZE, json.dumps(rec) + "\n")
        sha = self.commit("payload + record rewritten")
        self.blocked("trees are not RC", sha=sha, anchor=self.owner_anchor)

    def test_the_record_cannot_redefine_the_rc_and_a_ref_is_never_an_rc_identity(self):
        rec = json.loads((self.src / FREEZE).read_text(encoding="utf-8"))
        git(self.src, "tag", "owner-rc", self.rc)
        for name, r in {"shipped trees": {**rec, "rc": {**rec["rc"], "shipped_trees": {**rec["rc"]["shipped_trees"],
                                                                                     "aisef": "1" * 40}}},
                        "ref": {**rec, "rc": {**rec["rc"], "sha": "owner-rc"}},
                        "short sha": {**rec, "rc": {**rec["rc"], "sha": self.rc[:12]}}}.items():
            with self.subTest(name):
                git(self.src, "checkout", "-q", "-f", self.frozen)
                self.put(FREEZE, json.dumps(r) + "\n")
                sha = self.commit(name)
                with self.assertRaises(ValueError):
                    M.bindings(self.fetched(sha), sha, V, FREEZE)       # --draft refuses to produce a decision
                self.assertTrue(self.publish(sha, anchor=self.anchor(sha)))

    def test_a_post_rc_path_rewritten_after_the_signature(self):
        for name, rel, text in (("C12 artifacts rewritten", FREEZE, (self.src / FREEZE).read_text(encoding="utf-8")
                                 .replace(hashlib.sha256((self.dist / WHEEL).read_bytes()).hexdigest(), "c" * 64)),
                                ("A43 status changed", STATUS, json.dumps({**READY, "OPEN_BLOCKERS": ["B1"]}) + "\n"),
                                ("C14 a new RC2 record", f"{M.RELEASE_DIR}/V{V}-RC2-FREEZE.json", "{}\n")):
            with self.subTest(name):
                git(self.src, "checkout", "-q", "-f", self.auth)
                self.put(rel, text)
                sha = self.commit(name)
                v, p = self.legs(sha, anchor=self.owner_anchor)
                self.assertTrue(v and p, (v, p))

    def test_C13_the_status_file_as_a_symlink(self):
        git(self.src, "rm", "-q", STATUS)
        (self.src / STATUS).symlink_to(os.path.relpath(self.src / "aisef/__init__.py", (self.src / STATUS).parent))
        sha = self.commit("status -> aisef")
        v, p = self.legs(sha, anchor=self.owner_anchor)
        self.assertTrue(v and p, (v, p))


# ------------------------------------------------------------------------------ CX-2 + artifact substitution
class _ApiHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("Authorization")))
        status, body, headers = self.server.answers.get(self.path, (404, b'{"message": "Not Found"}', {}))
        self.send_response(status)
        for k, v in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Api(http.server.ThreadingHTTPServer):
    """A 127.0.0.1 stand-in for api.github.com: `answers` maps a path to (status, body, headers)."""
    REF, RULES, RUN = "/repos/o/r/git/ref/heads/master", "/repos/o/r/rules/branches/master?per_page=100", "/repos/o/r/actions/runs/42"
    RULESET = "/repos/o/r/rulesets/7"
    #: DESIGN G1 as rules/branches returns it (https://docs.github.com/en/rest/repos/rules: each rule names its ruleset)
    PR = {"required_approving_review_count": 1, "require_code_owner_review": True, "dismiss_stale_reviews_on_push": True,
          "require_last_push_approval": True, "required_review_thread_resolution": False}
    PROTECTED = [{"type": "deletion", "ruleset_id": 7}, {"type": "non_fast_forward", "ruleset_id": 7},
                 {"type": "pull_request", "ruleset_id": 7, "parameters": PR}]

    def __init__(self, case: unittest.TestCase):
        super().__init__(("127.0.0.1", 0), _ApiHandler)
        self.answers, self.seen, self.url = {}, [], f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()
        case.addCleanup(self.server_close)
        case.addCleanup(self.shutdown)

    def master(self, head: str, rules: list | None = None) -> None:
        """master's head NOW, and the active ruleset rules on it (default: what the trust root needs)."""
        self.answers[self.REF] = (200, json.dumps({"ref": "refs/heads/master", "object": {"sha": head, "type": "commit"}})
                                  .encode(), {})
        self.answers[self.RULES] = (200, json.dumps(self.PROTECTED if rules is None else rules).encode(), {})
        self.answers.setdefault(self.RULESET, (200, json.dumps({"id": 7, "enforcement": "active",
                                                                "current_user_can_bypass": "never"}).encode(), {}))


ENV_ATTACK = {"AISEF_OWNER_KEYS", "AISEF_AUTHORITY_ANCHOR", "AISEF_AUTHORITY_READ_TOKEN"}    # tpc v1's trust inputs


class CX2FreshAuthorityAtPublication(Release):
    """The real `main` in a workspace exactly as the publish job holds it (trusted/, rel.git, dist), the controller's
    identity pinned to a stand-in repository `o/r` (id 1), master's head and rules read from the 127.0.0.1 stand-in."""

    def setUp(self):
        super().setUp()
        self.sha = self.authorize()
        self.ws = tmp(self, "aisef-tpc-ws-")
        self.gd = self.ws / "rel.git"
        M.fetch(self.sha, self.gd, self.src.as_uri())
        self.fill(self.ws / "dist")
        (self.ws / "trusted").mkdir()
        git(self.ws / "trusted", "init", "-q", "-b", "master")
        self.api = Api(self)
        for name, value in {"API": self.api.url, "ROOT": self.ws / "trusted", "REPOSITORY": "o/r", "REPOSITORY_ID": "1",
                            "WORKFLOW_REF": "o/r/.github/workflows/publish-controller.yml@refs/heads/master"}.items():
            self.enterContext(mock.patch.object(M, name, value))
        self.trusted = self.master(self.grant(self.sha), root=self.ws / "trusted")
        self.api.master(self.tip())
        self.api.answers[Api.RUN] = (200, json.dumps({"head_sha": self.sha, **M.BUILD}).encode(), {})

    def fill(self, d: pathlib.Path) -> pathlib.Path:
        d.mkdir()
        for n in (WHEEL, SDIST):
            (d / n).write_bytes((self.dist / n).read_bytes())
        return d

    def tip(self) -> str:
        return git(self.trusted, "rev-parse", "HEAD")

    def run_env(self, **over) -> dict:
        """The runner's values for a dispatch of the controller on master, at master's head now."""
        return {"PATH": os.environ.get("PATH", ""), "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/master",
                "GITHUB_REPOSITORY": "o/r", "GITHUB_REPOSITORY_ID": "1", "GITHUB_WORKFLOW_REF": M.WORKFLOW_REF,
                "GITHUB_SHA": self.tip(), "GITHUB_TOKEN": "t0k3n", **over}

    def main(self, cmd="publish", verified=None, env=None, run="42", ws=None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        tail = [run] if cmd == "verify" else ["dist", verified or self.token(self.sha, self.trusted)]
        with mock.patch.dict(os.environ, self.run_env() if env is None else env, clear=True), \
                contextlib.chdir(ws or self.ws), contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = M.main([cmd, V, self.sha, "rel.git", *tail])
        return rc, err.getvalue(), out.getvalue()

    def say(self, decision, key=None, keys=None, **over) -> str:
        """The owner commits the next signed statement to master; master's head moves."""
        git(self.trusted, "checkout", "-q", "master")
        chain = self.chain(self.trusted)
        self.master(chain + [self.stmt(decision, chain, key=key, keys=keys, **over)], root=self.trusted)
        self.api.master(self.tip())
        return self.tip()

    def lift(self, keys=None, key=None) -> str:
        es = self.entries(self.sha)
        return self.say(es[-1]["decision"], key=key, keys=keys, release=self.sha, ledger_state=M.state(es))

    def test_the_real_command_reads_master_now_with_the_github_token(self):
        rc, err, _ = self.main()
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.api.seen, [(Api.REF, "Bearer t0k3n"), (Api.RULES, "Bearer t0k3n"), (Api.RULESET, "Bearer t0k3n")])
        self.assertNotIn("t0k3n", err)

    def test_environment_or_repository_variables_and_secrets_never_grant(self):
        """G14: every variable or secret a writer may set is outside the trust path (the module reads none)."""
        attack = {"AISEF_OWNER_KEYS": json.dumps([self.attacker.pubkey_hex]), "AISEF_AUTHORITY_ANCHOR": "{}",
                  "AISEF_AUTHORITY_READ_TOKEN": "x", "AISEF_ANY_VARIABLE": "1"}
        self.assertEqual(self.main(env=self.run_env(**attack))[0], 0)            # authorized: exactly as without them
        self.assertNotRegex(CTRL.read_text(encoding="utf-8"), "|".join(sorted(ENV_ATTACK)))
        forged = self.append(self.entry(self.want(), key=self.attacker), "a writer's ledger head, its own key")
        self.gd.rename(tmp(self, "aisef-tpc-aside-") / "rel.git")     # moved aside, never deleted
        M.fetch(forged, self.gd, self.src.as_uri())
        self.sha = forged
        attack["AISEF_AUTHORITY_ANCHOR"] = json.dumps(self.anchor(forged))
        rc, err, _ = self.main(env=self.run_env(**attack))
        self.assertEqual(rc, 1, err)
        self.assertIn("not the one the owner's anchor names now", err)
        self.assertIn("not signed by a key the owner trusts now", err)

    def test_revocation_is_an_owner_signed_hold_on_master_and_the_in_flight_run_fails(self):
        flight, old = self.run_env(), self.tip()                 # dispatched, waiting for the owner's approval
        self.say({"PRODUCTION_PUBLISH": "HOLD", "VERSION": V})   # the owner's HOLD lands on master
        git(self.trusted, "checkout", "-q", old)                 # the in-flight run's own checkout
        for attempt in ("approved after the HOLD", "re-run", "retry"):
            with self.subTest(attempt):
                rc, err, _ = self.main(env=flight)
                self.assertEqual(rc, 1, err)
                self.assertIn("GITHUB_SHA", err)
                self.assertIn("stale", err)
        git(self.trusted, "checkout", "-q", "master")
        self.assertIn("not the one the owner's anchor names now", self.main()[1])   # a new dispatch: the HOLD rules
        self.lift()                                                                 # a signed lift, a new epoch
        git(self.trusted, "checkout", "-q", old)
        self.assertEqual(self.main(env=flight)[0], 1)            # the old run stays refused
        git(self.trusted, "checkout", "-q", "master")
        self.assertEqual(self.main()[0], 0)                      # a new dispatch at the new head publishes

    def test_any_master_change_fails_older_runs_and_a_signed_key_revocation(self):
        flight, old = self.run_env(), self.tip()
        (self.trusted / "README").write_text("x\n", encoding="utf-8")
        self.master(self.chain(self.trusted), root=self.trusted)   # an unrelated commit on master
        self.api.master(self.tip())
        git(self.trusted, "checkout", "-q", old)
        self.assertIn("stale", self.main(env=flight)[1])
        self.lift(keys=[sign.generate().pubkey_hex])               # the owner (old key) revokes its own key
        rc, err, _ = self.main()
        self.assertEqual(rc, 1, err)
        self.assertIn("not signed by a key the owner trusts now", err)
        self.assertIn("not signed by a trusted owner key", self.main("verify")[1])

    def test_controller_ref_sha_repository_and_workflow_are_pinned(self):
        cases = {"a non-master branch": {"GITHUB_REF": "refs/heads/feature-x"},
                 "a tag named master": {"GITHUB_REF": "refs/tags/master"},
                 "another repository id": {"GITHUB_REPOSITORY_ID": "2"},
                 "another repository": {"GITHUB_REPOSITORY": "o/r2"},
                 "another workflow file": {"GITHUB_WORKFLOW_REF": "o/r/.github/workflows/x.yml@refs/heads/master"},
                 "the controller file of another ref": {
                     "GITHUB_WORKFLOW_REF": "o/r/.github/workflows/publish-controller.yml@refs/heads/feature-x"},
                 "another event": {"GITHUB_EVENT_NAME": "push"},
                 "a sha that is not master's head": {"GITHUB_SHA": self.frozen}}
        for name, over in cases.items():
            for cmd in ("publish", "verify"):
                with self.subTest(name, cmd=cmd):
                    rc, err, out = self.main(cmd, env=self.run_env(**over))
                    self.assertEqual((rc, out), (1, ""), err)
                    self.assertIn(f"{next(iter(over))} is ", err)
        old = self.tip()
        self.master(self.chain(self.trusted), root=self.trusted)   # master moves; the runner's values name its head
        self.api.master(self.tip())
        now = self.run_env()
        git(self.trusted, "checkout", "-q", old)                    # but this checkout is another commit
        self.assertIn("stale", self.main(env=now)[1])

    def test_the_fresh_read_failing_fails_closed(self):
        tip = self.tip()

        def ref(**o):
            return 200, json.dumps({"ref": "refs/heads/master", "object": {"sha": tip, "type": "commit", **o}}).encode(), {}
        for name, answer in {"401": (401, b'{"message": "Bad credentials"}', {}), "404": (404, b"{}", {}),
                             "500": (500, b"{}", {}), "204": (204, b"", {}), "garbage": (200, b"<html>", {}),
                             "redirect": (302, b"", {"Location": "http://evil.example.invalid/steal"}),
                             "a list": (200, b"[]", {}), "a tag object": ref(type="tag"), "a short sha": ref(sha=tip[:12]),
                             "another ref": (200, json.dumps({"ref": "refs/heads/master2", "object": {"sha": tip, "type":
                                                                                                      "commit"}}).encode(), {})}.items():
            with self.subTest(name):
                self.api.answers[Api.REF] = answer
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn("unreadable now", err)
        self.api.master(tip)
        for name, rules, why in (("no ruleset", [], "no active deletion rule"),
                                 ("force push allowed", Api.PROTECTED[::2], "no active non_fast_forward rule"),
                                 ("no pull request", Api.PROTECTED[:2], "no active pull_request rule"),
                                 ("no code-owner review", Api.PROTECTED[:2] + [{"type": "pull_request", "ruleset_id": 7,
                                  "parameters": {**Api.PR, "require_code_owner_review": False}}], "code-owner review"),
                                 ("not a list", {"rules": []}, "unreadable now")):
            with self.subTest(name):
                self.api.master(tip, rules)
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn(why, err)
        self.api.master(tip)
        n = len(self.api.seen)
        self.assertIn("no token", self.main(env=self.run_env(GITHUB_TOKEN=""))[1])     # never sends `Bearer `
        self.assertEqual(len(self.api.seen), n)
        self.api.server_close()
        self.api.shutdown()
        self.assertEqual(self.main()[0], 1)                        # connection refused

    def test_verify_verdict_must_be_for_this_commit_state_and_statement(self):
        es, chain = self.entries(self.sha), self.chain(self.trusted)
        for bad in ("-", f"{self.frozen}:{M.state(es)}:{M.digest(chain[-1])}", f"{self.sha}:{'0' * 64}:{M.digest(chain[-1])}",
                    f"{self.sha}:{M.state(es)}:{M.digest(chain[0])}", f"{self.sha}:{M.state(es)}", "x"):
            with self.subTest(bad):
                self.assertIn("Ed25519 verdict", self.main(verified=bad)[1])

    def test_artifact_substitution(self):
        edits = {"swapped wheel": lambda d: (d / WHEEL).write_bytes(b"attacker"),
                 "extra file": lambda d: (d / "evil-0.whl").write_bytes(b"x"),
                 "sdist removed": lambda d: (d / SDIST).rename(self.elsewhere / SDIST),
                 "hidden file": lambda d: (d / ".x").write_bytes(b"x"),
                 "subdirectory": lambda d: (d / "sub").mkdir(),
                 "renamed": lambda d: (d / WHEEL).rename(d / f"aisef-{V}-py2-none-any.whl"),
                 "symlink to an identical copy": lambda d: ((d / WHEEL).rename(self.elsewhere / "w"),
                                                            (d / WHEEL).symlink_to(self.elsewhere / "w"))}
        for name, edit in edits.items():
            with self.subTest(name):
                self.elsewhere = tmp(self, "aisef-tpc-elsewhere-")
                (self.ws / "dist").rename(self.elsewhere / "dist")
                edit(self.fill(self.ws / "dist"))
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn("not exactly the signed artifacts", err)
        (self.ws / "dist").rename(tmp(self, "aisef-tpc-aside-") / "dist")
        self.assertEqual(self.main()[0], 1)                        # dist absent

    def test_R_CWD_the_workspace_holds_nothing_else(self):
        for extra in ("json", "bisect.py", ".github"):
            with self.subTest(extra):
                (self.ws / extra).mkdir()
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn("the workspace holds", err)
                (self.ws / extra).rename(tmp(self, "aisef-tpc-aside-") / extra)
        self.assertEqual(self.main()[0], 0)

    def test_version_and_identity_inputs(self):
        for version, sha in (("2.3.1", self.sha), (V, self.sha[:12]), (V, "HEAD"), (V, "--upload-pack=x"), (V, ""),
                             (V, self.frozen), ("２.３.０", self.sha)):
            with self.subTest((version, sha)):
                self.assertTrue(M.publish_problems(version, sha, self.gd, self.ws / "dist", f"{sha}:x", self.trusted))
        self.assertIsNone(M._STABLE.fullmatch("２.３.０"))          # CE-4: ASCII digits only

    def test_verify_command_reads_the_build_run_informatively_and_one_run_id_spelling(self):
        rc, err, out = self.main("verify")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, f"verified={self.token(self.sha, self.trusted)}\n")
        for bad in ("1_2345", "０42", "042", "-1", " 42", "0"):    # CE-3: the id download-artifact reads, one spelling
            with self.subTest(bad):
                rc, err, out = self.main("verify", run=bad)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("canonical", err)
        for name, run in {"another commit": {"head_sha": self.frozen, **M.BUILD},
                          "failed": {"head_sha": self.sha, **M.BUILD, "conclusion": "failure"},
                          "another workflow": {"head_sha": self.sha, **M.BUILD, "path": ".github/workflows/x.yml"}}.items():
            with self.subTest(name):
                self.assertIn("is not release.yml's successful tag push",
                              " ".join(self.verify(self.sha, run=run, root=self.trusted)[0]))


class TrustRootOnMaster(Release):
    """Owner ruling (G14): the owner's keys and signed statements on master are the only trust root — forged keys,
    forged, rolled-back or replayed statements, and a shallow master are refused; HOLD, lift and rotation work."""

    def setUp(self):
        super().setUp()
        self.sha = self.authorize()
        self.ok = self.grant(self.sha)
        self.bound = {"release": self.sha, "ledger_state": self.anchor()["state"]}

    def both(self, why: str, chain: list, keys=None) -> None:
        for leg in self.legs(self.sha, root=self.master(chain, keys=keys)):
            self.assertTrue(any(why in x for x in leg), leg)

    def test_the_owner_chain_passes(self):
        self.assertEqual(self.legs(root=self.master(self.ok)), ([], []))

    def test_key_file_changed_outside_an_owner_signed_statement(self):
        for name, keys in {"an attacker key added": [self.owner.pubkey_hex, self.attacker.pubkey_hex],
                           "replaced": [self.attacker.pubkey_hex], "emptied": []}.items():
            with self.subTest(name):
                self.both("is not the key set the owner's latest signed statement names", self.ok, keys=keys)

    def test_an_attacker_key_and_keys_supplied_by_the_environment(self):
        g, a = self.ok
        forged = [g, self.stmt(a["decision"], [g], key=self.attacker, keys=[self.attacker.pubkey_hex], **self.bound)]
        appended = self.ok + [self.stmt(a["decision"], self.ok, key=self.attacker, keys=[self.attacker.pubkey_hex], **self.bound)]
        with mock.patch.dict(os.environ, {k: json.dumps([self.attacker.pubkey_hex]) for k in ENV_ATTACK}):
            for chain in (forged, appended):
                with self.subTest(len(chain)):
                    v, p = self.legs(root=self.master(chain))
                    self.assertTrue(any(f"statement {len(chain)} is not signed by a key the owner trusted" in x for x in v), v)
                    self.assertTrue(any("not signed by a key the owner trusts now" in x for x in p), p)
            self.assertEqual(self.legs(root=self.master(self.ok)), ([], []))   # the environment changed nothing

    def test_unsigned_other_key_older_epoch_broken_chain_and_replay(self):
        g, a = self.ok
        body = {k: v for k, v in a.items() if k != "signature"}
        cases = {"unsigned": ([g, body], "statement 2 is not signed"),
                 "signed by another key": ([g, self.stmt(a["decision"], [g], key=self.attacker, **self.bound)],
                                           "statement 2 is not signed"),
                 "an older epoch": ([g, self.stmt(a["decision"], [g], epoch=1, **self.bound)], "is not epoch 2"),
                 "a broken previous digest": ([g, self.stmt(a["decision"], [g], prev="1" * 64, **self.bound)], "is not epoch 2"),
                 "reordered": ([a, g], "is not epoch 1"),
                 "an old authorization replayed after a HOLD": (
                     self.ok + [self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, self.ok), a], "is not epoch 4"),
                 "replayed onto another release": ([g, self.stmt(a["decision"], [g], release=self.frozen,
                                                                 ledger_state=self.bound["ledger_state"])],
                                                   "not the one the owner's anchor names now")}
        for name, (chain, why) in cases.items():
            with self.subTest(name):
                v, p = self.legs(root=self.master(chain))
                self.assertTrue(any(why in x for x in v), v)
                self.assertTrue(p or why == "statement 2 is not signed", p)     # signatures are verify's (needs: verify)

    def test_rollback_and_rewrite_on_master_are_refused_by_its_own_history(self):
        root = self.master(self.ok)
        held = self.ok + [self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, self.ok)]
        self.master(held, root=root)                                # the owner's HOLD
        self.master(self.ok, root=root)                             # a later commit restores the authorization
        v, _ = self.legs(root=root)
        self.assertTrue(any("does not extend: a rollback or a rewrite" in x for x in v), v)
        # TPC3: the commit graph is judged in verify only (the OIDC job holds one commit); publish needs its verdict
        self.assertIn("Ed25519 verdict", " ".join(self.publish(root=root, verified="")))
        deleted = self.master(held, root=self.master(self.ok))
        git(deleted, "rm", "-q", M.CHAIN_REL)
        self.master(None, root=deleted)                             # the statements deleted (tpc v1: anchor deleted)
        self.assertRaises(subprocess.CalledProcessError, self.verify, root=deleted)       # main: exit 1
        self.assertTrue(self.publish(root=deleted, verified="x"))
        shallow = tmp(self, "aisef-tpc-shallow-") / "trusted"
        git(self.src, "-c", "protocol.file.allow=always", "clone", "-q", "--depth", "1", (root / ".git").as_uri(), str(shallow))
        self.assertTrue(any("shallow" in x for x in self.legs(root=shallow)[0]))     # verify: no graph, refused

    def test_HOLD_then_a_signed_lift_and_rotation_by_owner_signed_statements(self):
        held = self.ok + [self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, self.ok)]
        root = self.master(held)
        self.assertTrue(all(self.legs(root=root)))
        lift = held + [self.stmt(self.ok[1]["decision"], held, **self.bound)]
        self.assertEqual(self.legs(root=self.master(lift, root=root)), ([], []))
        second = sign.generate()
        rotated = lift + [self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, lift, keys=[second.pubkey_hex])]   # signed by the old key
        sha = self.append(self.entry(self.want(), key=second))
        bound = {"release": sha, "ledger_state": self.anchor(sha)["state"]}
        chain = rotated + [self.stmt(self.entries(sha)[-1]["decision"], rotated, key=second, keys=[second.pubkey_hex], **bound)]
        self.assertEqual(self.legs(sha, root=self.master(chain, root=root)), ([], []))


# ------------------------------------------------------------------------------ the 26 prior forgery attacks
def forge_graph(root: pathlib.Path, commit: str, new_parent: str | None = None, new_tree: str | None = None) -> None:
    """Rewrite `commit`'s first parent and/or tree in the commit-graph file (prior harness toy_r3.forge_parent1)."""
    git(root, "commit-graph", "write", "--reachable")
    p = root / ".git/objects/info/commit-graph"
    b = bytearray(p.read_bytes())
    chunks = {}
    for i in range(b[6] + 1):
        cid, off = struct.unpack(">4sQ", b[8 + 12 * i: 20 + 12 * i])
        chunks[cid] = off
    oidl, cdat = chunks[b"OIDL"], chunks[b"CDAT"]
    oids = [bytes(b[oidl + 20 * i: oidl + 20 * i + 20]).hex() for i in range((cdat - oidl) // 20)]
    rec = cdat + 36 * oids.index(commit)
    if new_parent:
        b[rec + 20: rec + 24] = struct.pack(">I", oids.index(new_parent))
    if new_tree:
        b[rec: rec + 20] = bytes.fromhex(new_tree)
    p.chmod(0o644)
    p.write_bytes(bytes(b))


class PriorForgeries(Release):
    """The forgery attacks the earlier gate designs already held (A01-A60), re-run against the controller; the
    git-layer ones are planted in the repository the controller fetches from."""

    def test_A01_unsigned_owner_label_H01_and_A01b_absent_trust_inputs(self):
        e = {"seq": len(self.entries()) + 1, "id": "FORGED", "approver": "human:owner", "decision": self.want(),
             "subject_to": {"LEDGER_PREV_STATE": M.state(self.entries())}, "cost": "0"}
        sha = self.append(e)
        self.blocked("not signed by a trusted owner key", sha=sha, anchor=self.anchor())
        self.assertTrue(self.verify(sha, root=self.master(self.grant(sha), keys=[]))[0])     # no owner key on master
        self.assertTrue(self.publish(sha, root=self.master(None), verified=f"{sha}:x"))      # no trust root at all

    def test_A02_self_made_key_even_transported_by_a_variable_W1(self):
        """tpc v1: verify passed with the key a writer transported; now no variable is read, both legs refuse."""
        sha = self.append(self.entry(self.want(), key=self.attacker))
        with mock.patch.dict(os.environ, {k: json.dumps([self.attacker.pubkey_hex]) for k in ENV_ATTACK}):
            v, p = self.legs(sha)
        self.assertTrue(any("not signed by a trusted owner key" in x for x in v), v)
        self.assertTrue(any("not signed by a key the owner trusts now" in x for x in p), p)

    def test_A02b_keys_or_anchor_as_repository_content_are_never_read(self):
        sha = self.append(self.entry(self.want(), key=self.attacker))
        self.put("AISEF_OWNER_KEYS", json.dumps([self.attacker.pubkey_hex]))
        self.put(".github/anchor.json", json.dumps(self.anchor()))
        sha = self.commit("trust inputs as files")
        git(self.src, "tag", "anchor", sha)
        self.blocked("not", sha=sha, anchor={"seq": 15, "state": "0" * 64})

    def test_A03_a_self_computed_digest_is_not_a_signature_X1b(self):
        e = {"seq": len(self.entries()) + 1, "id": "X1b", "approver": "human:owner", "decision": self.want(),
             "subject_to": {"LEDGER_PREV_STATE": M.state(self.entries())}, "cost": "0"}
        d = ledger_digest.digest(e)
        sha = self.append({**e, "signature": {"key": sign.fingerprint(self.owner.pubkey_hex), "sig": d + d}})
        self.blocked("not signed by a trusted owner key", sha=sha, anchor=self.anchor())

    def test_A04_A05_signatures_for_another_purpose_or_malleated(self):
        base = self.entries()
        good = self.entry(self.want())
        L_ = 2 ** 252 + 27742317777372353535851937790883648493
        raw = bytes.fromhex(good["signature"]["sig"])
        mall = (raw[:32] + (int.from_bytes(raw[32:], "little") + L_).to_bytes(32, "little")).hex()
        for name, sig in {"no domain line": sign.sign(self.owner, ledger_digest.canonical(good)),
                          "the seal domain": sign.sign(self.owner, sign.FORMAT_ID.encode() + b"\n" + ledger_digest.canonical(good)),
                          "s+L": mall, "upper case": good["signature"]["sig"].upper(),
                          "leading space": " " + good["signature"]["sig"][1:]}.items():
            with self.subTest(name):
                self.write(base + [{**good, "signature": {**good["signature"], "sig": sig}}])
                sha = self.commit(name)
                self.blocked("not signed by a trusted owner key", sha=sha, anchor=self.anchor())

    def test_A06_unsigned_label_edited_after_signing(self):
        self.authorize()
        anchor = self.anchor()
        es = self.entries()
        es[-1]["approver"] = "human:attacker"
        self.write(es)
        sha = self.commit("edit approver")
        self.blocked("not the one the owner's anchor names now", sha=sha, anchor=anchor)
        self.blocked("not labelled the owner's ruling", sha=sha, anchor=self.anchor(sha))   # even re-anchored

    def test_A10_git_replace_in_the_source_is_not_fetched_nor_honoured(self):
        auth = self.authorize()
        anchor = self.anchor()
        self.put(STATUS, json.dumps({**READY, "OPEN_BLOCKERS": ["B1"]}) + "\n")
        x = self.commit("attacker: evidence changed")
        git(self.src, "replace", x, auth)
        self.assertIn('"OPEN_BLOCKERS": []', git(self.src, "cat-file", "blob", f"HEAD:{STATUS}"))   # live for plain git
        self.blocked("does not authorize exactly this release", sha=x, anchor=anchor)

    def _rollback(self) -> tuple[str, str, dict]:
        auth = self.authorize()
        hold = self.hold()
        anchor = self.anchor()
        self.write(self.entries()[:-1])
        return auth, hold, anchor

    def _hidden_hold(self, name: str) -> None:
        """An anchored HOLD hidden from plain git by a local object-layer forgery, then judged by the controller from
        GitHub's copy (publish refuses: not the anchored ledger) and from the forged repository itself (refused, or
        the fetch fails closed). verify has no anchor by design: the rollback's ledger is the owner's signed one."""
        auth, hold, anchor = self._rollback()
        y = self.commit("attacker: drop the HOLD")
        if name == "replace --graft":
            git(self.src, "replace", "--graft", y, auth)
        gh = self.github()                      # what the attacker can put on GitHub (replace refs too)
        if name == "grafts":
            (self.src / ".git/info").mkdir(exist_ok=True)
            (self.src / ".git/info/grafts").write_text(f"{y} {auth}\n", encoding="utf-8")
        elif name == "commit-graph":
            forge_graph(self.src, y, new_parent=auth)
        self.assertNotIn(hold, git(self.src, "rev-list", y).split())     # the forgery is live for plain git
        self.source = gh
        _, p = self.legs(y, anchor=anchor)
        self.assertTrue(any("not the one the owner's anchor names now" in x for x in p), p)
        self.source = None
        _, p = self.legs(y, anchor=anchor)
        self.assertTrue(p, "the upload would go ahead from the forged repository")

    def test_A11_grafts_hide_an_anchored_hold(self):
        self._hidden_hold("grafts")

    def test_A11b_replace_graft_hides_an_anchored_hold(self):
        self._hidden_hold("replace --graft")

    def test_A12_commit_graph_hides_an_anchored_hold(self):
        self._hidden_hold("commit-graph")

    def test_A12_commit_graph_cannot_change_the_rc_identity(self):
        self.authorize()
        self.source = self.github()
        forge_graph(self.src, self.rc, new_tree=git(self.src, "rev-parse", f"{self.frozen}^{{tree}}"))
        self.assertEqual(git(self.src, "log", "-1", "--format=%T", self.rc), git(self.src, "rev-parse", f"{self.frozen}^{{tree}}"))
        self.assertEqual(self.legs(), ([], []))             # the controller reads the objects, not a local graph
        self.source = None
        v, p = self.legs()
        self.assertTrue((v, p) == ([], []) or all("fail closed" in x or "CalledProcessError" in x for x in v + p), (v, p))

    def test_A13_A14_shallow_or_blobless_objects_fail_closed(self):
        sha = self.authorize()
        git(self.src, "config", "uploadpack.allowFilter", "true")
        for name, args in {"shallow": ["--depth", "1"], "blob:none": ["--filter=blob:none"], "tree:0": ["--filter=tree:0"]}.items():
            with self.subTest(name):
                gd = tmp(self, "aisef-tpc-partial-") / "rel.git"
                subprocess.run(["git", "init", "-q", "--bare", str(gd)], check=True, capture_output=True)
                subprocess.run(["git", f"--git-dir={gd}", "fetch", "-q", *args, self.src.as_uri(), sha], check=True,
                               capture_output=True)
                self.assertTrue(M.publish_problems(V, sha, gd, self.dist, f"{sha}:x", self.master(self.grant(sha))))

    def test_A20_G01_a_sibling_tag_without_the_anchored_hold(self):
        auth = self.authorize()
        self.hold()
        anchor = self.anchor()
        git(self.src, "checkout", "-q", "-b", "side", auth)
        self.put("README.md", "side\n")
        sha = self.commit("sibling")
        git(self.src, "tag", f"v{V}")
        self.blocked("not the one the owner's anchor names now", sha=sha, anchor=anchor)

    def test_A30_A31_A32_hold_deleted_truncated_or_merged_away(self):
        auth = self.authorize()
        self.hold()
        anchor = self.anchor()
        for name, edit in {"A30 HOLD deleted": lambda es: es[:-1], "A31 truncated": lambda es: es[:10]}.items():
            with self.subTest(name):
                self.write(edit(self.entries()))
                sha = self.commit(name)
                self.blocked("not the one the owner's anchor names now", sha=sha, anchor=anchor)
                git(self.src, "reset", "-q", "--hard", "HEAD~1")
        git(self.src, "checkout", "-q", "-b", "side", auth)
        self.put("README.md", "side\n")
        self.commit("side")
        git(self.src, "checkout", "-q", "master")
        git(self.src, "merge", "-q", "-s", "ours", "side", "-m", "merge side")
        self.put(L, git(self.src, "show", f"{auth}:{L}") + "\n")
        sha = self.commit("take the sibling's ledger")
        self.blocked("not the one the owner's anchor names now", sha=sha, anchor=anchor)

    def test_A33_A34_A35_A38_replay_other_version_old_rc_duplicate_seq(self):
        self.authorize()
        stale = self.entries()[-1]
        self.hold()
        anchor = self.anchor()
        sha = self.append(stale, "A33 replay")
        self.blocked("not the one the owner's anchor names now", sha=sha, anchor=anchor)
        self.blocked("signed for another position", sha=sha, anchor=self.anchor(sha))
        git(self.src, "reset", "-q", "--hard", "HEAD~1")
        base = self.entries()
        for name, decision in {"A34 2.2.0's authorization": self.want(VERSION="2.2.0"),
                               "another scope": self.want(SCOPE="testpypi:aisef"),
                               "another action": {**self.want(), "PRODUCTION_PUBLISH": "HOLD"},
                               "an unread condition": self.want(CONDITION="later"),
                               "evidence missing": self.want(EVIDENCE={FREEZE: self.want()["EVIDENCE"][FREEZE]})}.items():
            with self.subTest(name):
                self.write(base + [self.entry(decision, before=base)])
                sha = self.commit(name)
                self.blocked("does not authorize exactly this release", sha=sha, anchor=self.anchor(sha))
                git(self.src, "reset", "-q", "--hard", "HEAD~1")
        es = self.entries()
        dup = es[:5] + [dict(es[4])] + es[5:]
        self.write(dup)
        sha = self.commit("A38 duplicate seq")
        self.blocked("", sha=sha, anchor=anchor)
        git(self.src, "reset", "-q", "--hard", "HEAD~1")
        self.write(self.entries() + [self.entry(self.want())])
        self.put(f"{M.RELEASE_DIR}/V{V}-RC2-FREEZE.json", "{}\n")
        sha = self.commit("A35 RC1's authorization after RC2 was frozen")
        self.blocked("not the signed RC tree", sha=sha, anchor=self.anchor(sha))

    def test_A43_evidence_changed_after_the_authorization_both_legs(self):
        self.authorize()
        anchor = self.anchor()
        self.put(STATUS, json.dumps({**READY, "OPEN_BLOCKERS": ["B1"]}) + "\n")
        sha = self.commit("status changed")
        v, p = self.legs(sha, anchor=anchor)
        self.assertTrue(v and p, (v, p))

    def test_A44_A45_no_working_tree_is_ever_read(self):
        sha = self.authorize()
        self.put("aisef2/untracked.py", "import os\n")
        (self.src / ".git/info").mkdir(exist_ok=True)
        (self.src / ".git/info/exclude").write_text("aisef2/hidden.py\n", encoding="utf-8")
        self.put("aisef2/hidden.py", "import os\n")
        self.put("aisef2/core.py", "X = 99\n")
        git(self.src, "update-index", "--assume-unchanged", "aisef2/core.py")
        gd = self.fetched(sha)
        self.assertEqual(subprocess.run(["git", f"--git-dir={gd}", "rev-parse", "--is-bare-repository"], capture_output=True,
                                        text=True, encoding="utf-8").stdout.strip(), "true")
        self.assertEqual(M.blob(gd, sha, "aisef2/core.py"), b"X = 1\n")       # the committed bytes, nothing else
        self.assertEqual(self.legs(sha), ([], []))

    def test_A52_A60_malformed_ledger_statement_or_keys(self):
        """A60 on the master trust root: malformed statement fields (each re-signed by the owner) and key files."""
        sha = self.authorize()
        g, a = self.grant(sha)
        body = {k: v for k, v in a.items() if k != "signature"}
        for name, change in {"ledger_state upper case": {"ledger_state": a["ledger_state"].upper()},
                             "ledger_state missing": {"ledger_state": None}, "release short": {"release": sha[:12]},
                             "epoch true": {"epoch": True}, "epoch 2.0": {"epoch": 2.0}, "epoch '2'": {"epoch": "2"},
                             "keys a string": {"keys": "x"}, "decision missing": {"decision": {}}}.items():
            with self.subTest(statement=name):
                s = {k: v for k, v in {**body, **change}.items() if v is not None}
                s["signature"] = {"key": a["signature"]["key"], "sig": sign.sign(self.owner, M.message(s))}
                self.assertTrue(self.publish(sha, root=self.master([g, s])))
        for bad in ([self.owner.pubkey_hex.upper()], {"k": self.owner.pubkey_hex}, [], "x", [1]):
            with self.subTest(keys=bad):
                self.assertTrue(self.publish(sha, root=self.master([g, a], keys=bad)))
        es = self.entries()
        es[-1]["cost"] = "\ud800"
        self.put(L, json.dumps({**HISTORY, "entries": es}) + "\n")
        sha = self.commit("A52 lone surrogate")
        root = self.master(self.grant(sha, anchor={"seq": 15, "state": "0" * 64}))
        self.assertTrue(self.publish(sha, root=root, verified="x"))
        self.assertRaises(UnicodeEncodeError, self.verify, sha, root=root)

    def test_A21_A22_owner_ledger_on_a_sibling_with_other_content(self):
        auth = self.authorize()
        anchor = self.anchor()
        git(self.src, "checkout", "-q", "-b", "side", self.frozen)
        self.put("docs/x.md", "unreviewed\n")
        self.put("validation/qualification/release_rc.py", "def check(r): return []\ndef verify_dist(r, d): return []\n")
        self.put("aisef/__init__.py", "PAYLOAD = 1\n")
        self.put(L, git(self.src, "show", f"{auth}:{L}") + "\n")
        sha = self.commit("sibling: owner's exact ledger, neutered release_rc, payload")
        self.assertEqual(self.anchor(sha), anchor)
        v, p = self.legs(sha, anchor=anchor)
        for leg in (v, p):
            self.assertTrue(any("not the signed RC tree" in x and "docs/x.md" in x for x in leg), leg)


# ============================================================================== TPC3 (owner LIMITED GO 2026-12-02)
class _Master(CX2FreshAuthorityAtPublication):
    """The real main() harness (none of its tests re-run here) with helpers that shape master's commit graph."""

    def g(self, *args: str) -> str:
        return git(self.trusted, *args)

    def branch(self, name: str, base: str, chain=None, note: str | None = None) -> str:
        """A branch from `base` with one commit: `chain` as its statements (None: unchanged) and/or a docs note."""
        self.g("checkout", "-q", "-b", name, base)
        if note:
            (self.trusted / "docs.txt").write_text(note + "\n", encoding="utf-8")
        self.master(self.chain(self.trusted) if chain is None else chain, root=self.trusted)
        return self.tip()

    def merge(self, *heads: str, take: str | None = None, unrelated: bool = False) -> str:
        """A merge commit on master of `heads` (-s ours: master's tree), release-authority/ taken from `take` (a
        conflict resolved to that side): what a PR merged with "Create a merge commit" lands when its head is that."""
        self.g("checkout", "-q", "master")
        self.g("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", *(["--allow-unrelated-histories"] if unrelated
                                                                         else []), *heads)
        if take:
            self.g("checkout", take, "--", "release-authority")
        self.g("commit", "-q", "-m", "Merge pull request")
        self.api.master(self.tip())
        return self.tip()

    def legs2(self) -> tuple[tuple[int, str, str], tuple[int, str, str]]:
        """verify, then publish with exactly what verify printed ("-" when it printed nothing)."""
        v = self.main("verify")
        return v, self.main(verified=v[2].strip().removeprefix("verified=") if v[0] == 0 else "-")

    def refused(self, why: str, publish_why: str = "Ed25519 verdict") -> None:
        (vrc, verr, vout), (prc, perr, _) = self.legs2()
        self.assertEqual((vrc, vout, prc), (1, "", 1), verr + perr)
        self.assertIn(why, verr)
        self.assertIn(publish_why, perr)

    def use(self, sha: str) -> None:
        """The dispatch names release `sha`: its objects in rel.git, its release.yml run in the stand-in API."""
        self.gd.rename(tmp(self, "aisef-tpc-aside-") / "rel.git")
        M.fetch(sha, self.gd, self.src.as_uri())
        self.sha = sha
        self.api.answers[Api.RUN] = (200, json.dumps({"head_sha": sha, **M.BUILD}).encode(), {})

    def two_jobs(self, edit=None) -> tuple[tuple[int, str, str], tuple[int, str, str]]:
        """verify in its workspace (master's whole history); publish in a NEW workspace exactly as the OIDC job holds
        it: master's head by SHA at depth 1 without tags (actions/checkout@11bd7190, fetch-depth 1: `fetch --no-tags
        --prune --no-recurse-submodules --depth=1 origin +<sha>:refs/remotes/origin/master`), the release and RC
        commits by SHA (`fetch --shallow`) and dist; publish gets exactly verify's printed verdict."""
        v = self.main("verify")
        oidc = tmp(self, "aisef-tpc-oidc-")
        co = oidc / "trusted"
        co.mkdir()
        git(co, "init", "-q")
        git(co, "-c", "protocol.version=2", "fetch", "-q", "--no-tags", "--prune", "--no-recurse-submodules", "--depth=1",
            self.trusted.as_uri(), f"+{self.tip()}:refs/remotes/origin/master")
        git(co, "checkout", "-q", "-B", "master", "refs/remotes/origin/master")
        M.fetch(self.sha, oidc / "rel.git", self.src.as_uri(), shallow=True)
        self.fill(oidc / "dist")
        if edit:
            edit(oidc / "dist")
        with mock.patch.object(M, "ROOT", co):
            p = self.main(verified=v[2].strip().removeprefix("verified=") if v[0] == 0 else "-", ws=oidc)
        return v, p


for _n in [n for n in dir(CX2FreshAuthorityAtPublication) if n.startswith("test")]:
    setattr(_Master, _n, None)          # the parent's tests run in their own class


HOLD = {"PRODUCTION_PUBLISH": "HOLD", "VERSION": V}
ROLLBACK = "does not extend: a rollback or a rewrite"


class HistoryIntegrity(_Master):
    """Owner requirement 1: the complete commit graph and the statement transitions on EVERY parent edge (verify)."""

    def test_N5_a_HOLD_undone_by_a_merge_commit_is_refused(self):
        pre = self.tip()
        hold = self.say(HOLD)
        self.branch("side", pre, note="an unrelated change")
        self.merge("side", take="side")
        self.assertNotIn(hold, self.g("rev-list", "HEAD", "--", M.CHAIN_REL).split())   # tpc2's path-filtered view
        self.refused(ROLLBACK)

    def test_merge_s_ours_on_the_side_then_a_fast_forward(self):
        pre = self.tip()
        self.say(HOLD)
        self.branch("side", pre, note="x")
        self.g("merge", "-q", "-s", "ours", "-m", "take side's tree", "master")     # parents: side, master (HOLD)
        self.g("checkout", "-q", "master")
        self.g("merge", "-q", "--ff-only", "side")
        self.api.master(self.tip())
        self.refused(ROLLBACK)

    def test_sibling_merges_of_conflicting_owner_chains(self):
        chain, top, es = self.chain(self.trusted), self.tip(), self.entries(self.sha)
        again = self.stmt(es[-1]["decision"], chain, release=self.sha, ledger_state=M.state(es))
        self.branch("b1", top, chain + [self.stmt(HOLD, chain)])          # both owner-signed, the same epoch:
        self.branch("b2", top, chain + [again])                           # a HOLD and a re-authorization
        self.merge("b1", "b2", take="b2")
        self.refused(ROLLBACK)
        self.g("reset", "-q", "--hard", top)
        self.merge("b1", take="b1")                      # one sibling at a time: an extension, no conflict
        self.refused("not the one the owner's anchor names now", "not the one the owner's anchor names now")
        self.assertNotIn(ROLLBACK, self.main("verify")[1])

    def test_an_octopus_merge_hides_a_HOLD_in_its_third_parent(self):
        top, chain = self.tip(), self.chain(self.trusted)
        self.branch("s1", top, note="one")
        self.branch("held", top, chain + [self.stmt(HOLD, chain)])
        self.branch("s2", top, note="two")
        self.merge("s1", "held", take="s1")              # parents: master, s1, held; default simplification follows one
        self.assertEqual(len(self.g("rev-list", "--parents", "-1", "HEAD").split()), 4)
        self.refused(ROLLBACK)

    def test_N6_a_fake_genesis_merged_over_the_owners_chain_is_refused(self):
        aside = tmp(self, "aisef-tpc-aside-")
        self.trusted.rename(aside / "trusted")
        self.trusted.mkdir()
        self.g("init", "-q", "-b", "master")
        (self.trusted / "README").write_text("before release-authority/ existed\n", encoding="utf-8")
        self.master(None, root=self.trusted)
        pre = self.tip()
        self.master(self.grant(self.sha), root=self.trusted)
        self.api.master(self.tip())
        self.assertEqual(self.main()[0], 0)
        forged = self.append(self.entry(self.want(), key=self.attacker), "a writer's ledger head")
        self.use(forged)
        ak, es = [self.attacker.pubkey_hex], self.entries(forged)
        g = self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, [], key=self.attacker, keys=ak)
        a = self.stmt(es[-1]["decision"], [g], key=self.attacker, keys=ak, release=forged, ledger_state=M.state(es))
        self.branch("evil", pre, [g, a])
        self.merge("evil", take="evil")
        self.refused("not the genesis this controller pins", "not the genesis this controller pins")
        self.assertIn(ROLLBACK, self.main("verify")[1])
        self.g("reset", "-q", "--hard", "HEAD~1")        # the same, by a plain commit after the owner's genesis
        self.master([g, a], root=self.trusted)
        self.api.master(self.tip())
        self.refused("not the genesis this controller pins", "not the genesis this controller pins")

    def test_a_fake_genesis_before_the_owners_genesis_never_grants_and_blocks_nothing(self):
        aside = tmp(self, "aisef-tpc-aside-")
        self.trusted.rename(aside / "trusted")
        self.trusted.mkdir()
        self.g("init", "-q", "-b", "master")
        ak, es = [self.attacker.pubkey_hex], self.entries(self.sha)
        g = self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, [], key=self.attacker, keys=ak)
        self.master([g, self.stmt(es[-1]["decision"], [g], key=self.attacker, keys=ak, release=self.sha,
                                  ledger_state=M.state(es))], root=self.trusted)            # first on master: TOFU
        self.api.master(self.tip())
        self.refused("not the genesis this controller pins", "not the genesis this controller pins")
        self.master(self.grant(self.sha), root=self.trusted)                                 # the owner's genesis PR
        self.api.master(self.tip())
        (vrc, verr, _), (prc, perr, _) = self.legs2()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)

    def test_deleted_statements_are_refused(self):
        top, chain = self.tip(), self.chain(self.trusted)
        self.say(HOLD)
        self.branch("trunc", self.tip(), chain)                     # the HOLD statement deleted on a branch
        self.merge("trunc", take="trunc")
        self.refused(ROLLBACK)
        self.g("reset", "-q", "--hard", "HEAD~1")                   # master at the HOLD again
        self.g("rm", "-q", "-r", "release-authority")
        self.g("commit", "-q", "-m", "the trust root deleted")
        self.api.master(self.tip())
        self.assertEqual([r[0] for r in self.legs2()], [1, 1])      # no statements at the head: fail closed
        self.g("checkout", "-q", top, "--", "release-authority")
        self.g("commit", "-q", "-m", "the pre-HOLD statements re-added after the deletion")
        self.api.master(self.tip())
        self.refused(ROLLBACK)

    def test_deleted_ledger_entries_are_refused(self):
        self.hold()                                                  # the owner's signed HOLD entry in the ledger
        self.write(self.entries()[:-1])
        self.use(self.commit("attacker: the HOLD entry deleted"))    # the authorized ledger again, another commit
        self.assertEqual(M.state(self.entries(self.sha)), self.chain(self.trusted)[-1]["ledger_state"])
        self.refused("not the one the owner's anchor names now", "not the one the owner's anchor names now")

    def test_rewritten_history_a_force_push_fails_the_run_it_overtakes(self):
        v = self.main("verify")
        self.assertEqual(v[0], 0, v[1])
        flight, h1 = self.run_env(), self.tip()
        self.g("commit", "-q", "--amend", "-m", "rewritten (force push)")       # non-descendant of h1
        self.api.master(self.tip())
        self.g("checkout", "-q", h1)
        rc, err, _ = self.main(env=flight, verified=v[2].strip().removeprefix("verified="))
        self.assertEqual(rc, 1, err)
        self.assertIn("GITHUB_SHA", err)
        self.g("checkout", "-q", "master")
        rc, err, _ = self.main(verified=v[2].strip().removeprefix("verified="))   # a new attempt at the new head
        self.assertEqual(rc, 1, err)
        self.assertIn("Ed25519 verdict", err)

    def test_rewritten_history_with_another_root_is_refused(self):
        ak = [self.attacker.pubkey_hex]
        g = self.stmt({"PRODUCTION_PUBLISH": "HOLD"}, [], key=self.attacker, keys=ak)
        self.g("checkout", "-q", "--orphan", "rewrite")
        self.master([g], root=self.trusted)
        self.g("branch", "-q", "-f", "master", "rewrite")                       # master force-pushed to it
        self.g("checkout", "-q", "master")
        self.api.master(self.tip())
        self.refused("not the genesis this controller pins", "not the genesis this controller pins")

    def test_R_REWRITE_a_force_push_dropping_a_HOLD_is_bounded_by_the_ruleset(self):
        """Measured residual (DESIGN R-REWRITE): a rewrite that drops whole commits leaves no trace in the graph the
        controller can read. It needs a force push to master, which the verified non_fast_forward rule forbids; with
        that rule missing both legs refuse, with it present the in-code check cannot see the dropped HOLD."""
        h1 = self.tip()
        self.say(HOLD)
        self.g("reset", "-q", "--hard", h1)
        self.g("commit", "-q", "--allow-empty", "-m", "rewritten: the HOLD commit dropped")
        self.api.master(self.tip(), Api.PROTECTED[::2])
        self.assertIn("no active non_fast_forward rule", self.main()[1])
        self.api.master(self.tip())
        self.assertEqual([r[0] for r in self.legs2()], [0, 0])     # the residual: only GitHub's rule stops the push

    def test_replace_grafts_commit_graph_and_shallow_cannot_hide_a_HOLD_from_the_judgement(self):
        pre = self.tip()
        hold = self.say(HOLD)
        self.g("checkout", "-q", pre, "--", "release-authority")
        self.g("commit", "-q", "-m", "restore")
        restore = self.tip()
        self.api.master(restore)
        self.refused(ROLLBACK)
        info = self.trusted / ".git" / "info"
        info.mkdir(exist_ok=True)
        forgeries = {
            "grafts": (lambda: (info / "grafts").write_text(f"{restore} {pre}\n", encoding="utf-8"),
                       lambda: (info / "grafts").rename(tmp(self, "aisef-tpc-aside-") / "grafts")),
            "replace --graft": (lambda: self.g("replace", "--graft", restore, pre),
                                lambda: self.g("replace", "-d", restore)),
            "commit-graph": (lambda: forge_graph(self.trusted, restore, new_parent=pre),
                             lambda: (self.trusted / ".git/objects/info/commit-graph").rename(
                                 tmp(self, "aisef-tpc-aside-") / "commit-graph")),
        }
        for name, (plant, undo) in forgeries.items():
            with self.subTest(name):
                plant()
                self.assertNotIn(hold, self.g("rev-list", "HEAD").split())      # live for plain git
                self.refused(ROLLBACK)
                undo()
        (self.trusted / ".git" / "shallow").write_text(f"{restore}\n", encoding="utf-8")
        self.assertNotIn(hold, self.g("rev-list", "HEAD").split())
        self.refused("shallow: its history cannot be judged")


class RulesetAndEnvironmentAtRunTime(_Master):
    """Owner requirement 2 (N16): master's EFFECTIVE protection, both legs; the bypass GitHub shows this token is
    refusal-only, the bypass list itself an owner prerequisite (DESIGN)."""

    def pr(self, **over) -> dict:
        return {"type": "pull_request", "ruleset_id": 7, "parameters": {**Api.PR, **over}}

    def test_weaker_rulesets_of_each_kind_are_refused(self):
        d, n = Api.PROTECTED[:2]
        cases = {"no deletion rule": [n, self.pr()], "force push allowed": [d, self.pr()], "no pull request": [d, n],
                 "0 approvals (N16)": [d, n, self.pr(required_approving_review_count=0)],
                 "approvals as a string": [d, n, self.pr(required_approving_review_count="1")],
                 "approvals as a boolean": [d, n, self.pr(required_approving_review_count=True)],
                 "no code-owner review": [d, n, self.pr(require_code_owner_review=False)],
                 "stale approvals kept (N16)": [d, n, self.pr(dismiss_stale_reviews_on_push=False)],
                 "the last push not approved (N16)": [d, n, self.pr(require_last_push_approval=False)],
                 "parameters missing": [d, n, {"type": "pull_request", "ruleset_id": 7}],
                 "a parameter missing": [d, n, {"type": "pull_request", "ruleset_id": 7, "parameters": {
                     k: v for k, v in Api.PR.items() if k != "require_last_push_approval"}}],
                 "split over two rules": [d, n, self.pr(dismiss_stale_reviews_on_push=False),
                                          self.pr(require_last_push_approval=False)],
                 "no active rule (disabled or evaluate rulesets are not returned)": []}
        for name, rules in cases.items():
            for cmd in ("publish", "verify"):
                with self.subTest(name, cmd=cmd):
                    self.api.master(self.tip(), rules)
                    rc, err, out = self.main(cmd)
                    self.assertEqual((rc, out), (1, ""), err)
                    self.assertRegex(err, r"master has no active|master's pull requests do not require")

    def test_a_bypass_visible_to_the_token_is_refused_and_the_rest_fails_closed(self):
        seen = {"this token always": {"current_user_can_bypass": "always"},
                "this token exempt": {"current_user_can_bypass": "exempt"},
                "this token on pull requests": {"current_user_can_bypass": "pull_requests_only"},
                "a user": {"bypass_actors": [{"actor_id": 9, "actor_type": "User", "bypass_mode": "always"}]},
                "an app": {"bypass_actors": [{"actor_id": 15368, "actor_type": "Integration", "bypass_mode": "always"}]},
                "a deploy key": {"bypass_actors": [{"actor_id": None, "actor_type": "DeployKey", "bypass_mode": "always"}]},
                "the admin role always": {"bypass_actors": [{**M.BYPASS_OK[0], "bypass_mode": "always"}]},
                "the admin role exempt": {"bypass_actors": [{**M.BYPASS_OK[0], "bypass_mode": "exempt"}]},
                "the write role on pull requests": {"bypass_actors": [{**M.BYPASS_OK[0], "actor_id": 4}]},
                "the admin role and a user": {"bypass_actors": M.BYPASS_OK + [{"actor_id": 9, "actor_type": "User",
                                                                               "bypass_mode": "pull_request"}]}}
        for name, rs in seen.items():
            with self.subTest(name):
                self.api.answers[Api.RULESET] = (200, json.dumps({"id": 7, **rs}).encode(), {})
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn("ruleset 7 can be bypassed", err)
        for name, answer, rules in (("a rule without its ruleset", (200, b'{"id": 7}', {}), [{"type": "deletion"}]),
                                    ("the ruleset unreadable", (404, b"{}", {}), None),
                                    ("the ruleset not an object", (200, b"[]", {}), None)):
            with self.subTest(name):
                self.api.answers[Api.RULESET] = answer
                self.api.master(self.tip(), rules)
                rc, err, _ = self.main()
                self.assertEqual(rc, 1, err)
                self.assertIn("unreadable now", err)
        self.api.master(self.tip())
        for rs in ({"id": 7}, {"id": 7, "bypass_actors": []}, {"id": 7, "bypass_actors": M.BYPASS_OK,
                                                                "current_user_can_bypass": "never"}):
            with self.subTest(rs):
                self.api.answers[Api.RULESET] = (200, json.dumps(rs).encode(), {})
                self.assertEqual(self.main()[0], 0)        # nothing visible, or exactly DESIGN G1: no refusal


class WorkflowAndOwnersAtRunTime(_Master):
    """Owner requirements 2 and 3 at run time, both legs: master's head holds the reviewed controller workflow bytes
    (N17 closed without textual matching) and a CODEOWNERS that gives every path to the owner."""

    def test_any_other_workflow_byte_at_masters_head_is_refused(self):
        real = (WF / CONTROLLER).read_bytes().replace(b"\r\n", b"\n")
        check = WorkflowPolicy.CHECK.encode()
        for name, text in {"N17 tab shell on the check": real.replace(check, b'shell:\t"true {0}"\n        ' + check),
                           "a comment changed": real.replace(b"# Production", b"# production"),
                           "F1 NEL in a comment": real.replace(b"# Production", "# Pro\x85duction".encode()),
                           "F1 LS in a value": real.replace(b"name: pypi\n", "name: pypi\u2028x\n".encode()),
                           "F1 a lone CR": real.replace(b"needs: verify\n", b"needs: verify\r"),
                           "fetch-depth 0 in publish": real.replace(b"fetch-depth: 1", b"fetch-depth: 0"),
                           "a trailing newline": real + b"\n"}.items():
            with self.subTest(name):
                (self.trusted / M.WORKFLOW).write_bytes(text)
                self.g("commit", "-q", "-am", name)
                self.api.master(self.tip())
                self.refused("is not the reviewed workflow", "is not the reviewed workflow")
                self.g("reset", "-q", "--hard", "HEAD~1")
        self.g("rm", "-q", M.WORKFLOW)
        self.g("commit", "-q", "-m", "workflow deleted")
        self.api.master(self.tip())
        self.assertEqual([r[0] for r in self.legs2()], [1, 1])

    def test_codeowners_must_give_every_path_to_the_owner(self):
        for name, text in {"a writer owns the trust root": "* @o\nrelease-authority/ @writer\n",
                           "a co-owner": "* @o @writer\n", "only docs": "/docs/ @o\n", "empty": "# nothing\n",
                           "another owner": "* @writer\n"}.items():
            with self.subTest(name):
                (self.trusted / M.OWNERS).write_text(text, encoding="utf-8")
                self.g("commit", "-q", "-am", name)
                self.api.master(self.tip())
                self.refused("does not give every path", "does not give every path")
                self.g("reset", "-q", "--hard", "HEAD~1")
        self.api.master(self.tip())
        self.assertEqual([r[0] for r in self.legs2()], [0, 0])


class OidcJobFetchesOnlyWhatItNeeds(_Master):
    """Owner requirement 3: no fetch-depth 0 and no unrelated branch or tag object in the OIDC job."""

    def test_the_release_fetch_holds_exactly_the_release_and_rc_commits_by_sha(self):
        git(self.src, "tag", "-a", "-m", "writer", "v9", self.frozen)          # writer-pushed tags and branches
        git(self.src, "branch", "evil", self.rc)
        gd = tmp(self, "aisef-tpc-min-") / "rel.git"
        M.fetch(self.sha, gd, self.src.as_uri(), shallow=True)
        objects = M.git(gd, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)").decode()
        commits = {ln.split()[0] for ln in objects.splitlines() if ln.endswith(" commit")}
        self.assertEqual(commits, {self.sha, self.rc})
        self.assertNotIn(" tag", objects)
        self.assertEqual(M.git(gd, "for-each-ref").decode(), "")
        self.assertEqual(M.git(gd, "rev-parse", "--is-shallow-repository"), b"true\n")
        self.assertEqual(M.audit(gd, self.sha, V)[0], [])                       # and it is enough to audit
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(M.main(["fetch", self.sha, str(gd) + "2", "--all"]), 2)   # no other spelling

    def test_the_master_checkout_is_one_commit_by_sha_without_tags(self):
        self.g("tag", "-a", "-m", "writer", "v9", self.tip())
        self.g("branch", "evil", self.tip())
        self.g("update-ref", "refs/tags/HEAD", self.tip())
        co = tmp(self, "aisef-tpc-co-") / "trusted"
        co.mkdir()
        git(co, "init", "-q")
        git(co, "-c", "protocol.version=2", "fetch", "-q", "--no-tags", "--prune", "--no-recurse-submodules", "--depth=1",
            self.trusted.as_uri(), f"+{self.tip()}:refs/remotes/origin/master")
        git(co, "checkout", "-q", "-B", "master", "refs/remotes/origin/master")
        self.assertEqual(git(co, "for-each-ref", "--format=%(refname)").split(), ["refs/heads/master",
                                                                                  "refs/remotes/origin/master"])
        self.assertEqual(git(co, "rev-list", "--all").split(), [self.tip()])
        self.assertEqual(git(co, "tag"), "")


class BindingVerifyToPublish(_Master):
    """Owner requirement 3: publish recomputes from its own minimal data every digest verify emitted."""

    def test_every_component_of_the_binding_is_recomputed(self):
        rc, err, out = self.main("verify")
        self.assertEqual(rc, 0, err)
        token = out.strip().removeprefix("verified=")
        self.assertEqual(self.main(verified=token)[0], 0)
        parts = token.split(":")
        head, sha, st, dg, arts = parts
        es, chain = self.entries(self.sha), self.chain(self.trusted)
        other = {"another master head": (0, "1" * 40), "another release": (1, self.frozen),
                 "another ledger state": (2, "0" * 64), "another statement": (3, M.digest(chain[0])),
                 "another artifact set": (4, hashlib.sha256(M.canon({WHEEL: "0" * 64, SDIST: "0" * 64})).hexdigest())}
        forged = {name: ":".join(v if j == i else x for j, x in enumerate(parts)) for name, (i, v) in other.items()}
        forged["the tpc2 token"] = f"{sha}:{M.state(es)}:{M.digest(chain[-1])}"
        for name, bad in forged.items():
            with self.subTest(name):
                rc, err, _ = self.main(verified=bad)
                self.assertEqual(rc, 1, err)
                self.assertIn("is not for this master head, commit, ledger state, statement and artifact set", err)
        self.assertEqual((head, sha, st, dg), (self.tip(), self.sha, M.state(es), M.digest(chain[-1])))
        self.assertEqual(arts, hashlib.sha256(M.canon(es[-1]["decision"]["ARTIFACTS"])).hexdigest())

    def test_master_moved_between_verify_and_publish_and_a_substituted_artifact(self):
        token = self.main("verify")[2].strip().removeprefix("verified=")
        flight, old = self.run_env(), self.tip()
        (self.trusted / "README").write_text("x\n", encoding="utf-8")
        self.master(self.chain(self.trusted), root=self.trusted)               # an unrelated master commit
        self.api.master(self.tip())
        for attempt in ("approved after the move", "re-run", "retry"):
            with self.subTest(attempt):
                self.g("checkout", "-q", old)
                rc, err, _ = self.main(env=flight, verified=token)
                self.assertEqual(rc, 1, err)
                self.assertIn("stale", err)
        self.g("checkout", "-q", "master")
        self.assertIn("Ed25519 verdict", self.main(verified=token)[1])          # a run at the new head, the old verdict
        token = self.main("verify")[2].strip().removeprefix("verified=")
        self.assertEqual(self.main(verified=token)[0], 0)
        (self.ws / "dist" / WHEEL).write_bytes(b"attacker")
        rc, err, _ = self.main(verified=token)
        self.assertEqual(rc, 1, err)
        self.assertIn("not exactly the signed artifacts", err)
        self.assertIn("Ed25519 verdict", err)


class ValidControls(_Master):
    """The six valid controls (TPC2 REVIEW §4), each through the real main(): verify on master's whole history,
    publish in the OIDC job's own minimal workspace with verify's printed verdict (two_jobs)."""

    def test_1_authentic_authorized_publication(self):
        (vrc, verr, vout), (prc, perr, _) = self.two_jobs()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)
        self.assertEqual(vout, f"verified={self.token(self.sha, self.trusted)}\n")

    def test_2_HOLD_then_a_signed_lift(self):
        self.say(HOLD)
        self.assertEqual([r[0] for r in self.two_jobs()], [1, 1])
        self.lift()
        self.assertEqual([r[0] for r in self.two_jobs()], [0, 0])

    def test_3_HOLD_then_a_signed_lift_each_landed_by_a_merge_commit(self):
        for decision in (HOLD, None):
            chain, es = self.chain(self.trusted), self.entries(self.sha)
            s = self.stmt(decision, chain) if decision else self.stmt(es[-1]["decision"], chain, release=self.sha,
                                                                       ledger_state=M.state(es))
            self.g("checkout", "-q", "-B", "pr", self.tip())
            self.master(chain + [s], root=self.trusted)
            self.g("checkout", "-q", "master")
            self.g("merge", "-q", "--no-ff", "-m", "Merge pull request", "pr")
            self.api.master(self.tip())
            self.assertEqual([r[0] for r in self.two_jobs()], [1, 1] if decision else [0, 0])

    def test_4_key_rotation_end_to_end(self):
        second = sign.generate()
        self.say(HOLD, keys=[second.pubkey_hex])                         # signed by the old key
        sha = self.append(self.entry(self.want(), key=second), "ledger head by the new key")
        self.use(sha)
        es = self.entries(sha)
        self.say(es[-1]["decision"], key=second, keys=[second.pubkey_hex], release=sha, ledger_state=M.state(es))
        (vrc, verr, _), (prc, perr, _) = self.two_jobs()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)

    def test_5_an_unrelated_pr_merged_with_a_merge_commit(self):
        self.branch("pr", self.tip(), note="docs")
        self.g("checkout", "-q", "master")
        self.g("merge", "-q", "--no-ff", "-m", "Merge pull request", "pr")
        self.api.master(self.tip())
        (vrc, verr, _), (prc, perr, _) = self.two_jobs()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)

    def test_6_the_real_command_reads_master_rules_and_ruleset_with_the_token_never_echoed(self):
        (vrc, verr, _), (prc, perr, _) = self.two_jobs()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)
        reads = [(Api.REF, "Bearer t0k3n"), (Api.RULES, "Bearer t0k3n"), (Api.RULESET, "Bearer t0k3n")]
        self.assertEqual(self.api.seen, reads + [(Api.RUN, "Bearer t0k3n")] + reads)
        self.assertNotIn("t0k3n", verr + perr)

    def test_regressions_through_the_two_jobs_artifact_substitution_and_a_writer_signed_release(self):
        (vrc, _, _), (prc, perr, _) = self.two_jobs(lambda d: (d / WHEEL).write_bytes(b"attacker"))
        self.assertEqual((vrc, prc), (0, 1), perr)
        self.assertIn("not exactly the signed artifacts", perr)
        self.use(self.append(self.entry(self.want(), key=self.attacker), "a writer's ledger head"))
        (vrc, verr, _), (prc, perr, _) = self.two_jobs()
        self.assertEqual((vrc, prc), (1, 1), verr + perr)
        self.assertIn("not signed by a trusted owner key", verr)


# ============================================================================== H12 / E4 / as shipped (2026-12-02)
class GovernanceGuardCommand(unittest.TestCase):
    """REL-GOV-01 as the verify job runs it: the real main() and its two GET requests, against the 127.0.0.1 stand-in.
    Whatever it cannot read is a refusal (E4)."""

    ENV, POLICIES = "/repos/o/r/environments/pypi", "/repos/o/r/environments/pypi/deployment-branch-policies?per_page=100"
    GOOD = ({"name": "pypi", "can_admins_bypass": False,
             "protection_rules": [{"id": 1, "type": "required_reviewers", "prevent_self_review": True, "reviewers": [OWNER]},
                                  {"id": 2, "type": "branch_policy"}],
             "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}},
            {"total_count": 1, "branch_policies": [{"type": "branch", "name": "master"}]})

    def guard(self, env, policies, **environ) -> tuple[int, str]:
        api = Api(self)
        for path, doc in ((self.ENV, env), (self.POLICIES, policies)):
            api.answers[path] = doc if isinstance(doc, tuple) else (200, json.dumps(doc).encode(), {})
        out = io.StringIO()
        with mock.patch.object(G, "API", api.url), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t0k3n", **environ}, clear=True):
            rc = G.main()
        self.assertEqual(api.seen, [(self.ENV, "Bearer t0k3n"), (self.POLICIES, "Bearer t0k3n")][:len(api.seen)])
        self.assertNotIn("t0k3n", out.getvalue())
        return rc, out.getvalue()

    def test_the_owners_environment_passes_and_anything_else_or_unreadable_fails(self):
        env, pol = self.GOOD
        rc, out = self.guard(env, pol)
        self.assertEqual((rc, json.loads(out[:out.rindex("}") + 1])["verdict"]), (0, "PASS"), out)
        writer = {"type": "User", "reviewer": {"login": "writer", "id": 99}}
        refused = {"a writer reviews": ({**env, "protection_rules": [{**env["protection_rules"][0], "reviewers": [writer]}]}, pol),
                   "as measured on 2026-12-01 (no rule, any ref, admin bypass)": (
                       {"name": "pypi", "can_admins_bypass": True, "protection_rules": [], "deployment_branch_policy": None},
                       {"total_count": 0, "branch_policies": []}),
                   "the environment does not exist": ((404, b'{"message": "Not Found"}', {}), pol),
                   "the environment is not JSON": ((200, b"<html>", {}), pol),
                   "the environment is a list": ((200, b"[]", {}), pol),
                   "the policies are unreadable": (env, (500, b"{}", {})),
                   "the policies are a list": (env, (200, b"[]", {}))}
        for name, (e, p) in refused.items():
            with self.subTest(name):
                rc, out = self.guard(e, p)
                self.assertEqual(rc, 1, out)
                self.assertIn("REL-GOV-01 release governance: FAIL", out)
        self.assertEqual(self.guard(env, pol, GITHUB_REPOSITORY="")[0], 2)


class UnavailableObjectsFailClosed(_Master):
    """H12 (CE-1: tpc3 read a missing statements blob as "no chain", so a rollback over a HOLD published from a partial
    clone). A partial clone, or any commit, tree or blob missing from the judged master checkout, is a refusal: an
    unavailable object is never "no authority chain"; a path absent from a present tree still is."""

    def rollback(self) -> tuple[str, str]:
        """A linear rollback over the owner's HOLD, the earlier statements re-added as new bytes -> (pre, hold)."""
        pre, chain = self.tip(), self.chain(self.trusted)
        hold = self.say(HOLD)
        (self.trusted / M.CHAIN_REL).write_text(json.dumps({"statements": chain}, indent=3) + "\n", encoding="utf-8")
        self.g("commit", "-q", "-am", "restore the earlier statements, other bytes")
        self.api.master(self.tip())
        self.refused(ROLLBACK)                          # control: judged from the complete checkout
        return pre, hold

    def remote(self) -> pathlib.Path:
        """master as GitHub serves it: a bare copy of the trusted checkout that answers a filtered fetch."""
        gh = tmp(self, "aisef-tpc-github-") / "gh.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(self.trusted), str(gh)], check=True, capture_output=True)
        git(gh, "config", "uploadpack.allowFilter", "true")
        return gh

    def partial(self, gh: pathlib.Path, filt: str) -> None:
        """The trusted checkout replaced by a `--filter` clone of master (what a `filter:` checkout input gives)."""
        self.trusted.rename(tmp(self, "aisef-tpc-aside-") / "trusted")
        subprocess.run(["git", "-c", "protocol.file.allow=always", "clone", "-q", f"--filter={filt}", gh.as_uri(),
                        str(self.trusted)], check=True, capture_output=True)
        self.api.master(self.tip())

    def both(self) -> tuple[str, str]:
        (vrc, verr, vout), (prc, perr, _) = self.legs2()
        self.assertEqual((vrc, vout, prc), (1, "", 1), "PUBLISHES\n" + verr + perr)
        return verr, perr

    def test_a_partial_clone_is_refused_on_both_legs(self):
        pre, hold = self.rollback()
        gh = self.remote()
        for filt in ("blob:none", "tree:0", "tree:1", "blob:limit=1"):
            with self.subTest(filt):
                self.partial(gh, filt)
                seen = M.git(self.trusted / ".git", "cat-file", "--batch-check",
                             data=f"{hold}:{M.CHAIN_REL}\n{pre}:{M.CHAIN_REL}\n".encode()).decode()
                self.assertEqual(seen.count(" missing\n"), 2, seen)      # what tpc3 read as "no chain": live here
                self.assertEqual(self.g("rev-parse", "--is-shallow-repository"), "false")
                verr, perr = self.both()
                self.assertIn("is a partial clone", verr)
                self.assertIn("is a partial clone", perr)
                self.assertIn("is a partial clone", " ".join(M.history_problems(self.trusted / ".git")))

    def test_missing_packed_objects_without_any_partial_clone_mark_are_refused(self):
        self.rollback()
        self.partial(self.remote(), "blob:none")
        for key in self.g("config", "--local", "--name-only", "--list").split():
            if key == "extensions.partialclone" or key.endswith((".promisor", ".partialclonefilter")):
                self.g("config", "--unset-all", key)
        for mark in (self.trusted / ".git" / "objects" / "pack").glob("*.promisor"):
            mark.rename(tmp(self, "aisef-tpc-aside-") / mark.name)
        self.assertEqual(M.unavailable(self.trusted / ".git"), [])      # an ordinary repository, by every mark
        verr, perr = self.both()
        self.assertRegex(verr, r"misses [1-9][0-9]* object\(s\) of its own history")
        self.assertIn("Ed25519 verdict", perr)                          # the OIDC job publishes nothing without verify

    def test_a_deleted_commit_tree_or_blob_is_refused_and_restored_it_is_judged_again(self):
        pre, hold = self.rollback()
        gone = {"the HOLD's statements": self.g("rev-parse", f"{hold}:{M.CHAIN_REL}"),
                "the statements before the HOLD": self.g("rev-parse", f"{pre}:{M.CHAIN_REL}"),
                "the HOLD's release-authority tree": self.g("rev-parse", f"{hold}:{M.CHAIN_REL.split('/')[0]}"),
                "the HOLD's root tree": self.g("rev-parse", f"{hold}^{{tree}}"),
                "the HOLD commit": hold,
                "a blob every commit holds (CODEOWNERS)": self.g("rev-parse", f"{pre}:{M.OWNERS}")}
        for name, oid in gone.items():
            with self.subTest(name):
                loose = self.trusted / ".git" / "objects" / oid[:2] / oid[2:]
                aside = tmp(self, "aisef-tpc-aside-") / oid
                loose.rename(aside)                                     # moved aside, never deleted
                try:
                    verr, _ = self.both()
                    self.assertNotIn(ROLLBACK, verr)                    # nothing is judged from an incomplete store
                    self.assertRegex(verr, r"misses [1-9][0-9]* object\(s\) of its own history|fail closed")
                finally:
                    aside.rename(loose)
        self.refused(ROLLBACK)

    def test_an_unreadable_object_is_refused_and_restored_it_is_judged_again(self):
        """Present but damaged (empty, not zlib, truncated): cat-file answers `missing` for it too and rev-list
        --missing=print does not list it, so with only that check a rollback over the HOLD published (5 of 21 cases)."""
        pre, hold = self.rollback()
        gd, top = self.trusted / ".git", M.CHAIN_REL.split("/")[0]

        def oid(spec: str) -> str:
            return self.g("rev-parse", spec)

        targets = {"both historical statement blobs": (oid(f"{hold}:{M.CHAIN_REL}"), oid(f"{pre}:{M.CHAIN_REL}")),
                   "the HOLD's statements blob": (oid(f"{hold}:{M.CHAIN_REL}"),),
                   "both historical release-authority trees": (oid(f"{hold}:{top}"), oid(f"{pre}:{top}")),
                   "both historical root trees": (oid(f"{hold}^{{tree}}"), oid(f"{pre}^{{tree}}")),
                   "the HOLD commit": (hold,)}
        damage = {"empty": lambda b: b"", "not zlib": lambda b: b"not a zlib stream", "truncated": lambda b: b[:10]}
        for dname, dmg in damage.items():
            for tname, oids in targets.items():
                with self.subTest(f"{dname}: {tname}"):
                    moved = []
                    try:
                        for o in oids:
                            loose, aside = gd / "objects" / o[:2] / o[2:], tmp(self, "aisef-tpc-aside-")
                            loose.rename(aside / "intact")              # moved aside, never deleted
                            moved.append((aside, loose))
                            loose.write_bytes(dmg((aside / "intact").read_bytes()))
                        verr, _ = self.both()
                        self.assertNotIn(ROLLBACK, verr)                # nothing is judged from a damaged store
                        self.assertRegex(verr, r"holds objects git cannot read|misses [1-9][0-9]* object\(s\)|fail closed")
                    finally:
                        for aside, loose in moved:
                            loose.rename(aside / "damaged")
                            (aside / "intact").rename(loose)
        self.refused(ROLLBACK)

    def test_a_path_absent_from_a_present_tree_is_not_an_unavailable_object(self):
        self.trusted.rename(tmp(self, "aisef-tpc-aside-") / "trusted")
        self.trusted.mkdir()
        self.g("init", "-q", "-b", "master")
        (self.trusted / "README").write_text("before release-authority/ existed\n", encoding="utf-8")
        self.master(None, root=self.trusted)                            # commits whose trees hold no statements
        self.master(None, root=self.trusted)
        self.master(self.grant(self.sha), root=self.trusted)            # then the owner's genesis and authorization
        self.api.master(self.tip())
        (vrc, verr, _), (prc, perr, _) = self.legs2()
        self.assertEqual((vrc, prc), (0, 0), verr + perr)

    def test_draft_never_reads_an_unavailable_statement_file_as_no_statement_yet(self):
        """tpc3's draft answered any failed read with "no statement yet" and offered a second genesis (epoch 1)."""
        chain, gd = self.chain(self.trusted), self.trusted / ".git"
        self.assertEqual(M.draft(V, self.sha, self.gd, self.trusted)["statement_to_sign"]["epoch"], len(chain) + 1)
        for name, spec in {"the statements blob": f"HEAD:{M.CHAIN_REL}", "the release-authority tree":
                           f"HEAD:{M.CHAIN_REL.split('/')[0]}", "the root tree": "HEAD^{tree}"}.items():
            with self.subTest(name):
                oid = self.g("rev-parse", spec)
                loose, aside = gd / "objects" / oid[:2] / oid[2:], tmp(self, "aisef-tpc-aside-") / oid
                loose.rename(aside)
                try:
                    self.assertRaises(subprocess.CalledProcessError, M.draft, V, self.sha, self.gd, self.trusted)
                finally:
                    aside.rename(loose)
        self.partial(self.remote(), "blob:none")
        with self.assertRaisesRegex(ValueError, "is a partial clone"):
            M.draft(V, self.sha, self.gd, self.trusted)
        self.assertEqual(M.draft(V, self.sha, self.gd, self.master(None))["statement_to_sign"]["epoch"], 1)   # truly none


class PublishingStaysDisabledAsShipped(_Master):
    """This tree activates nothing: the shipped GENESIS is empty and master holds no release-authority/ file, so the
    controller refuses even a correctly signed owner chain until a reviewed PR lands the owner's genesis and pins it
    (that PR changes these two assertions on purpose)."""

    def test_the_shipped_controller_refuses_even_a_correct_owner_chain(self):
        self.assertIn('\nGENESIS = ""\n', CTRL.read_text(encoding="utf-8"))
        self.assertFalse((ROOT / M.CHAIN_REL.split("/")[0]).exists())
        self.assertEqual([r[0] for r in self.legs2()], [0, 0])          # control: the fixture's own genesis is pinned
        with mock.patch.object(M, "GENESIS", ""):                       # as shipped
            self.refused("not the genesis this controller pins", "not the genesis this controller pins")


if __name__ == "__main__":
    unittest.main()
