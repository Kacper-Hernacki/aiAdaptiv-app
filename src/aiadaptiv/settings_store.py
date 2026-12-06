"""Settings changed in the app, on top of the YAML policy and the environment.

The first-run wizard and the settings page write `AppSetting` rows; this
module is the only code that reads or writes them.

Keys
----
- `policy.admins | policy.domains | policy.budgets | policy.models`: policy
  fields that replace (admins: extend) the YAML ones; see
  `config.layer_policy`.
- `auth.oidc`: `{provider: {client_id, client_secret (Fernet token), tenant}}`.
- `secret.api_keys`: `{provider: {ciphertext, last4}}`.
- `setup.token_hash`: `{sha256}` of a generated setup code (never the code).
- `setup.completed`: `{admin_email, completed_at}`. Its primary key makes the
  claim a single insert: two concurrent claims cannot both succeed.

The effective policy
--------------------
`effective_policy(session, base)` is the one function every access decision
reads its policy from: retrieval clearance (`chat.answer`), upload levels,
model routing and budgets (`chat.answer`), `/api/me`, `/api/levels`,
`/api/models`, and `is_admin` and clearance at sign-in. A bad stored value
raises `PolicyError` (fail closed) instead of being skipped.

`effective_settings(session, base)` does the same for the environment
`Settings`: OIDC client ids/secrets from the database win over the
environment, and `auth_mode` becomes `oidc` once setup is done (dev login then
stays only when `AIADAPTIV_PUBLIC_URL` is a localhost origin).

Every read goes through `_rows`, one SELECT. Tests that run without a
database replace it (tests/conftest.py), which leaves the YAML policy and the
environment as they are.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets as pysecrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiadaptiv import secrets as secret_box
from aiadaptiv.auth import PROVIDERS, apply_stored_oidc, clean_email
from aiadaptiv.config import (
    OVERRIDABLE_FIELDS,
    ModelConfig,
    Policy,
    Settings,
    get_settings,
    is_loopback_origin,
    layer_policy,
)
from aiadaptiv.models import AppSetting, User
from aiadaptiv.users import get_or_create_user

log = logging.getLogger(__name__)

POLICY_PREFIX = "policy."
OIDC = "auth.oidc"
API_KEYS = "secret.api_keys"
SETUP_TOKEN_HASH = "setup.token_hash"
SETUP_DONE = "setup.completed"

# "Fast" models the wizard offers: provider -> label and default LiteLLM id.
FAST_PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {"label": "OpenAI", "model": "openai/gpt-4o-mini"},
    "anthropic": {"label": "Anthropic", "model": "anthropic/claude-haiku-4-5"},
    "mistral": {"label": "Mistral", "model": "mistral/mistral-small-latest"},
}
PRIVATE_MODEL_NAME = "private"
PRIVATE_LITELLM_MODEL = "ollama/qwen2.5:1.5b"
PRIVATE_API_BASE = "http://ollama:11434"


# ---- storage -----------------------------------------------------------------
def _rows(session: Session, keys: list[str]) -> dict[str, Any]:
    """`{key: value}` for the stored keys among `keys` (the only read path)."""
    statement = select(AppSetting.key, AppSetting.value).where(AppSetting.key.in_(keys))
    return {key: value for key, value in session.execute(statement).all()}


def get(session: Session, key: str, default: Any = None) -> Any:
    return _rows(session, [key]).get(key, default)


def put(session: Session, key: str, value: Any) -> None:
    """Insert or replace `key` (flushes; the caller commits)."""
    row = session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value  # always a new object, so the change is detected
        row.updated_at = datetime.now(UTC)
    session.flush()


def delete(session: Session, key: str) -> None:
    row = session.get(AppSetting, key)
    if row is not None:
        session.delete(row)
        session.flush()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ---- effective policy and settings -----------------------------------------------
def read_overrides(session: Session) -> dict[str, Any]:
    keys = [POLICY_PREFIX + name for name in OVERRIDABLE_FIELDS]
    return {k.removeprefix(POLICY_PREFIX): v for k, v in _rows(session, keys).items()}


def effective_policy(session: Session, base: Policy | None = None) -> Policy:
    """The YAML policy (`base`, default the configured one) with DB settings on top."""
    return layer_policy(base or get_settings().policy, read_overrides(session))


def set_policy_field(
    session: Session, field: str, value: Any, base: Policy | None = None
) -> Policy:
    """Store one overridable policy field after checking the result validates.

    Raises `PolicyError` (nothing stored) when the layered policy is invalid.
    """
    if field not in OVERRIDABLE_FIELDS:
        raise ValueError(f"not an overridable policy field: {field}")
    overrides = {**read_overrides(session), field: value}
    policy = layer_policy(base or get_settings().policy, overrides)
    put(session, POLICY_PREFIX + field, value)
    return policy


def effective_auth_mode(base: Settings, *, setup_done: bool) -> str:
    """`oidc` stays `oidc`. `dev` stays `dev` until setup is done; after that
    only while the app's public URL is a localhost origin."""
    if base.auth_mode != "dev":
        return "oidc"
    if not setup_done:
        return "dev"
    return "dev" if is_loopback_origin(base.public_url) else "oidc"


def effective_settings(session: Session, base: Settings | None = None) -> Settings:
    """`base` with the stored OIDC clients and the post-setup auth mode."""
    base = base or get_settings()
    stored = _rows(session, [OIDC, SETUP_DONE])
    settings = apply_stored_oidc(base, stored.get(OIDC) or {}, base.secret_key)
    mode = effective_auth_mode(base, setup_done=SETUP_DONE in stored)
    if mode != settings.auth_mode:
        settings = settings.model_copy(update={"auth_mode": mode})
    return settings


# ---- sign-in providers -------------------------------------------------------------
def oidc_entries(session: Session) -> dict[str, dict[str, Any]]:
    value = get(session, OIDC) or {}
    return {p: dict(value[p]) for p in PROVIDERS if isinstance(value.get(p), dict)}


def set_oidc(
    session: Session,
    provider: str,
    *,
    client_id: str,
    client_secret: str | None,
    tenant: str | None = None,
    secret_key: str | None = None,
) -> None:
    """Store a provider's client. `client_secret=None` keeps the stored secret."""
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}")
    entries = oidc_entries(session)
    entry: dict[str, Any] = {"client_id": client_id}
    if client_secret:
        entry["client_secret"] = secret_box.encrypt(client_secret, secret_key)
        entry["secret_last4"] = secret_box.last4(client_secret)
    elif provider in entries and entries[provider].get("client_secret"):
        entry["client_secret"] = entries[provider]["client_secret"]
        entry["secret_last4"] = entries[provider].get("secret_last4", "")
    else:
        raise ValueError("a client secret is required")
    if provider == "microsoft":
        entry["tenant"] = tenant or "common"
    entries[provider] = entry
    put(session, OIDC, entries)


def remove_oidc(session: Session, provider: str) -> None:
    entries = oidc_entries(session)
    if entries.pop(provider, None) is not None:
        put(session, OIDC, entries)


# ---- API keys ------------------------------------------------------------------------
def set_api_key(
    session: Session, provider: str, api_key: str, secret_key: str | None = None
) -> str:
    """Encrypt and store `api_key`; returns its last 4 characters."""
    if provider not in FAST_PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}")
    keys = dict(get(session, API_KEYS) or {})
    keys[provider] = {
        "ciphertext": secret_box.encrypt(api_key, secret_key),
        "last4": secret_box.last4(api_key),
    }
    put(session, API_KEYS, keys)
    return keys[provider]["last4"]


def remove_api_key(session: Session, provider: str) -> None:
    keys = dict(get(session, API_KEYS) or {})
    if keys.pop(provider, None) is not None:
        put(session, API_KEYS, keys)


def api_key_last4(session: Session) -> dict[str, str]:
    """`{provider: last4}` for every stored key (never the key)."""
    keys = get(session, API_KEYS) or {}
    return {p: str(v.get("last4", "")) for p, v in keys.items() if isinstance(v, dict)}


def get_api_key(session: Session, provider: str, secret_key: str | None = None) -> str | None:
    """The plaintext key for `provider`, None when none is stored.

    Raises `secrets.SecretError` when the stored key cannot be decrypted.
    """
    entry = (get(session, API_KEYS) or {}).get(provider)
    if not isinstance(entry, dict):
        return None
    return secret_box.decrypt(entry.get("ciphertext", ""), secret_key)


def api_key_for(session: Session, spec: ModelConfig, secret_key: str | None = None) -> str | None:
    """The key to send with a call to `spec` (None: the model needs no stored key)."""
    if not spec.api_key_ref:
        return None
    return get_api_key(session, spec.api_key_ref, secret_key)


def fast_model(provider: str, policy: Policy, litellm_model: str | None = None) -> dict[str, Any]:
    """The policy entry for a "fast" model: external, up to `internal`
    (level 1, or the highest level if the policy has only one), redaction on."""
    preset = FAST_PROVIDERS[provider]
    model = litellm_model or preset["model"]
    return {
        "name": model.split("/", 1)[-1],
        "litellm_model": model,
        "external": True,
        "max_level": min(1, policy.max_level),
        "api_key_ref": provider,
    }


def private_model(policy: Policy) -> dict[str, Any]:
    """The "private" model: the bundled Ollama, cleared for every level."""
    return {
        "name": PRIVATE_MODEL_NAME,
        "litellm_model": PRIVATE_LITELLM_MODEL,
        "api_base": PRIVATE_API_BASE,
        "external": False,
        "max_level": policy.max_level,
        "input_cost_per_1k": 0,
        "output_cost_per_1k": 0,
    }


# ---- first-run setup -------------------------------------------------------------------
class SetupError(Exception):
    """The setup claim was refused."""


class SetupAlreadyDone(SetupError):
    pass


class WrongSetupCode(SetupError):
    pass


class NoSetupCode(SetupError):
    """No code to compare with: AIADAPTIV_SETUP_TOKEN unset and none generated."""


def setup_completed(session: Session) -> bool:
    return SETUP_DONE in _rows(session, [SETUP_DONE])


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def generate_code() -> str:
    return pysecrets.token_urlsafe(18)  # 144 random bits, 24 characters


def ensure_setup_code(session: Session, settings: Settings) -> str | None:
    """At startup: while setup is pending and AIADAPTIV_SETUP_TOKEN is unset,
    generate a new code, store its hash (replacing an earlier one) and return
    it so the caller logs it once. Otherwise None."""
    if setup_completed(session) or settings.setup_token:
        return None
    code = generate_code()
    put(session, SETUP_TOKEN_HASH, {"sha256": hash_code(code), "created_at": _now_iso()})
    session.commit()
    return code


def check_code(session: Session, settings: Settings, code: str) -> bool:
    """Constant-time comparison of SHA-256 hashes. Raises `NoSetupCode`."""
    if settings.setup_token:
        expected = hash_code(settings.setup_token)
    else:
        stored = get(session, SETUP_TOKEN_HASH)
        expected = stored.get("sha256") if isinstance(stored, dict) else None
    if not expected:
        raise NoSetupCode("no setup code is available; restart the app to print one")
    return hmac.compare_digest(hash_code(code or "").encode(), str(expected).encode())


def claim_setup(session: Session, settings: Settings, code: str, admin_email: str) -> User:
    """Finish setup: the holder of the code becomes the first admin.

    One transaction (the caller rolls back on error): insert `setup.completed`
    (a second concurrent claim fails on its primary key and gets
    `SetupAlreadyDone`), add the email to the DB admins, drop the code hash,
    and create or update the user as an admin at the highest level (whoever
    has the setup code runs the server, so can already read everything).
    Commits on success.
    """
    email = clean_email(admin_email)  # AuthError (a ValueError-like refusal)
    if setup_completed(session):
        raise SetupAlreadyDone("setup is already complete")
    if not check_code(session, settings, code):
        raise WrongSetupCode("wrong setup code")
    try:
        with session.begin_nested():
            session.add(
                AppSetting(key=SETUP_DONE, value={"admin_email": email, "completed_at": _now_iso()})
            )
            session.flush()
    except IntegrityError as exc:
        raise SetupAlreadyDone("setup is already complete") from exc
    admins = [str(a) for a in get(session, POLICY_PREFIX + "admins") or []]
    put(session, POLICY_PREFIX + "admins", sorted(set(admins) | {email}))
    delete(session, SETUP_TOKEN_HASH)
    policy = effective_policy(session, settings.policy)
    user = get_or_create_user(session, email, None, "setup", policy)
    user.is_admin = True
    user.clearance = policy.max_level
    session.flush()
    session.commit()
    log.info("setup completed; first admin %s", email)
    return user


def announce_setup_code(settings: Settings) -> None:
    """Startup hook: log the setup code once while setup is pending."""
    from aiadaptiv.db import session_scope

    try:
        with session_scope() as session:
            if setup_completed(session):
                return
            code = ensure_setup_code(session, settings)
    except Exception as exc:  # database not ready: the wizard says so later
        log.warning("could not check the setup status (%s)", type(exc).__name__)
        return
    where = (settings.public_url or "") + "/setup"
    if code:
        log.warning(
            "aiAdaptiv is not set up yet. Open %s and enter this one-time setup code: %s",
            where,
            code,
        )
    else:
        log.warning(
            "aiAdaptiv is not set up yet. Open %s and enter the code from AIADAPTIV_SETUP_TOKEN.",
            where,
        )
