"""The signed scope approval's crypto half (lane A, Owner ruling 2026-12-04 §3, A-Q4: cryptographic signatures).

`bundle.load` checks a scope approval's shape and what it binds (bundle_hash, product_roots, the bundle format), with no
crypto. This module checks its Ed25519 SIGNATURE against the trust anchor the operator gives as values
(`--trusted-approver human:<name>=<public key>`, `trust_of`) and makes one (`signed`: `aisef bundle sign-scope`, the
demo's throwaway key, test fixtures). The curve is aisef2.journal.sign's, the only `cryptography` import; a key file is
parsed here with the standard library (RFC 8410 PKCS#8, unencrypted). Nothing `migrate` or `verify` reaches names this
module (validation/qualification/authority_limits.py).

What authentication here establishes, and what it does not:
- A bundle that `load` admits was signed, over exactly its content (every key but `scope_approval`) and its
  product_roots, by the key the operator's anchor holds under the name the approval states. A signature that does not
  verify, a key or a name the anchor does not hold, and a missing signing backend are refused, never accepted unsigned.
- The anchor is whatever the invoker passes, and this code runs in whatever interpreter the invoker starts. On a host
  where the developer sessions or the candidate's code ran as the same user, that user can choose both (pass a key of
  their own, or plant a `cryptography` that accepts anything in a path the interpreter reads). Authentication at run,
  grade, `--check` or lint time is then ADVISORY. The authoritative act is the Owner's own
  `aisef run --verify --trusted-approver <Owner key> --expect-anchor <anchor>` — for a grade, which has no `--verify`,
  the Owner's own `aisef grade` of the candidate — run from an account or host outside that boundary, with an
  interpreter that ignores the user site and the environment (`-I`, or a venv the developer cannot write) and aisef and
  cryptography where the developer cannot write. Every record and printed verdict names the key that was trusted
  (`key_fingerprint`, `trusted_by`), so a self-minted key is visible in it. Where the Owner's anchor value is kept (a
  store the developer cannot write; for CI, a protected location) is not decided by this code: a verdict computed inside
  the developer's boundary does not meet the ruling's custody requirement, whatever it prints.
- What is authenticated is the bundle, its product_roots included, not what a run delivers (cli.ROOTS_NOT_CHECKED)."""

from __future__ import annotations

import base64
import dataclasses
import os
import pathlib
from typing import Mapping

from aisef2.app import bundle as B
from aisef2.journal import sign
from aisef2.product.contract import canonical

#: RFC 8410 OneAsymmetricKey v1 for Ed25519, up to the 32-byte seed (what `openssl genpkey -algorithm ed25519` writes)
_PKCS8_ED25519 = bytes.fromhex("302e020100300506032b657004220420")
#: the y encodings (sign bit cleared) of the 8 small-order points of edwards25519, and the non-canonical y = p and
#: y = p + 1: a signature anyone can build from public data verifies under such a key (libsodium's has_small_order list)
_SMALL_ORDER = frozenset((
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0100000000000000000000000000000000000000000000000000000000000000",
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
    "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    "edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    "eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"))
NO_TRUST = ("no trust anchor: name the approvers whose scope signature you accept (`--trusted-approver "
            "human:<name>=<public key>`, a value kept where the developer cannot write)")


class ScopeUnauthenticated(B.BundleError):
    """The bundle's scope approval binds it, and its signature is not shown to be a trusted human's: refused. Not a
    ScopeUnapproved: `except ScopeUnapproved` means "every other check held", which an untrusted signature is not."""


@dataclasses.dataclass(frozen=True)
class Trust:
    keys: Mapping[str, tuple[str, str]]     # key fingerprint -> (approver, public key hex)
    source: str                             # the anchor, as records name it


def message(payload: Mapping) -> bytes:
    """The exact bytes an approver signs: the payload format id, a line feed, the payload's canonical JSON (UTF-8)."""
    return B.SCOPE_FORMAT.encode("ascii") + b"\n" + canonical(payload).encode("utf-8")


def _small_order(pub: str) -> bool:
    y = bytearray.fromhex(pub)
    y[31] &= 0x7f
    return bytes(y).hex() in _SMALL_ORDER


def trust_of(values) -> Trust:
    """The trust anchor as the operator gives it: each value `human:<name>=<64 lowercase hex: the raw Ed25519 public
    key>` (`--trusted-approver`, repeatable). A value, never a path: it is read from no file. One key, one name; one
    name, one key; a small-order key (under which anyone can forge) is no key."""
    if not values:
        raise B.BundleError(NO_TRUST)
    keys: dict[str, tuple[str, str]] = {}
    for v in values:
        name, eq, pub = v.rpartition("=") if isinstance(v, str) else ("", "", "")
        if not eq:
            raise B.BundleError(f"--trusted-approver {v!r}: human:<name>=<64 lowercase hex public key>")
        try:
            fpr = sign.fingerprint(pub)
        except ValueError as e:
            raise B.BundleError(f"--trusted-approver {name!r}: {e}") from None
        if _small_order(pub):
            raise B.BundleError(f"--trusted-approver {name!r}: a small-order public key, under which anyone can forge a "
                                "signature: not a key")
        B.ScopeApproval.parse({"payload": {"format": B.SCOPE_FORMAT, "bundle_format": "", "bundle_hash": "0" * 64,
                                           "product_roots": ["x"], "approver": name, "key_fingerprint": fpr,
                                           "approved_at": 0}, "signature": "0" * 128})     # the approver-name rule
        if fpr in keys:
            raise B.BundleError(f"--trusted-approver: the public key {fpr[:16]} is given twice (one key, one name)")
        if any(n == name for n, _ in keys.values()):
            raise B.BundleError(f"--trusted-approver: {name!r} is given with two keys (one name, one key)")
        keys[fpr] = (name, pub)
    return Trust(keys, "--trusted-approver " + ", ".join(f"{n} (key {f[:16]})" for f, (n, _) in keys.items()))


def _authenticate(project: B.Project, trust: Trust) -> B.Project:
    """`project` (from `bundle.load`, which checked what its approval binds) with `scope_trusted_by` set, when the
    approval's key is in `trust` under the approval's approver and its signature verifies. Refused otherwise —
    including when the signing backend is missing (never accepted unsigned)."""
    a = project.scope_approval
    if a is None:
        raise ScopeUnauthenticated(f"the bundle carries no scope approval (a bundle of {B.FORMAT_1} is read for "
                                   "identity only)")
    entry = trust.keys.get(a.key_fingerprint)
    if entry is None:
        raise ScopeUnauthenticated(f"the scope approval is signed by key {a.key_fingerprint[:16]}, which the trust "
                                   f"anchor ({trust.source}) does not hold")
    if entry[0] != a.approver:
        raise ScopeUnauthenticated(f"the trust anchor names key {a.key_fingerprint[:16]} {entry[0]!r}; the approval "
                                   f"claims {a.approver!r}")
    try:
        ok = sign.verify(entry[1], message(a.payload()), a.signature)
    except sign.SigningUnavailable as e:
        raise ScopeUnauthenticated(f"the scope approval's signature cannot be verified: {e}") from None
    if not ok:
        raise ScopeUnauthenticated(f"the scope approval's signature by {a.approver!r} does not verify for this bundle")
    return dataclasses.replace(project, scope_trusted_by=trust.source)


def load(data: Mapping, trust: Trust) -> B.Project:
    """The project `data` describes (`bundle.load`), its scope approval authenticated under `trust`."""
    return _authenticate(B.load(data), trust)


def read(path, trust) -> B.Project:
    """The project of the bundle file at `path` (`bundle.read`), its scope approval authenticated under `trust`: a Trust,
    or the operator's `--trusted-approver` values, parsed (`trust_of`) once the bundle has loaded — a bundle that does
    not hold is refused for what it is before an anchor is asked for."""
    project = B.read(path)
    return _authenticate(project, trust if isinstance(trust, Trust) else trust_of(trust))


def unsigned(bundle: Mapping) -> dict:
    """`bundle` without its scope approval, when every other check of `load` holds — its contracts approved: the
    document a scope signature is made over (whatever approval it carried, by any key, is dropped)."""
    if not isinstance(bundle, Mapping) or bundle.get("format") != B.FORMAT:
        raise B.BundleError(f"not a project bundle of format {B.FORMAT} (a bundle of {B.FORMAT_1}: `aisef bundle "
                            "migrate` it first)")
    doc = {**dict(bundle), "scope_approval": None}
    try:
        B.load(doc)
    except B.ScopeUnapproved:   # raised last, every other check held
        pass
    return doc


def signed(bundle: Mapping, approver: str, keypair: sign.Keypair, at: int) -> dict:
    """`bundle` with `approver`'s scope approval signed by `keypair`: every key of `unsigned(bundle)` but the approval
    bound (bundle_hash), product_roots explicitly. The result is authenticated under the signer's own key before it is
    returned."""
    doc = unsigned(bundle)
    try:
        pub = keypair.pubkey_hex
    except sign.SigningUnavailable as e:
        raise B.BundleError(f"the scope cannot be signed: {e}") from None
    payload = {"format": B.SCOPE_FORMAT, "bundle_format": B.FORMAT, "bundle_hash": B.bundle_hash(doc),
               "product_roots": list(doc["product_roots"]), "approver": approver,
               "key_fingerprint": sign.fingerprint(pub), "approved_at": at}
    B.ScopeApproval.parse({"payload": payload, "signature": "0" * 128})     # the approver and approved_at rules first
    doc["scope_approval"] = {"payload": payload, "signature": sign.sign(keypair, message(payload))}
    load(doc, Trust({payload["key_fingerprint"]: (approver, pub)}, "the signer's own key"))
    return doc


def read_key(path: pathlib.Path) -> sign.Keypair:
    """An Ed25519 private key file (PKCS#8 PEM, unencrypted: `openssl genpkey -algorithm ed25519`); on POSIX readable by
    its owner only. Its bytes are never copied, logged or echoed; a refusal names the file and the reason, never its
    content."""
    try:
        st = os.stat(path)
        text = pathlib.Path(path).read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError) as e:
        raise B.BundleError(f"the key {path} cannot be read ({type(e).__name__})") from None
    if os.name != "nt" and st.st_mode & 0o077:
        raise B.BundleError(f"the key {path} is readable or writable by group or others (chmod 600 it)")
    lines = text.strip().splitlines()
    if len(lines) < 3 or lines[0] != "-----BEGIN PRIVATE KEY-----" or lines[-1] != "-----END PRIVATE KEY-----":
        raise B.BundleError(f"the key {path} is not an unencrypted PKCS#8 PEM private key")
    try:
        der = base64.b64decode("".join(lines[1:-1]), validate=True)
    except ValueError:
        der = b""
    if len(der) != 48 or not der.startswith(_PKCS8_ED25519):
        raise B.BundleError(f"the key {path} is not an Ed25519 private key")
    return sign.Keypair(der[16:])
