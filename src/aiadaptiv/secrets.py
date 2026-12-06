"""Encryption for secrets stored in the database (API keys, OIDC client secrets).

Fernet (AES-128-CBC + HMAC-SHA256, from `cryptography`) with a key derived
from `AIADAPTIV_SECRET_KEY` by HKDF-SHA256 (fixed salt and context string, so
the same secret always gives the same key and a different secret a different
one). Changing `AIADAPTIV_SECRET_KEY` makes every stored secret unreadable:
`decrypt` then raises `SecretError` (fail closed) and the admin enters the
keys again.

Rules for callers:
- Store only `encrypt(...)` output; show only `last4(...)`.
- Never log a plaintext secret, never put one in an exception message or a
  `RequestLog` row. `scrub` removes a known secret from text that came from
  elsewhere (a provider's error message) before it is logged or returned.
"""

from __future__ import annotations

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_SALT = b"aiadaptiv/app-settings/v1"
_INFO = b"aiadaptiv fernet key for stored secrets"

# The placeholder in Settings; refusing it keeps a deployment that forgot to
# set a secret from storing keys anyone could decrypt.
INSECURE_DEFAULT_SECRET = "dev-insecure-change-me"


class SecretError(Exception):
    """A secret cannot be encrypted or decrypted (wrong or missing secret key)."""


def _secret_key(secret_key: str | None) -> str:
    if secret_key is None:
        from aiadaptiv.config import get_settings

        secret_key = get_settings().secret_key
    if not secret_key:
        raise SecretError("AIADAPTIV_SECRET_KEY is not set")
    return secret_key


def fernet_for(secret_key: str | None = None) -> Fernet:
    """The Fernet instance for `secret_key` (default: the configured one)."""
    material = _secret_key(secret_key).encode("utf-8")
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=_SALT, info=_INFO).derive(material)
    return Fernet(base64.urlsafe_b64encode(derived))


def can_store_secrets(secret_key: str | None = None) -> bool:
    """False while the app runs with the built-in placeholder secret key."""
    try:
        return _secret_key(secret_key) != INSECURE_DEFAULT_SECRET
    except SecretError:
        return False


def encrypt(plaintext: str, secret_key: str | None = None) -> str:
    if not isinstance(plaintext, str) or not plaintext:
        raise SecretError("nothing to encrypt")
    return fernet_for(secret_key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(token: str, secret_key: str | None = None) -> str:
    """Plaintext of `token`. Raises `SecretError` for a wrong key or a bad token."""
    if not isinstance(token, str) or not token:
        raise SecretError("no stored secret")
    try:
        return fernet_for(secret_key).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError) as exc:
        # The message says nothing about the token or the key.
        raise SecretError(
            "a stored secret cannot be decrypted (was AIADAPTIV_SECRET_KEY changed?)"
        ) from exc


def last4(secret: str) -> str:
    """The last four characters, the only part of a key the API ever returns."""
    return secret[-4:] if len(secret) >= 8 else ""


def scrub(text: str, *secrets: str | None) -> str:
    """`text` with every occurrence of each non-empty secret replaced."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[secret]")
    return text
