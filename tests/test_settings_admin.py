"""Step 14: the admin settings API (wizard steps 2-4 and the settings page).

Covers: admin-only access, domains and budgets, sign-in clients stored
encrypted and used by the OIDC callback, models and API keys (encrypted,
only the last 4 characters ever returned, never in a log line or a
`RequestLog` row), and "Test key" (one tiny mocked call).

Runs against `store_db` (Postgres when reachable, else SQLite). The OIDC
test reuses the fake identity provider from test_auth.py.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiadaptiv import budget, chat, llm, retrieval
from aiadaptiv import db as kbdb
from aiadaptiv import settings_store as store
from aiadaptiv.app import create_app
from aiadaptiv.models import AppSetting, RequestLog, User
from aiadaptiv.retrieval import RetrievedChunk
from test_auth import GOOGLE_CLIENT, FakeIdP, _google_claims, _oidc_login, httpx_mod, idp, idp_key  # noqa: F401
from test_settings_store import SETUP_CODE, make_settings, store_db  # noqa: F401

API_KEY = "sk-proj-SECRETKEYabcdefghijklmn7890"
CLIENT_SECRET = "google-db-client-secret-value"


@pytest.fixture
def make_app(store_db: Session) -> Iterator[Callable[..., tuple[FastAPI, TestClient]]]:  # noqa: F811
    clients: list[TestClient] = []

    def _make(**overrides: Any) -> tuple[FastAPI, TestClient]:
        app = create_app(make_settings(**overrides))

        def _session() -> Iterator[Session]:
            yield store_db

        app.dependency_overrides[kbdb.get_session] = _session
        client = TestClient(app)
        clients.append(client)
        return app, client

    yield _make
    for client in clients:
        client.close()


@pytest.fixture
def admin_client(make_app) -> TestClient:
    """A client signed in as the first admin (through the setup claim)."""
    _, client = make_app(public_url="https://kb.acme.com")
    response = client.post("/api/setup", json={"code": SETUP_CODE, "admin_email": "boss@acme.com"})
    assert response.status_code == 201, response.text
    return client


def _rows(store_db: Session) -> str:  # noqa: F811
    return " ".join(str(v) for v in store_db.scalars(select(AppSetting.value)))


# ---------------------------------------------------------------------------
# Access


ADMIN_ROUTES: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/api/admin/settings", {}),
    ("PUT", "/api/admin/settings/domains", {"json": {"domains": {}}}),
    (
        "PUT",
        "/api/admin/settings/budgets",
        {"json": {"per_user_monthly_usd": 1, "global_monthly_usd": 2}},
    ),
    ("PUT", "/api/admin/settings/sign-in/google", {"json": {"client_id": "abcd"}}),
    ("DELETE", "/api/admin/settings/sign-in/google", {}),
    ("PUT", "/api/admin/settings/models", {"json": {"private": True}}),
    ("POST", "/api/admin/settings/models/test", {"json": {"provider": "openai"}}),
]


@pytest.mark.parametrize(("method", "path", "kwargs"), ADMIN_ROUTES)
def test_settings_are_admin_only(make_app, method, path, kwargs):
    _, client = make_app()
    assert client.request(method, path, **kwargs).status_code == 401
    client.post("/login/dev", data={"email": "someone@acme.com"})
    assert client.request(method, path, **kwargs).status_code == 403


def test_get_settings(admin_client):
    body = admin_client.get("/api/admin/settings").json()
    assert body["setup_complete"] is True
    assert body["levels"] == ["public", "internal", "confidential", "restricted"]
    assert body["domains"] == {"example.com": "internal"}
    assert body["private_model"] is True and body["fast"] is None
    assert [p["name"] for p in body["fast_providers"]] == ["openai", "anthropic", "mistral"]
    sign_in = body["sign_in"]
    assert sign_in["auth_mode"] == "oidc"
    assert sign_in["providers"]["google"]["configured"] is False
    assert (
        sign_in["providers"]["microsoft"]["redirect_uri"]
        == "https://kb.acme.com/auth/microsoft/callback"
    )
    assert body["secrets_storable"] is True


# ---------------------------------------------------------------------------
# Domains and budgets


def test_domains_apply_to_the_next_new_user(admin_client, make_app, store_db):  # noqa: F811
    response = admin_client.put(
        "/api/admin/settings/domains",
        json={"domains": {"Acme.com": "confidential", "@partner.org": 0}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["domains"] == {"acme.com": "confidential", "partner.org": "public"}

    _, local = make_app(public_url="http://localhost:3000")  # dev login stays on localhost
    local.post("/login/dev", data={"email": "new@acme.com"})
    me = local.get("/api/me").json()
    assert (me["email"], me["clearance_name"]) == ("new@acme.com", "confidential")


@pytest.mark.parametrize(
    "domains", [{"not a domain": "public"}, {"acme.com": "top-secret"}, {"acme.com": 9}]
)
def test_bad_domains_are_refused(admin_client, store_db, domains):  # noqa: F811
    response = admin_client.put("/api/admin/settings/domains", json={"domains": domains})
    assert response.status_code == 422
    assert store.get(store_db, "policy.domains") is None


def test_budgets(admin_client, store_db):  # noqa: F811
    response = admin_client.put(
        "/api/admin/settings/budgets",
        json={"per_user_monthly_usd": 2.5, "global_monthly_usd": 40},
    )
    assert response.json()["budgets"] == {"per_user_monthly_usd": 2.5, "global_monthly_usd": 40.0}
    policy = store.effective_policy(store_db, make_settings().policy)
    assert policy.budgets.global_monthly_usd == 40
    bad = admin_client.put(
        "/api/admin/settings/budgets", json={"per_user_monthly_usd": -1, "global_monthly_usd": 1}
    )
    assert bad.status_code == 422


def test_budgets_from_settings_reach_the_budget_check(asked, store_db):  # noqa: F811
    """chat.answer passes the effective policy (DB budgets) to budget.check."""
    store.set_policy_field(
        store_db, "budgets", {"per_user_monthly_usd": 0, "global_monthly_usd": 0}, None
    )
    seen: list[Any] = []
    asked["budget"] = lambda session, user, policy, **kw: seen.append(policy.budgets)
    user = User(email="ann@acme.com", provider="dev", clearance=1, is_admin=False)
    store_db.add(user)
    store_db.flush()
    with llm.capture():
        chat.answer(store_db, user, "hello?")
    assert seen[0].per_user_monthly_usd == 0


# ---------------------------------------------------------------------------
# Sign-in


def test_sign_in_client_stored_encrypted(admin_client, store_db):  # noqa: F811
    response = admin_client.put(
        "/api/admin/settings/sign-in/google",
        json={"client_id": GOOGLE_CLIENT, "client_secret": CLIENT_SECRET},
    )
    assert response.status_code == 200, response.text
    google = response.json()["sign_in"]["providers"]["google"]
    assert google["configured"] is True and google["source"] == "app"
    assert google["client_id"] == GOOGLE_CLIENT
    assert google["secret_last4"] == "alue"
    assert CLIENT_SECRET not in response.text
    assert CLIENT_SECRET not in _rows(store_db)
    providers = admin_client.get("/api/auth/providers").json()["providers"]
    assert [p["name"] for p in providers] == ["google"]

    # Saving again without a secret keeps the stored one.
    again = admin_client.put(
        "/api/admin/settings/sign-in/google", json={"client_id": GOOGLE_CLIENT}
    )
    assert again.json()["sign_in"]["providers"]["google"]["secret_last4"] == "alue"
    gone = admin_client.delete("/api/admin/settings/sign-in/google")
    assert gone.json()["sign_in"]["providers"]["google"]["configured"] is False


@pytest.mark.parametrize(
    ("provider", "body", "code"),
    [
        ("github", {"client_id": "abcd", "client_secret": "x" * 10}, 404),
        ("google", {"client_id": "has space", "client_secret": "x" * 10}, 422),
        ("google", {"client_id": "abcd"}, 422),  # first time: a secret is needed
        ("microsoft", {"client_id": "abcd", "client_secret": "x" * 10, "tenant": "a b"}, 422),
    ],
)
def test_bad_sign_in_settings(admin_client, provider, body, code):
    response = admin_client.put(f"/api/admin/settings/sign-in/{provider}", json=body)
    assert response.status_code == code
    assert "x" * 10 not in response.text


def test_oidc_callback_uses_db_stored_client(make_app, store_db, idp):  # noqa: F811
    """No OIDC client in the environment: the one saved in the app is used."""
    store.set_oidc(
        store_db,
        "google",
        client_id=GOOGLE_CLIENT,
        client_secret=CLIENT_SECRET,
        secret_key="test-secret-key",
    )
    store.set_policy_field(store_db, "domains", {"partner.org": 2}, None)
    store_db.commit()
    app, client = make_app(auth_mode="oidc")
    app.state.oauth_client_kwargs = {"transport": httpx_mod.MockTransport(idp.handler)}

    response = _oidc_login(client, idp, "google", _google_claims("carol@partner.org"))
    assert response.status_code == 303, response.text
    me = client.get("/api/me").json()
    assert (me["email"], me["clearance"], me["auth_mode"]) == ("carol@partner.org", 2, "oidc")
    assert [p["name"] for p in me["providers"]] == ["google"]
    # The token request authenticated with the stored secret.
    assert idp.token_bodies, "no token request"


def test_oidc_registry_follows_stored_changes(make_app, store_db, idp):  # noqa: F811
    app, client = make_app(auth_mode="oidc")
    app.state.oauth_client_kwargs = {"transport": httpx_mod.MockTransport(idp.handler)}
    assert client.get("/login/google", follow_redirects=False).status_code == 404
    store.set_oidc(
        store_db,
        "google",
        client_id=GOOGLE_CLIENT,
        client_secret="s" * 20,
        secret_key="test-secret-key",
    )
    store_db.commit()
    assert client.get("/login/google", follow_redirects=False).status_code == 302


# ---------------------------------------------------------------------------
# Models and API keys


def test_fast_model_with_key(admin_client, store_db):  # noqa: F811
    response = admin_client.put(
        "/api/admin/settings/models",
        json={"private": True, "fast": {"provider": "openai", "api_key": API_KEY}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert API_KEY not in response.text
    assert body["fast"] == {
        "provider": "openai",
        "model": "openai/gpt-4o-mini",
        "key_last4": "7890",
    }
    fast, private = body["models"]
    assert (fast["external"], fast["max_level_name"], fast["provider"]) == (
        True,
        "internal",
        "OpenAI",
    )
    assert (private["external"], private["max_level_name"]) == (False, "restricted")
    assert API_KEY not in _rows(store_db)
    policy = store.effective_policy(store_db, make_settings().policy)
    assert policy.redaction.enabled_for_external is True
    assert [m.name for m in policy.models] == ["gpt-4o-mini", "private"]

    # Fast only: the private model is gone, the stored key is kept.
    only = admin_client.put(
        "/api/admin/settings/models", json={"private": False, "fast": {"provider": "openai"}}
    )
    assert [m["name"] for m in only.json()["models"]] == ["gpt-4o-mini"]
    assert only.json()["fast"]["key_last4"] == "7890"

    # Private only: the key is removed.
    private_only = admin_client.put("/api/admin/settings/models", json={"private": True})
    assert private_only.json()["fast"] is None
    assert store.api_key_last4(store_db) == {}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"private": False}, 422),  # no model at all
        ({"fast": {"provider": "openai"}}, 422),  # no key stored yet
        ({"fast": {"provider": "acme", "api_key": API_KEY}}, 422),
        ({"fast": {"provider": "openai", "api_key": "short"}}, 422),
        ({"fast": {"provider": "openai", "api_key": API_KEY, "model": "anthropic/x"}}, 422),
    ],
)
def test_bad_model_settings(admin_client, store_db, body, code):  # noqa: F811
    response = admin_client.put("/api/admin/settings/models", json=body)
    assert response.status_code == code
    assert API_KEY not in response.text
    assert store.api_key_last4(store_db) == {}


def test_keys_refused_with_placeholder_secret_key(make_app):
    _, client = make_app(secret_key="dev-insecure-change-me")
    client.post("/api/setup", json={"code": SETUP_CODE, "admin_email": "boss@acme.com"})
    response = client.put(
        "/api/admin/settings/models",
        json={"fast": {"provider": "openai", "api_key": API_KEY}},
    )
    assert response.status_code == 409
    assert client.get("/api/admin/settings").json()["secrets_storable"] is False


def test_test_key_makes_one_tiny_call(admin_client):
    with llm.capture(reply="OK") as rec:
        response = admin_client.post(
            "/api/admin/settings/models/test", json={"provider": "openai", "api_key": API_KEY}
        )
    assert response.json() == {"ok": True, "detail": "OpenAI answered."}
    [call] = rec.calls
    assert call["api_key"] == API_KEY
    assert call["max_tokens"] == 1
    assert call["model"] == "openai/gpt-4o-mini"
    assert call["messages"] == llm.PING_MESSAGES
    assert API_KEY not in response.text


def test_test_key_failure_is_scrubbed(admin_client, caplog):
    def failing(**kwargs: Any) -> Any:
        raise RuntimeError(f"AuthenticationError: invalid key {kwargs['api_key']}")

    with caplog.at_level(logging.DEBUG), llm.use_transport(failing):
        response = admin_client.post(
            "/api/admin/settings/models/test", json={"provider": "mistral", "api_key": API_KEY}
        )
    body = response.json()
    assert body["ok"] is False and "[secret]" in body["detail"]
    assert API_KEY not in response.text
    assert API_KEY not in caplog.text


def test_test_key_uses_the_stored_key(admin_client):
    admin_client.put(
        "/api/admin/settings/models",
        json={"fast": {"provider": "anthropic", "api_key": API_KEY}},
    )
    with llm.capture(reply="OK") as rec:
        response = admin_client.post(
            "/api/admin/settings/models/test", json={"provider": "anthropic"}
        )
    assert response.json()["ok"] is True
    assert rec.calls[0]["api_key"] == API_KEY
    assert rec.calls[0]["model"] == "anthropic/claude-haiku-4-5"


# ---------------------------------------------------------------------------
# The key is absent from every API response and log line


@pytest.fixture
def asked(monkeypatch) -> dict[str, Any]:
    state: dict[str, Any] = {"chunks": [], "budget": lambda *a, **kw: None}
    monkeypatch.setattr(retrieval, "search", lambda s, u, q, k=5: list(state["chunks"]))
    monkeypatch.setattr(budget, "check", lambda *a, **kw: state["budget"](*a, **kw))
    return state


def test_key_absent_from_responses_and_logs(admin_client, store_db, asked, caplog, monkeypatch):  # noqa: F811
    from aiadaptiv.config import get_settings

    caplog.set_level(logging.DEBUG)
    responses: list[str] = []
    put = admin_client.put(
        "/api/admin/settings/models",
        json={"private": False, "fast": {"provider": "openai", "api_key": API_KEY}},
    )
    responses.append(put.text)
    responses.append(admin_client.get("/api/admin/settings").text)
    responses.append(admin_client.get("/api/models").text)
    responses.append(admin_client.get("/api/me").text)

    # A question answered by the fast model: the key goes to the provider call only.
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    from aiadaptiv import redact

    nlp = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "no_op",
            "models": [{"lang_code": "en", "model_name": "none"}],
        }
    ).create_engine()
    analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
    monkeypatch.setattr(redact, "get_analyzer", lambda spacy_model=None: analyzer)
    base = get_settings().policy
    base = base.model_copy(
        update={"redaction": base.redaction.model_copy(update={"entities": ["EMAIL_ADDRESS"]})}
    )
    monkeypatch.setattr(chat, "current_policy", lambda: base)
    asked["chunks"] = [
        RetrievedChunk(
            chunk_id=1,
            document_id=1,
            title="Wifi",
            level=0,
            text="The wifi is guest.",
            distance=0.1,
        )
    ]
    with llm.capture(reply="Use the guest network [1].") as rec:
        answer = admin_client.post("/api/ask", json={"question": "What is the wifi?"})
    assert answer.status_code == 200, answer.text
    assert rec.calls[0]["api_key"] == API_KEY
    responses.append(answer.text)

    # A failing call whose error quotes the key: scrubbed in the log row.
    def failing(**kwargs: Any) -> Any:
        raise RuntimeError(f"401 Incorrect API key provided: {kwargs['api_key']}")

    with llm.use_transport(failing):
        failed = admin_client.post("/api/ask", json={"question": "What is the wifi?"})
    assert failed.status_code == 500
    responses.append(failed.text)
    responses.append(admin_client.get("/api/log").text)

    for text in responses:
        assert API_KEY not in text
    assert API_KEY not in caplog.text
    for row in store_db.scalars(select(RequestLog)):
        assert API_KEY not in " ".join(str(v) for v in vars(row).values())
    assert "[secret]" in admin_client.get("/api/log").json()[0]["error"]


def test_undecryptable_key_fails_closed(store_db, asked, monkeypatch):  # noqa: F811
    store.set_api_key(store_db, "openai", API_KEY, "an-older-secret-key")
    store.set_policy_field(
        store_db, "models", [store.fast_model("openai", make_settings().policy)], None
    )
    user = User(email="ann@acme.com", provider="dev", clearance=1, is_admin=False)
    store_db.add(user)
    store_db.flush()
    with llm.capture() as rec, pytest.raises(chat.ChatFailed):
        chat.answer(store_db, user, "hello?")
    assert rec.calls == []
