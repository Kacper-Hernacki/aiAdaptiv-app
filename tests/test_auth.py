"""Step 2: sign-in, users and clearance.

The OIDC tests run the real Authlib flow against a fake identity provider
served through an httpx MockTransport: discovery document, JWKS and token
endpoint are answered in-process and the ID token is signed with a test RSA
key, so signature, issuer, audience, nonce and state checks all run and no
request leaves the process.

Tests that store users use `users_db`: the Postgres `db` fixture when Postgres
is reachable, otherwise an in-memory SQLite database holding only the users
table, so they also run without Postgres.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from typer.testing import CliRunner

from aiadaptiv import cli_users
from aiadaptiv import db as kbdb
from aiadaptiv.app import create_app
from aiadaptiv.auth import (
    AuthError,
    build_oauth,
    claims_options,
    configured_providers,
    identity_from_claims,
    microsoft_issuer_valid,
    safe_next,
)
from aiadaptiv.config import Policy, Settings, parse_public_url
from aiadaptiv.deps import get_current_user
from aiadaptiv.models import AppSetting, User
from aiadaptiv.users import (
    get_or_create_user,
    get_user_by_email,
    resolve_clearance,
    set_clearance,
)

try:
    import httpx2 as httpx_mod  # what Authlib uses when installed
except ImportError:  # pragma: no cover
    import httpx as httpx_mod

TENANT_A = "11111111-2222-3333-4444-555555555555"
TENANT_B = "99999999-8888-7777-6666-555555555555"
MS_CLIENT = "ms-client-id"
GOOGLE_CLIENT = "google-client-id"

POLICY = Policy.model_validate(
    {
        "default_clearance": "public",
        "admins": ["Boss@Example.com"],
        "users": {"ceo@example.com": "restricted", "intern@example.com": "public"},
        "domains": {"example.com": "internal", "partner.org": "confidential"},
    }
)


# ---------------------------------------------------------------------------
# Fake identity providers
# ---------------------------------------------------------------------------


class FakeIdP:
    """Answers discovery, JWKS and token requests for both providers."""

    def __init__(self, key: RSAKey) -> None:
        self.key = key
        self.claims: dict[str, Any] = {}
        self.sign_with: RSAKey | None = None  # another key -> bad signature
        self.requests: list[str] = []
        self.token_bodies: list[dict[str, list[str]]] = []

    @staticmethod
    def metadata(provider: str) -> dict[str, Any]:
        if provider == "microsoft":
            base = "https://login.microsoftonline.com/common"
            issuer = "https://login.microsoftonline.com/{tenantid}/v2.0"
        else:
            base = "https://accounts.google.com"
            issuer = "https://accounts.google.com"
        return {
            "issuer": issuer,
            "authorization_endpoint": f"{base}/oauth2/v2.0/authorize",
            "token_endpoint": f"{base}/oauth2/v2.0/token",
            "jwks_uri": f"{base}/discovery/v2.0/keys",
            "userinfo_endpoint": f"{base}/userinfo",
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    def id_token(self) -> str:
        key = self.sign_with or self.key
        return jwt.encode({"alg": "RS256", "kid": "test-key"}, self.claims, key)

    def handler(self, request: Any) -> Any:
        url = str(request.url)
        self.requests.append(f"{request.method} {url}")
        provider = "microsoft" if "microsoftonline" in url else "google"
        if url.endswith("/.well-known/openid-configuration"):
            return httpx_mod.Response(200, json=self.metadata(provider))
        if url.endswith("/keys"):
            jwks = KeySet([self.key]).as_dict(private=False)
            return httpx_mod.Response(200, json=jwks)
        if url.endswith("/token") and request.method == "POST":
            body = parse_qs(request.content.decode())
            self.token_bodies.append(body)
            assert body["grant_type"] == ["authorization_code"]
            assert body["code"] == ["the-code"]
            return httpx_mod.Response(
                200,
                json={
                    "access_token": "access-token",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "id_token": self.id_token(),
                },
            )
        return httpx_mod.Response(404, json={"error": "unexpected request", "url": url})


@pytest.fixture(scope="module")
def idp_key() -> RSAKey:
    return RSAKey.generate_key(2048, parameters={"kid": "test-key"}, private=True)


@pytest.fixture
def idp(idp_key: RSAKey) -> FakeIdP:
    return FakeIdP(idp_key)


# ---------------------------------------------------------------------------
# Database and app fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def users_db(request: pytest.FixtureRequest) -> Iterator[Session]:
    """Postgres `db` when reachable, else in-memory SQLite with the users table."""
    try:
        session: Session | None = request.getfixturevalue("db")
    except pytest.skip.Exception:
        session = None
    if session is not None:
        yield session
        return
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)  # settings saved in the app (step 14)
    with Session(engine, expire_on_commit=False) as sqlite_session:
        yield sqlite_session
    engine.dispose()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "auth_mode": "oidc",
        "microsoft_client_id": MS_CLIENT,
        "microsoft_client_secret": "ms-secret",
        "google_client_id": GOOGLE_CLIENT,
        "google_client_secret": "google-secret",
    }
    values.update(overrides)
    settings = Settings(**values)
    settings._policy = POLICY
    return settings


@pytest.fixture
def make_app(users_db: Session, idp: FakeIdP) -> Callable[..., tuple[FastAPI, TestClient]]:
    clients: list[TestClient] = []

    def _make(**overrides: Any) -> tuple[FastAPI, TestClient]:
        settings = _settings(**overrides)
        app = create_app(settings)
        app.state.oauth = build_oauth(
            settings, client_kwargs={"transport": httpx_mod.MockTransport(idp.handler)}
        )

        def _session() -> Iterator[Session]:
            yield users_db

        app.dependency_overrides[kbdb.get_session] = _session

        @app.get("/_whoami")
        def whoami(user: User = Depends(get_current_user)) -> dict[str, Any]:
            return {"email": user.email, "clearance": user.clearance, "admin": user.is_admin}

        client = TestClient(app)
        clients.append(client)
        return app, client

    yield _make
    for client in clients:
        client.close()


def _ms_claims(upn: str | None = "alice@example.com", **extra: Any) -> dict[str, Any]:
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT_A}/v2.0",
        "tid": TENANT_A,
        "aud": MS_CLIENT,
        "sub": "ms-sub-1",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "name": "Alice Example",
        "preferred_username": upn,
    }
    if upn is None:
        del claims["preferred_username"]
    claims.update(extra)
    return claims


def _google_claims(email: str | None = "carol@partner.org", **extra: Any) -> dict[str, Any]:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": GOOGLE_CLIENT,
        "sub": "google-sub-1",
        "iat": now,
        "exp": now + 600,
        "email": email,
        "email_verified": True,
        "name": "Carol Partner",
    }
    if email is None:
        del claims["email"]
    claims.update(extra)
    return claims


def _start_login(
    client: TestClient, provider: str, params: dict[str, str] | None = None
) -> dict[str, str]:
    response = client.get(f"/login/{provider}", params=params, follow_redirects=False)
    assert response.status_code == 302, response.text
    query = {k: v[0] for k, v in parse_qs(urlparse(response.headers["location"]).query).items()}
    return query


def _oidc_login(
    client: TestClient,
    idp: FakeIdP,
    provider: str,
    claims: dict[str, Any],
    params: dict[str, str] | None = None,
) -> Any:
    query = _start_login(client, provider, params)
    idp.claims = {**claims, "nonce": query["nonce"]}
    return client.get(
        f"/auth/{provider}/callback",
        params={"code": "the-code", "state": query["state"]},
        follow_redirects=False,
    )


# ---------------------------------------------------------------------------
# Clearance resolution (no database)
# ---------------------------------------------------------------------------


def test_resolve_clearance_order():
    assert resolve_clearance(POLICY, "ceo@example.com") == 3  # users override beats domain
    assert resolve_clearance(POLICY, "intern@example.com") == 0  # override may also lower
    assert resolve_clearance(POLICY, "bob@example.com") == 1  # domain
    assert resolve_clearance(POLICY, "carol@partner.org") == 2  # domain
    assert resolve_clearance(POLICY, "eve@elsewhere.net") == 0  # default_clearance


def test_resolve_clearance_is_case_insensitive_and_exact_domain():
    assert resolve_clearance(POLICY, "  CEO@Example.COM ") == 3
    assert resolve_clearance(POLICY, "Bob@EXAMPLE.com") == 1
    # No subdomain or suffix matching.
    assert resolve_clearance(POLICY, "x@mail.example.com") == 0
    assert resolve_clearance(POLICY, "x@notexample.com") == 0


def test_resolve_clearance_with_example_policy():
    from aiadaptiv.config import get_settings

    policy = get_settings().policy
    assert resolve_clearance(policy, "ceo@example.com") == 3
    assert resolve_clearance(policy, "someone@example.com") == 1
    assert resolve_clearance(policy, "someone@gmail.com") == policy.default_clearance


# ---------------------------------------------------------------------------
# Claims -> identity (no database)
# ---------------------------------------------------------------------------


def test_google_identity_requires_verified_email():
    ident = identity_from_claims("google", _google_claims("Carol@Partner.org"))
    assert (ident.email, ident.name, ident.provider) == (
        "carol@partner.org",
        "Carol Partner",
        "google",
    )
    assert identity_from_claims("google", _google_claims(email_verified="true")).email
    for bad in (
        _google_claims(email_verified=False),
        _google_claims(email_verified="false"),
        {k: v for k, v in _google_claims().items() if k != "email_verified"},
        _google_claims(email=None),
        _google_claims(email="not-an-email"),
    ):
        with pytest.raises(AuthError):
            identity_from_claims("google", bad)


def test_microsoft_identity_email_then_preferred_username():
    assert identity_from_claims("microsoft", _ms_claims()).email == "alice@example.com"
    both = _ms_claims("upn@example.com", email="Mail@Example.com")
    assert identity_from_claims("microsoft", both).email == "mail@example.com"
    with pytest.raises(AuthError):
        identity_from_claims("microsoft", _ms_claims(upn=None))
    with pytest.raises(AuthError):
        identity_from_claims("microsoft", _ms_claims(xms_edov=False))
    assert identity_from_claims("microsoft", _ms_claims(xms_edov=True)).email


def test_microsoft_issuer_uses_token_tenant():
    good = f"https://login.microsoftonline.com/{TENANT_A}/v2.0"
    assert microsoft_issuer_valid({"tid": TENANT_A}, good)
    assert not microsoft_issuer_valid({"tid": TENANT_B}, good)
    assert not microsoft_issuer_valid({}, good)
    assert not microsoft_issuer_valid(
        {"tid": "common"}, "https://login.microsoftonline.com/common/v2.0"
    )
    assert not microsoft_issuer_valid(
        {"tid": TENANT_A}, "https://login.microsoftonline.com/{tenantid}/v2.0"
    )


def test_claims_options_pins_audience_and_single_tenant():
    opts = claims_options(_settings(), "microsoft")
    assert opts["aud"]["values"] == [MS_CLIENT]
    assert "tid" not in opts  # common: any tenant
    opts = claims_options(_settings(microsoft_tenant=TENANT_A.upper()), "microsoft")
    assert opts["tid"]["value"] == TENANT_A
    assert claims_options(_settings(), "google")["aud"]["values"] == [GOOGLE_CLIENT]


def test_configured_providers_need_id_and_secret():
    assert configured_providers(_settings()) == ["microsoft", "google"]
    assert configured_providers(_settings(google_client_secret=None)) == ["microsoft"]
    assert configured_providers(_settings(microsoft_client_id=None, google_client_id=None)) == []


# ---------------------------------------------------------------------------
# Login page, redirect, dev login gating
# ---------------------------------------------------------------------------


def test_login_page_lists_configured_providers(make_app):
    _, client = make_app(google_client_id=None)
    page = client.get("/login")
    assert page.status_code == 200
    assert 'href="/login/microsoft"' in page.text
    assert "/login/google" not in page.text
    assert 'action="/login/dev"' not in page.text  # oidc mode: no dev form


def test_login_page_in_dev_mode_shows_dev_form(make_app):
    _, client = make_app(auth_mode="dev", microsoft_client_id=None, google_client_id=None)
    page = client.get("/login")
    assert 'action="/login/dev"' in page.text
    assert client.get("/login/dev").status_code == 200


def test_unknown_or_unconfigured_provider_is_404(make_app):
    _, client = make_app(google_client_id=None)
    assert client.get("/login/github", follow_redirects=False).status_code == 404
    assert client.get("/login/google", follow_redirects=False).status_code == 404
    assert client.get("/auth/google/callback?code=x&state=y").status_code == 404


def test_login_redirects_to_microsoft_with_state_and_nonce(make_app, idp):
    _, client = make_app()
    response = client.get("/login/microsoft", follow_redirects=False)
    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    assert location.netloc == "login.microsoftonline.com"
    assert location.path == "/common/oauth2/v2.0/authorize"
    query = {k: v[0] for k, v in parse_qs(location.query).items()}
    assert query["client_id"] == MS_CLIENT
    assert query["response_type"] == "code"
    assert set(query["scope"].split()) == {"openid", "email", "profile"}
    assert query["redirect_uri"] == "http://testserver/auth/microsoft/callback"
    assert query["state"] and query["nonce"]
    assert all("microsoftonline" in r for r in idp.requests)


def test_dev_login_refused_in_oidc_mode(make_app, users_db):
    _, client = make_app(auth_mode="oidc")
    assert client.get("/login/dev").status_code == 404
    response = client.post("/login/dev", data={"email": "admin@example.com"})
    assert response.status_code == 404
    assert client.get("/_whoami").status_code == 401
    assert get_user_by_email(users_db, "admin@example.com") is None


def test_dev_login_and_logout(make_app, users_db):
    _, client = make_app(auth_mode="dev")
    response = client.post(
        "/login/dev", data={"email": "Boss@Example.com", "name": "B"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert client.get("/_whoami").json() == {
        "email": "boss@example.com",
        "clearance": 1,
        "admin": True,
    }
    assert get_user_by_email(users_db, "boss@example.com").provider == "dev"

    response = client.get("/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert client.get("/_whoami").status_code == 401


def test_logout_post_clears_session(make_app):
    _, client = make_app(auth_mode="dev")
    client.post("/login/dev", data={"email": "x@example.com"})
    assert client.get("/_whoami").status_code == 200
    assert client.post("/logout", follow_redirects=False).status_code == 303
    assert client.get("/_whoami").status_code == 401


def test_dev_login_rejects_bad_email(make_app):
    _, client = make_app(auth_mode="dev")
    response = client.post("/login/dev", data={"email": "nope"})
    assert response.status_code == 400
    assert client.get("/_whoami").status_code == 401


# ---------------------------------------------------------------------------
# OIDC callback with the fake providers
# ---------------------------------------------------------------------------


def test_microsoft_callback_creates_user_and_signs_in(make_app, idp, users_db):
    _, client = make_app()
    response = _oidc_login(client, idp, "microsoft", _ms_claims("Alice@Example.com"))
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/"
    assert client.get("/_whoami").json() == {
        "email": "alice@example.com",
        "clearance": 1,  # domains: example.com -> internal
        "admin": False,
    }
    user = get_user_by_email(users_db, "alice@example.com")
    assert (user.name, user.provider) == ("Alice Example", "microsoft")
    assert any(r.startswith("POST") and r.endswith("/token") for r in idp.requests)


def test_microsoft_callback_any_tenant_with_common(make_app, idp):
    _, client = make_app()
    claims = _ms_claims(
        "dave@elsewhere.net",
        tid=TENANT_B,
        iss=f"https://login.microsoftonline.com/{TENANT_B}/v2.0",
    )
    assert _oidc_login(client, idp, "microsoft", claims).status_code == 303
    assert client.get("/_whoami").json()["clearance"] == 0  # default_clearance


def test_microsoft_callback_rejects_issuer_for_other_tenant(make_app, idp):
    _, client = make_app()
    claims = _ms_claims(iss=f"https://login.microsoftonline.com/{TENANT_B}/v2.0")
    response = _oidc_login(client, idp, "microsoft", claims)
    assert response.status_code == 400
    assert "Sign-in failed" in response.text
    assert client.get("/_whoami").status_code == 401


def test_microsoft_callback_single_tenant_rejects_other_tenant(make_app, idp):
    _, client = make_app(microsoft_tenant=TENANT_A)
    claims = _ms_claims(tid=TENANT_B, iss=f"https://login.microsoftonline.com/{TENANT_B}/v2.0")
    assert _oidc_login(client, idp, "microsoft", claims).status_code == 400
    assert client.get("/_whoami").status_code == 401
    assert _oidc_login(client, idp, "microsoft", _ms_claims()).status_code == 303


def test_microsoft_callback_rejects_wrong_audience(make_app, idp):
    _, client = make_app()
    response = _oidc_login(client, idp, "microsoft", _ms_claims(aud="someone-else"))
    assert response.status_code == 400
    assert client.get("/_whoami").status_code == 401


def test_microsoft_callback_requires_email(make_app, idp):
    _, client = make_app()
    response = _oidc_login(client, idp, "microsoft", _ms_claims(upn=None))
    assert response.status_code == 400
    assert "email" in response.text
    assert client.get("/_whoami").status_code == 401


def test_google_callback_creates_user_with_override(make_app, idp, users_db):
    _, client = make_app()
    response = _oidc_login(client, idp, "google", _google_claims("ceo@example.com"))
    assert response.status_code == 303, response.text
    assert client.get("/_whoami").json() == {
        "email": "ceo@example.com",
        "clearance": 3,  # users override
        "admin": False,
    }
    assert get_user_by_email(users_db, "ceo@example.com").provider == "google"


def test_google_callback_domain_clearance(make_app, idp):
    _, client = make_app()
    assert _oidc_login(client, idp, "google", _google_claims()).status_code == 303
    assert client.get("/_whoami").json()["clearance"] == 2  # partner.org


def test_google_callback_rejects_unverified_email(make_app, idp, users_db):
    _, client = make_app()
    response = _oidc_login(client, idp, "google", _google_claims(email_verified=False))
    assert response.status_code == 400
    assert "not verified" in response.text
    assert client.get("/_whoami").status_code == 401
    assert get_user_by_email(users_db, "carol@partner.org") is None


def test_google_callback_rejects_bad_signature(make_app, idp):
    _, client = make_app()
    idp.sign_with = RSAKey.generate_key(2048, parameters={"kid": "test-key"}, private=True)
    response = _oidc_login(client, idp, "google", _google_claims())
    assert response.status_code == 400
    assert client.get("/_whoami").status_code == 401


def test_google_callback_rejects_wrong_nonce(make_app, idp):
    _, client = make_app()
    query = _start_login(client, "google")
    idp.claims = {**_google_claims(), "nonce": "not-the-nonce"}
    response = client.get(
        "/auth/google/callback", params={"code": "the-code", "state": query["state"]}
    )
    assert response.status_code == 400
    assert client.get("/_whoami").status_code == 401


def test_callback_without_matching_state_is_rejected(make_app, idp):
    _, client = make_app()
    _start_login(client, "google")
    idp.claims = _google_claims()
    response = client.get("/auth/google/callback", params={"code": "the-code", "state": "forged"})
    assert response.status_code == 400
    assert client.get("/_whoami").status_code == 401


def test_callback_provider_error_is_shown(make_app):
    _, client = make_app()
    _start_login(client, "microsoft")
    response = client.get(
        "/auth/microsoft/callback",
        params={"error": "access_denied", "error_description": "User cancelled"},
    )
    assert response.status_code == 400
    assert "User cancelled" in response.text


def test_login_replaces_previous_session(make_app, idp):
    _, client = make_app()
    assert _oidc_login(client, idp, "google", _google_claims("ceo@example.com")).status_code == 303
    assert _oidc_login(client, idp, "microsoft", _ms_claims()).status_code == 303
    assert client.get("/_whoami").json()["email"] == "alice@example.com"


# ---------------------------------------------------------------------------
# get_or_create_user rules
# ---------------------------------------------------------------------------


def test_get_or_create_user_creates_on_first_login(users_db):
    user = get_or_create_user(users_db, " Boss@Example.com ", "Boss", "google", POLICY)
    assert user.id is not None
    assert (user.email, user.name, user.provider) == ("boss@example.com", "Boss", "google")
    assert (user.clearance, user.is_admin) == (1, True)
    again = get_or_create_user(users_db, "boss@example.com", None, "microsoft", POLICY)
    assert again.id == user.id
    assert again.name == "Boss"  # kept when the provider sends no name
    assert again.provider == "microsoft"


def test_cli_set_level_survives_later_logins(users_db):
    user = get_or_create_user(users_db, "bob@example.com", "Bob", "google", POLICY)
    assert user.clearance == 1
    set_clearance(users_db, "bob@example.com", 3, POLICY)
    assert get_or_create_user(users_db, "bob@example.com", "Bob", "google", POLICY).clearance == 3
    set_clearance(users_db, "bob@example.com", 0, POLICY)
    assert get_or_create_user(users_db, "bob@example.com", "Bob", "google", POLICY).clearance == 0


def test_domain_change_does_not_touch_existing_users(users_db):
    get_or_create_user(users_db, "bob@example.com", None, "google", POLICY)
    stricter = POLICY.model_copy(update={"domains": {"example.com": 0}})
    assert get_or_create_user(users_db, "bob@example.com", None, "google", stricter).clearance == 1
    assert get_or_create_user(users_db, "new@example.com", None, "google", stricter).clearance == 0


def test_policy_pinned_users_follow_policy_file(users_db):
    user = get_or_create_user(users_db, "ceo@example.com", None, "google", POLICY)
    assert user.clearance == 3
    demoted = POLICY.model_copy(update={"users": {"ceo@example.com": 2}})
    assert get_or_create_user(users_db, "ceo@example.com", None, "google", demoted).clearance == 2
    with pytest.raises(PermissionError):
        set_clearance(users_db, "ceo@example.com", 0, POLICY)


def test_is_admin_follows_policy_on_every_login(users_db):
    assert get_or_create_user(users_db, "boss@example.com", None, "dev", POLICY).is_admin
    no_admins = POLICY.model_copy(update={"admins": []})
    assert not get_or_create_user(users_db, "boss@example.com", None, "dev", no_admins).is_admin


def test_clearance_clamped_when_levels_shrink(users_db):
    user = get_or_create_user(users_db, "bob@example.com", None, "dev", POLICY)
    user.clearance = 3
    users_db.flush()
    smaller = Policy.model_validate({"levels": ["public", "internal"], "default_clearance": 0})
    assert get_or_create_user(users_db, "bob@example.com", None, "dev", smaller).clearance == 1


def test_get_or_create_user_rejects_non_email(users_db):
    with pytest.raises(ValueError):
        get_or_create_user(users_db, "nobody", None, "dev", POLICY)


def test_set_clearance_unknown_user(users_db):
    with pytest.raises(LookupError):
        set_clearance(users_db, "ghost@example.com", 1, POLICY)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@pytest.fixture
def cli(users_db, monkeypatch) -> Callable[..., Any]:
    from aiadaptiv.cli import app as cli_app

    @contextmanager
    def _scope() -> Iterator[Session]:
        yield users_db
        users_db.commit()

    monkeypatch.setattr(cli_users, "session_scope", _scope)
    settings = _settings()
    monkeypatch.setattr(cli_users, "get_settings", lambda: settings)
    runner = CliRunner()

    def _run(*args: str) -> Any:
        return runner.invoke(cli_app, list(args))

    return _run


def test_cli_registers_users_commands():
    from aiadaptiv.cli import app as cli_app

    result = CliRunner().invoke(cli_app, ["users", "--help"])
    assert result.exit_code == 0
    assert "list" in result.output and "set-level" in result.output


def test_cli_users_list(cli, users_db):
    assert "no users yet" in cli("users", "list").output
    get_or_create_user(users_db, "boss@example.com", "Boss", "google", POLICY)
    get_or_create_user(users_db, "eve@elsewhere.net", None, "microsoft", POLICY)
    result = cli("users", "list")
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == ["EMAIL", "CLEARANCE", "ADMIN", "PROVIDER", "NAME"]
    assert lines[1].split() == ["boss@example.com", "internal", "(1)", "admin", "google", "Boss"]
    assert lines[2].split() == ["eve@elsewhere.net", "public", "(0)", "microsoft"]


def test_cli_set_level_by_name_and_number(cli, users_db):
    get_or_create_user(users_db, "bob@example.com", None, "google", POLICY)
    result = cli("users", "set-level", "Bob@Example.com", "confidential")
    assert result.exit_code == 0, result.output
    assert "confidential (2)" in result.output
    assert get_user_by_email(users_db, "bob@example.com").clearance == 2
    assert cli("users", "set-level", "bob@example.com", "3").exit_code == 0
    assert get_user_by_email(users_db, "bob@example.com").clearance == 3


def test_cli_set_level_errors(cli, users_db):
    get_or_create_user(users_db, "bob@example.com", None, "google", POLICY)
    get_or_create_user(users_db, "ceo@example.com", None, "google", POLICY)
    assert cli("users", "set-level", "bob@example.com", "top-secret").exit_code == 2
    assert cli("users", "set-level", "bob@example.com", "7").exit_code == 2
    assert cli("users", "set-level", "ghost@example.com", "public").exit_code == 1
    pinned = cli("users", "set-level", "ceo@example.com", "public")
    assert pinned.exit_code == 1
    assert "policy file" in pinned.output
    assert get_user_by_email(users_db, "bob@example.com").clearance == 1
    assert get_user_by_email(users_db, "ceo@example.com").clearance == 3


# ---------------------------------------------------------------------------
# `next` after sign-in (open-redirect guard)
# ---------------------------------------------------------------------------

GOOD_NEXT = ["/", "/ask", "/documents/3", "/documents?level=internal&x=1", "/a/b#frag", "/%2F%2Fx"]
BAD_NEXT = [
    None,
    "",
    "ask",
    "//evil.example",
    "//evil.example/ask",
    "/\\evil.example",
    "\\\\evil.example",
    "/ask\\x",
    "http://evil.example/",
    "https://evil.example",
    "HTTPS://evil.example",
    "javascript:alert(1)",
    "/\t/evil.example",
    "/\n/evil.example",
    "/\r\nSet-Cookie:x=1",
    " /ask",
    "/ask me",
    "/\u00e9",
    "/\uff0f\uff0fevil.example",
    "/" + "a" * 2001,
    ["/ask"],
    42,
]


@pytest.mark.parametrize("target", GOOD_NEXT)
def test_safe_next_accepts_relative_paths(target):
    assert safe_next(target) == target


@pytest.mark.parametrize("target", BAD_NEXT, ids=repr)
def test_safe_next_refuses_everything_else(target):
    assert safe_next(target) == "/"
    assert safe_next(target, "/login") == "/login"


def test_dev_login_redirects_to_next(make_app):
    _, client = make_app(auth_mode="dev")
    response = client.post(
        "/login/dev",
        data={"email": "x@example.com", "next": "/documents?id=3"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/documents?id=3"
    assert client.get("/_whoami").status_code == 200


def test_dev_login_next_from_query(make_app):
    _, client = make_app(auth_mode="dev")
    response = client.post(
        "/login/dev",
        params={"next": "/ask"},
        data={"email": "x@example.com"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/ask"


@pytest.mark.parametrize(
    "target", ["//evil.example", "https://evil.example/x", "/\\evil.example", "/\t/evil"]
)
def test_dev_login_refuses_unsafe_next(make_app, target):
    _, client = make_app(auth_mode="dev")
    for kwargs in (
        {"data": {"email": "x@example.com", "next": target}},
        {"data": {"email": "x@example.com"}, "params": {"next": target}},
    ):
        response = client.post("/login/dev", follow_redirects=False, **kwargs)
        assert response.status_code == 303
        assert response.headers["location"] == "/"


def test_dev_login_error_keeps_next(make_app):
    _, client = make_app(auth_mode="dev")
    response = client.post("/login/dev", data={"email": "nope", "next": "/ask"})
    assert response.status_code == 400
    assert 'name="next" value="/ask"' in response.text


def test_login_page_passes_safe_next_on(make_app):
    _, client = make_app(auth_mode="dev")
    page = client.get("/login", params={"next": "/documents?id=3"}).text
    assert 'href="/login/microsoft?next=/documents%3Fid%3D3"' in page
    assert 'href="/login/google?next=/documents%3Fid%3D3"' in page
    assert 'name="next" value="/documents?id=3"' in page
    page = client.get("/login/dev", params={"next": "/ask"}).text
    assert 'name="next" value="/ask"' in page


def test_login_page_drops_unsafe_next(make_app):
    _, client = make_app(auth_mode="dev")
    page = client.get("/login", params={"next": "//evil.example"}).text
    assert "evil.example" not in page
    assert 'href="/login/microsoft"' in page
    assert 'name="next"' not in page


def test_oidc_login_keeps_next_through_round_trip(make_app, idp):
    _, client = make_app()
    response = _oidc_login(
        client, idp, "microsoft", _ms_claims(), params={"next": "/documents?id=3"}
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/documents?id=3"
    assert client.get("/_whoami").json()["email"] == "alice@example.com"


@pytest.mark.parametrize(
    "target", ["//evil.example", "https://evil.example", "/\\evil.example", "/\n/evil"]
)
def test_oidc_login_refuses_unsafe_next(make_app, idp, target):
    _, client = make_app()
    response = _oidc_login(client, idp, "google", _google_claims(), params={"next": target})
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/"


def test_oidc_next_is_not_reused_by_a_later_login(make_app, idp):
    _, client = make_app()
    # First attempt with a next, abandoned; second attempt without one.
    _start_login(client, "google", {"next": "/ask"})
    response = _oidc_login(client, idp, "google", _google_claims())
    assert response.headers["location"] == "/"


def test_oidc_next_is_used_once(make_app, idp):
    _, client = make_app()
    response = _oidc_login(client, idp, "google", _google_claims(), params={"next": "/ask"})
    assert response.headers["location"] == "/ask"
    # The session was replaced at sign-in: no leftover next.
    response = _oidc_login(client, idp, "microsoft", _ms_claims())
    assert response.headers["location"] == "/"


def test_oidc_failure_keeps_next_on_login_page(make_app, idp):
    _, client = make_app()
    _start_login(client, "microsoft", {"next": "/ask"})
    response = client.get(
        "/auth/microsoft/callback",
        params={"error": "access_denied", "error_description": "User cancelled"},
    )
    assert response.status_code == 400
    assert 'href="/login/microsoft?next=/ask"' in response.text


# ---------------------------------------------------------------------------
# AIADAPTIV_PUBLIC_URL: the OIDC redirect URI behind a proxy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://kb.example.com", "https://kb.example.com"),
        ("https://kb.example.com/", "https://kb.example.com"),
        ("  HTTPS://KB.Example.com// ", "https://kb.example.com"),
        ("http://localhost:3000", "http://localhost:3000"),
        ("http://[::1]:3000/", "http://[::1]:3000"),
        ("", None),
        ("   ", None),
    ],
)
def test_parse_public_url_accepts_origins(raw, expected):
    assert parse_public_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "kb.example.com",
        "//kb.example.com",
        "ftp://kb.example.com",
        "javascript:alert(1)",
        "https://",
        "https://kb.example.com/app",
        "https://kb.example.com?x=1",
        "https://kb.example.com#x",
        "https://user:pw@kb.example.com",
        "https://kb.example.com:99999",
        "https://kb.example.com:",
        "https://kb.exa mple.com",
        "https://kb.example.com\\@evil.example",
    ],
)
def test_parse_public_url_refuses_non_origins(raw):
    with pytest.raises(ValueError):
        parse_public_url(raw)


def test_public_url_setting_from_env(monkeypatch):
    monkeypatch.setenv("AIADAPTIV_PUBLIC_URL", "https://kb.example.com/")
    assert Settings().public_url == "https://kb.example.com"
    monkeypatch.setenv("AIADAPTIV_PUBLIC_URL", "")
    assert Settings().public_url is None
    monkeypatch.delenv("AIADAPTIV_PUBLIC_URL")
    assert Settings().public_url is None
    monkeypatch.setenv("AIADAPTIV_PUBLIC_URL", "https://kb.example.com/app")
    with pytest.raises(ValueError):
        Settings()


def _redirect_uri(client: TestClient, provider: str, **kwargs: Any) -> str:
    response = client.get(f"/login/{provider}", follow_redirects=False, **kwargs)
    assert response.status_code == 302, response.text
    return parse_qs(urlparse(response.headers["location"]).query)["redirect_uri"][0]


@pytest.mark.parametrize("provider", ["microsoft", "google"])
def test_redirect_uri_uses_public_url_not_proxy_host(make_app, provider):
    _, client = make_app(public_url="https://kb.example.com/")
    # The proxy reaches the backend as app:8000 and adds X-Forwarded-Host.
    headers = {"host": "app:8000", "x-forwarded-host": "evil.example"}
    assert (
        _redirect_uri(client, provider, headers=headers)
        == f"https://kb.example.com/auth/{provider}/callback"
    )


def test_redirect_uri_without_public_url_follows_request(make_app):
    _, client = make_app()
    assert (
        _redirect_uri(client, "google", headers={"host": "app:8000"})
        == "http://app:8000/auth/google/callback"
    )


def test_public_url_round_trip_sends_same_redirect_uri(make_app, idp):
    _, client = make_app(public_url="https://kb.example.com")
    query = _start_login(client, "google", {"next": "/ask"})
    assert query["redirect_uri"] == "https://kb.example.com/auth/google/callback"
    idp.claims = {**_google_claims(), "nonce": query["nonce"]}
    response = client.get(
        "/auth/google/callback",
        params={"code": "the-code", "state": query["state"]},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    # Every other redirect stays relative: the browser keeps its own origin.
    assert response.headers["location"] == "/ask"
    assert idp.token_bodies[-1]["redirect_uri"] == ["https://kb.example.com/auth/google/callback"]
