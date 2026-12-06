"""Step 14: settings saved in the app, the effective policy, the setup claim.

Tests use `store_db`: the Postgres `db` fixture when it is reachable,
otherwise an in-memory SQLite database with the users, app_settings and
request_log tables (with SAVEPOINT support switched on), so they also run
without Postgres. The concurrent-claim test needs real concurrency and runs
against Postgres only.

`store_db`, `POLICY`, `SETUP_CODE` and `make_settings` are imported by the
other step 14 test modules.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, delete, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from aiadaptiv import secrets as secret_box
from aiadaptiv import settings_store as store
from aiadaptiv.config import Policy, PolicyError, Settings, layer_policy
from aiadaptiv.models import AppSetting, RequestLog, User
from aiadaptiv.users import get_or_create_user

SETUP_CODE = "correct-horse-battery-staple-42"

POLICY = Policy.model_validate(
    {
        "default_clearance": "public",
        "admins": ["owner@example.com"],
        "domains": {"example.com": "internal"},
        "models": [
            {
                "name": "local",
                "litellm_model": "mock/local",
                "external": False,
                "max_level": "restricted",
            }
        ],
    }
)


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "auth_mode": "dev",
        "setup_token": SETUP_CODE,
        "setup_announce": False,
        "secret_key": "test-secret-key",
        "microsoft_client_id": None,
        "microsoft_client_secret": None,
        "google_client_id": None,
        "google_client_secret": None,
        "public_url": None,
    }
    values.update(overrides)
    settings = Settings(**values)
    settings._policy = POLICY
    return settings


def sqlite_engine() -> Engine:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    # pysqlite's own transaction handling breaks SAVEPOINT; let SQLAlchemy
    # emit BEGIN itself (the recipe from the SQLAlchemy SQLite docs).
    @event.listens_for(engine, "connect")
    def _connect(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN")

    for table in (User.__table__, AppSetting.__table__, RequestLog.__table__):
        table.create(engine)
    return engine


@pytest.fixture
def store_db(request: pytest.FixtureRequest) -> Iterator[Session]:
    """Postgres `db` when reachable, else in-memory SQLite."""
    try:
        session: Session | None = request.getfixturevalue("db")
    except pytest.skip.Exception:
        session = None
    if session is not None:
        yield session
        return
    engine = sqlite_engine()
    with Session(engine, expire_on_commit=False) as sqlite_session:
        yield sqlite_session
    engine.dispose()


def _row(session: Session, key: str) -> Any:
    return session.scalar(select(AppSetting.value).where(AppSetting.key == key))


# ---------------------------------------------------------------------------
# Policy layering (no database)


def test_no_overrides_is_the_yaml_policy():
    assert layer_policy(POLICY, {}) is POLICY


def test_db_fields_replace_yaml_fields():
    layered = layer_policy(
        POLICY,
        {
            "domains": {"acme.com": 2},
            "budgets": {"per_user_monthly_usd": 1.5, "global_monthly_usd": 20},
        },
    )
    assert layered.domains == {"acme.com": 2}  # example.com is gone: DB wins
    assert layered.budgets.per_user_monthly_usd == 1.5
    assert layered.levels == POLICY.levels
    assert layered.models == POLICY.models


def test_admins_are_the_union_of_yaml_and_db():
    layered = layer_policy(POLICY, {"admins": ["New@Acme.com"]})
    assert layered.admins == ["new@acme.com", "owner@example.com"]


def test_db_models_replace_yaml_models_and_force_redaction():
    yaml_policy = POLICY.model_copy(
        update={"redaction": POLICY.redaction.model_copy(update={"enabled_for_external": False})}
    )
    fast = store.fast_model("openai", yaml_policy)
    layered = layer_policy(yaml_policy, {"models": [fast]})
    [model] = layered.models
    assert (model.name, model.external, model.max_level, model.api_key_ref) == (
        "gpt-4o-mini",
        True,
        1,
        "openai",
    )
    assert layered.level_name(model.max_level) == "internal"
    assert layered.redaction.enabled_for_external is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"domains": {"acme.com": 9}},  # no such level
        {"models": []},  # a policy needs a model
        {"levels": ["a", "b"]},  # level names are not editable in the app
    ],
)
def test_invalid_overrides_fail_closed(overrides):
    with pytest.raises(PolicyError):
        layer_policy(POLICY, overrides)


# ---------------------------------------------------------------------------
# Stored overrides


def test_empty_store_gives_the_yaml_policy(store_db):
    assert store.effective_policy(store_db, POLICY) == POLICY


def test_stored_field_overrides_yaml(store_db):
    store.set_policy_field(store_db, "domains", {"acme.com": 2}, POLICY)
    store_db.commit()
    policy = store.effective_policy(store_db, POLICY)
    assert policy.domains == {"acme.com": 2}
    assert POLICY.domains == {"example.com": 1}  # the YAML policy is untouched


def test_invalid_field_is_not_stored(store_db):
    with pytest.raises(PolicyError):
        store.set_policy_field(store_db, "domains", {"acme.com": 7}, POLICY)
    store_db.rollback()
    assert _row(store_db, "policy.domains") is None
    with pytest.raises(ValueError):
        store.set_policy_field(store_db, "levels", ["x"], POLICY)


def test_bad_stored_value_fails_closed(store_db):
    store.put(store_db, "policy.budgets", {"per_user_monthly_usd": "lots"})
    with pytest.raises(PolicyError):
        store.effective_policy(store_db, POLICY)


def test_domain_rule_applies_to_the_next_new_user(store_db):
    existing = get_or_create_user(store_db, "old@acme.com", None, "dev", POLICY)
    assert existing.clearance == 0  # default_clearance before the domain rule
    store.set_policy_field(store_db, "domains", {"acme.com": 2}, POLICY)
    store_db.commit()

    policy = store.effective_policy(store_db, POLICY)
    new = get_or_create_user(store_db, "new@acme.com", None, "dev", policy)
    assert new.clearance == 2
    again = get_or_create_user(store_db, "old@acme.com", None, "dev", policy)
    assert again.clearance == 0  # existing users keep their level


def test_db_admin_is_admin_at_next_sign_in(store_db):
    user = get_or_create_user(store_db, "pat@acme.com", None, "dev", POLICY)
    assert not user.is_admin
    store.set_policy_field(store_db, "admins", ["pat@acme.com"], POLICY)
    policy = store.effective_policy(store_db, POLICY)
    assert get_or_create_user(store_db, "pat@acme.com", None, "dev", policy).is_admin


# ---------------------------------------------------------------------------
# Effective settings: auth mode and stored OIDC clients


@pytest.mark.parametrize(
    ("mode", "public_url", "done", "expected"),
    [
        ("dev", None, False, "dev"),
        ("dev", None, True, "oidc"),
        ("dev", "https://kb.acme.com", True, "oidc"),
        ("dev", "http://localhost:3000", True, "dev"),
        ("dev", "http://127.0.0.1:8000", True, "dev"),
        ("oidc", "http://localhost:3000", False, "oidc"),
        ("oidc", None, True, "oidc"),
    ],
)
def test_effective_auth_mode(mode, public_url, done, expected):
    settings = make_settings(auth_mode=mode, public_url=public_url)
    assert store.effective_auth_mode(settings, setup_done=done) == expected


def test_stored_oidc_client_wins_over_environment(store_db):
    base = make_settings(google_client_id="env-id", google_client_secret="env-secret")
    store.set_oidc(
        store_db,
        "google",
        client_id="db-id.apps.googleusercontent.com",
        client_secret="db-google-secret",
        secret_key=base.secret_key,
    )
    store.set_oidc(
        store_db,
        "microsoft",
        client_id="ms-db-id",
        client_secret="db-ms-secret",
        tenant="11111111-2222-3333-4444-555555555555",
        secret_key=base.secret_key,
    )
    store_db.commit()
    stored = _row(store_db, "auth.oidc")
    assert "db-google-secret" not in str(stored) and "db-ms-secret" not in str(stored)

    settings = store.effective_settings(store_db, base)
    assert settings.google_client_id == "db-id.apps.googleusercontent.com"
    assert settings.google_client_secret == "db-google-secret"
    assert settings.microsoft_client_id == "ms-db-id"
    assert settings.microsoft_tenant == "11111111-2222-3333-4444-555555555555"
    assert settings.policy is POLICY  # the copy keeps the policy
    assert base.google_client_id == "env-id"  # the environment settings are untouched


def test_oidc_secret_kept_when_omitted_and_required_first_time(store_db):
    with pytest.raises(ValueError):
        store.set_oidc(store_db, "google", client_id="id-1", client_secret=None)
    store.set_oidc(
        store_db, "google", client_id="id-1", client_secret="first-secret", secret_key="k" * 32
    )
    store.set_oidc(store_db, "google", client_id="id-2", client_secret=None, secret_key="k" * 32)
    entry = store.oidc_entries(store_db)["google"]
    assert entry["client_id"] == "id-2"
    assert secret_box.decrypt(entry["client_secret"], "k" * 32) == "first-secret"


def test_undecryptable_oidc_secret_disables_the_provider(store_db):
    store.set_oidc(
        store_db, "google", client_id="db-id", client_secret="s3cret", secret_key="old-key"
    )
    base = make_settings(
        secret_key="new-key", google_client_id="env-id", google_client_secret="env-secret"
    )
    settings = store.effective_settings(store_db, base)
    assert settings.google_client_id is None and settings.google_client_secret is None


def test_setup_turns_auth_mode_to_oidc(store_db):
    base = make_settings()
    assert store.effective_settings(store_db, base).auth_mode == "dev"
    store.claim_setup(store_db, base, SETUP_CODE, "boss@acme.com")
    assert store.effective_settings(store_db, base).auth_mode == "oidc"
    local = make_settings(public_url="http://localhost:3000")
    assert store.effective_settings(store_db, local).auth_mode == "dev"


# ---------------------------------------------------------------------------
# API keys


def test_api_key_stored_encrypted_with_last4(store_db):
    key = "sk-test-1234567890abcdWXYZ"
    assert store.set_api_key(store_db, "openai", key, "test-secret-key") == "WXYZ"
    stored = _row(store_db, "secret.api_keys")
    assert key not in str(stored)
    assert store.api_key_last4(store_db) == {"openai": "WXYZ"}
    assert store.get_api_key(store_db, "openai", "test-secret-key") == key
    spec = Policy.model_validate({"models": [store.fast_model("openai", POLICY)]}).models[0]
    assert store.api_key_for(store_db, spec, "test-secret-key") == key
    with pytest.raises(secret_box.SecretError):
        store.get_api_key(store_db, "openai", "another-secret")
    store.remove_api_key(store_db, "openai")
    assert store.get_api_key(store_db, "openai", "test-secret-key") is None


def test_unknown_key_provider_refused(store_db):
    with pytest.raises(ValueError):
        store.set_api_key(store_db, "acme-ai", "sk-123456789", "test-secret-key")


# ---------------------------------------------------------------------------
# Setup code and claim


def test_generated_code_is_stored_only_as_a_hash(store_db):
    settings = make_settings(setup_token=None)
    code = store.ensure_setup_code(store_db, settings)
    assert code and len(code) >= 20
    stored = _row(store_db, "setup.token_hash")
    assert code not in str(stored)
    assert stored["sha256"] == store.hash_code(code)
    assert store.check_code(store_db, settings, code)
    assert not store.check_code(store_db, settings, code + "x")
    assert not store.check_code(store_db, settings, "")


def test_a_new_startup_replaces_the_generated_code(store_db):
    settings = make_settings(setup_token=None)
    first = store.ensure_setup_code(store_db, settings)
    second = store.ensure_setup_code(store_db, settings)
    assert first != second
    assert not store.check_code(store_db, settings, first)
    assert store.check_code(store_db, settings, second)


def test_env_token_is_used_and_nothing_is_stored(store_db):
    settings = make_settings()
    assert store.ensure_setup_code(store_db, settings) is None
    assert _row(store_db, "setup.token_hash") is None
    assert store.check_code(store_db, settings, SETUP_CODE)
    assert store.check_code(store_db, settings, f"  {SETUP_CODE}\n")  # pasted with spaces
    assert not store.check_code(store_db, settings, SETUP_CODE.upper())


def test_no_code_available(store_db):
    with pytest.raises(store.NoSetupCode):
        store.check_code(store_db, make_settings(setup_token=None), "anything")


def test_constant_time_comparison_is_used(store_db, monkeypatch):
    calls: list[tuple[Any, Any]] = []
    real = store.hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(store.hmac, "compare_digest", spy)
    store.check_code(store_db, make_settings(), "guess")
    [(given, expected)] = calls
    assert given == store.hash_code("guess").encode()
    assert expected == store.hash_code(SETUP_CODE).encode()


def test_claim_refused_with_wrong_code(store_db):
    with pytest.raises(store.WrongSetupCode):
        store.claim_setup(store_db, make_settings(), "wrong", "boss@acme.com")
    store_db.rollback()
    assert not store.setup_completed(store_db)
    assert store_db.scalar(select(User).where(User.email == "boss@acme.com")) is None


def test_claimant_becomes_first_admin(store_db):
    settings = make_settings(setup_token=None)
    code = store.ensure_setup_code(store_db, settings)
    user = store.claim_setup(store_db, settings, code, " Boss@Acme.com ")
    assert (user.email, user.is_admin, user.provider) == ("boss@acme.com", True, "setup")
    assert user.clearance == POLICY.max_level
    assert store.setup_completed(store_db)
    assert _row(store_db, "setup.token_hash") is None  # the code is spent
    assert "boss@acme.com" in store.effective_policy(store_db, POLICY).admins
    # Signing in again keeps admin (DB admins are part of the effective policy).
    policy = store.effective_policy(store_db, POLICY)
    assert get_or_create_user(store_db, "boss@acme.com", None, "google", policy).is_admin


def test_claim_once_only(store_db):
    store.claim_setup(store_db, make_settings(), SETUP_CODE, "boss@acme.com")
    with pytest.raises(store.SetupAlreadyDone):
        store.claim_setup(store_db, make_settings(), SETUP_CODE, "eve@evil.example")


def test_claim_insert_conflict_is_already_done(store_db, monkeypatch):
    """Two claims that both passed the "not done yet" check: the second insert
    of the `setup.completed` row fails, so only one claim wins."""
    store.claim_setup(store_db, make_settings(), SETUP_CODE, "boss@acme.com")
    monkeypatch.setattr(store, "setup_completed", lambda _session: False)
    with pytest.raises(store.SetupAlreadyDone):
        store.claim_setup(store_db, make_settings(), SETUP_CODE, "eve@evil.example")
    store_db.rollback()
    eve = store_db.scalar(select(User).where(User.email == "eve@evil.example"))
    assert eve is None
    assert "eve@evil.example" not in store.effective_policy(store_db, POLICY).admins


def test_claim_needs_an_email(store_db):
    from aiadaptiv.auth import AuthError

    with pytest.raises(AuthError):
        store.claim_setup(store_db, make_settings(), SETUP_CODE, "not-an-email")


@pytest.mark.db
def test_concurrent_claims_one_wins(db_engine):
    """Two sessions claim at the same moment against Postgres: exactly one wins."""
    settings = make_settings()
    emails = ["first@race.example", "second@race.example"]
    barrier = threading.Barrier(2)
    results: dict[str, str] = {}

    def claim(email: str) -> None:
        with Session(db_engine, expire_on_commit=False) as session:
            barrier.wait()
            try:
                store.claim_setup(session, settings, SETUP_CODE, email)
                results[email] = "won"
            except store.SetupAlreadyDone:
                session.rollback()
                results[email] = "already done"

    threads = [threading.Thread(target=claim, args=(e,)) for e in emails]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert sorted(results.values()) == ["already done", "won"]
        winner = next(e for e, r in results.items() if r == "won")
        with Session(db_engine) as session:
            admins = session.scalar(
                select(AppSetting.value).where(AppSetting.key == "policy.admins")
            )
            assert admins == [winner]
            loser = next(e for e in emails if e != winner)
            assert session.scalar(select(User).where(User.email == loser)) is None
    finally:
        with Session(db_engine) as session:
            session.execute(delete(AppSetting))
            session.execute(delete(User).where(User.email.in_(emails)))
            session.commit()
