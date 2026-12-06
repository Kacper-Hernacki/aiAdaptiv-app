"""Step 14: encryption of stored secrets (Fernet, key derived from the secret key)."""

from __future__ import annotations

import pytest

from aiadaptiv import secrets as secret_box

KEY = "sk-proj-abcdefghijklmnop1234"


def test_round_trip():
    token = secret_box.encrypt(KEY, "server-secret")
    assert token != KEY and KEY not in token
    assert secret_box.decrypt(token, "server-secret") == KEY


def test_each_encryption_is_different():
    assert secret_box.encrypt(KEY, "server-secret") != secret_box.encrypt(KEY, "server-secret")


def test_wrong_secret_fails_closed():
    token = secret_box.encrypt(KEY, "server-secret")
    with pytest.raises(secret_box.SecretError) as err:
        secret_box.decrypt(token, "another-secret")
    assert KEY not in str(err.value) and token not in str(err.value)


@pytest.mark.parametrize("token", ["", "not-a-token", "gAAAAABtampered"])
def test_bad_token_fails_closed(token):
    with pytest.raises(secret_box.SecretError):
        secret_box.decrypt(token, "server-secret")


def test_tampered_token_fails_closed():
    token = secret_box.encrypt(KEY, "server-secret")
    tampered = token[:-6] + ("A" if token[-6] != "A" else "B") + token[-5:]
    with pytest.raises(secret_box.SecretError):
        secret_box.decrypt(tampered, "server-secret")


def test_missing_secret_key_or_value_refused():
    with pytest.raises(secret_box.SecretError):
        secret_box.encrypt(KEY, "")
    with pytest.raises(secret_box.SecretError):
        secret_box.encrypt("", "server-secret")


def test_default_secret_key_comes_from_settings():
    # conftest sets AIADAPTIV_SECRET_KEY=test-secret-key
    token = secret_box.encrypt(KEY)
    assert secret_box.decrypt(token, "test-secret-key") == KEY


def test_placeholder_secret_key_cannot_store_secrets():
    assert not secret_box.can_store_secrets(secret_box.INSECURE_DEFAULT_SECRET)
    assert secret_box.can_store_secrets("a-long-random-value")


def test_last4_and_scrub():
    assert secret_box.last4(KEY) == "1234"
    assert secret_box.last4("short") == ""  # never half of a short value
    text = f"401 from provider: invalid key {KEY} (key={KEY})"
    scrubbed = secret_box.scrub(text, KEY, None, "")
    assert KEY not in scrubbed and scrubbed.count("[secret]") == 2
