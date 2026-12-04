"""TEST-ONLY signing material for the signed scope approval (lane A, Owner ruling 2026-12-04, A-Q4): never a real key.

The seed is drawn from the OS CSPRNG when this module is imported, once per test process, and is written nowhere but
into a test's own temporary directory (`key_file`, for the `aisef bundle sign-scope` CLI). It is not a published test
vector and not a stored key, so no line of a test can be copied into a real script and sign anything. Every trust built
here names only this process's public key, under the identity the fixture already uses (human:fixture-owner,
human:test-operator, human:t, ...): one key under different names is fine, because each test builds its own trust.

Without the signing backend (`cryptography`), building the key's public half raises sign.SigningUnavailable: a test
that signs or authenticates then errors — it never passes unsigned."""

from __future__ import annotations

import base64
import json
import pathlib
import secrets
from typing import Mapping

from aisef2.app import scope_signature
from aisef2.app.bundle import Project
from aisef2.journal import sign

TEST_ONLY_SEED = secrets.token_bytes(32)    # TEST-ONLY: this process's throwaway key
APPROVER = "human:fixture-owner"
#: RFC 8410 PKCS#8 prefix of an Ed25519 private key (what `openssl genpkey -algorithm ed25519` writes before the seed)
_PKCS8 = bytes.fromhex("302e020100300506032b657004220420")


def keypair() -> sign.Keypair:
    return sign.Keypair(TEST_ONLY_SEED)


def public_key() -> str:
    """The TEST-ONLY key's public half, 64 hex (needs the backend)."""
    return keypair().pubkey_hex


def signed(doc: Mapping, approver: str = APPROVER, at: float = 1) -> dict:
    """`doc` with its scope signed by the TEST-ONLY key as `approver` (`scope_signature.signed`)."""
    return scope_signature.signed(doc, approver, keypair(), int(at))


def trust(approver: str = APPROVER) -> scope_signature.Trust:
    """The trust anchor that holds the TEST-ONLY key under `approver`, as `--trusted-approver` gives it."""
    return scope_signature.trust_of([f"{approver}={public_key()}"])


def trusted(approver: str = APPROVER) -> list[str]:
    """The `--trusted-approver` arguments of `trust(approver)`, for a command line."""
    return ["--trusted-approver", f"{approver}={public_key()}"]


def claimed(doc: Mapping) -> str:
    try:
        return doc["scope_approval"]["payload"]["approver"]
    except (KeyError, TypeError):
        return APPROVER


def load(doc: Mapping, approver: str | None = None) -> Project:
    """`doc`'s project, authenticated under the TEST-ONLY key for `approver` (default: the approver its approval names)."""
    return scope_signature.load(doc, trust(approver or claimed(doc)))


def key_file(directory: pathlib.Path) -> pathlib.Path:
    """The TEST-ONLY key as `openssl genpkey -algorithm ed25519` writes it (PKCS#8 PEM), mode 0600, in `directory`."""
    path = pathlib.Path(directory) / "TEST-ONLY-scope-key.pem"
    if path.exists():       # written before by this process: the same key
        return path
    body = base64.b64encode(_PKCS8 + TEST_ONLY_SEED).decode("ascii")
    path.touch(mode=0o600, exist_ok=False)
    path.write_text(f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----\n", encoding="ascii")
    return path


def read(path: pathlib.Path, approver: str | None = None) -> Project:
    """The project of the bundle file at `path`, authenticated as `load` does."""
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return scope_signature.read(path, trust(approver or claimed(data)))
