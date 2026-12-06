"""Step 14: the first-run setup API, the startup code, and the "withheld"
refusal (no silent fallback to an external model).

Runs against `store_db` (Postgres when reachable, else SQLite), so it also
runs without Postgres. Retrieval and budgets are faked where a question is
asked; the model is LiteLLM's mock through `llm.capture`.
"""

from __future__ import annotations

import json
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
from aiadaptiv.config import Policy
from aiadaptiv.models import RequestLog, User
from aiadaptiv.retrieval import RetrievedChunk
from aiadaptiv.routes import setup as setup_routes
from test_settings_store import POLICY, SETUP_CODE, make_settings, store_db  # noqa: F401

PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED = 0, 1, 2, 3


@pytest.fixture(autouse=True)
def _fresh_failures() -> Iterator[None]:
    setup_routes.reset_failures()
    yield
    setup_routes.reset_failures()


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


def _claim(client: TestClient, code: str = SETUP_CODE, email: str = "boss@acme.com") -> Any:
    return client.post("/api/setup", json={"code": code, "admin_email": email})


# ---------------------------------------------------------------------------
# Setup API


def test_status_exposes_only_needs_setup(make_app):
    _, client = make_app()
    response = client.get("/api/setup/status")
    assert response.status_code == 200
    assert response.json() == {"needs_setup": True}


@pytest.mark.parametrize("code", ["", "wrong-code", SETUP_CODE[:-1], SETUP_CODE + "x"])
def test_setup_refused_without_the_right_code(make_app, store_db, code):  # noqa: F811
    _, client = make_app()
    response = _claim(client, code)
    assert response.status_code == 403
    assert response.json() == {"detail": "wrong setup code"}
    assert not store.setup_completed(store_db)
    assert client.get("/api/me").status_code == 401  # not signed in
    assert store_db.scalar(select(User).where(User.email == "boss@acme.com")) is None


def test_setup_without_any_code_is_503(make_app):
    _, client = make_app(setup_token=None)  # nothing generated either
    response = _claim(client, "anything")
    assert response.status_code == 503


def test_setup_with_a_bad_email_is_422(make_app):
    _, client = make_app()
    assert _claim(client, email="not an email").status_code == 422


def test_claimant_becomes_admin_and_is_signed_in(make_app, store_db):  # noqa: F811
    _, client = make_app()
    response = _claim(client, email="Boss@Acme.com")
    assert response.status_code == 201, response.text
    assert response.json()["admin_email"] == "boss@acme.com"
    me = client.get("/api/me").json()
    assert (me["email"], me["is_admin"], me["clearance_name"]) == (
        "boss@acme.com",
        True,
        "restricted",
    )
    user = store_db.scalar(select(User).where(User.email == "boss@acme.com"))
    assert user is not None and user.is_admin


def test_setup_is_gone_once_done(make_app):
    _, client = make_app()
    assert _claim(client).status_code == 201
    status = client.get("/api/setup/status")
    assert status.status_code == 410
    assert status.json() == {"needs_setup": False}
    other = TestClient(client.app)
    again = _claim(other, email="eve@evil.example")
    assert again.status_code == 410
    assert other.get("/api/me").status_code == 401
    for method in ("get", "post", "put", "delete"):
        assert getattr(client, method)("/api/setup/anything").status_code == 410


def test_other_setup_paths_are_404_while_pending(make_app):
    _, client = make_app()
    assert client.get("/api/setup/anything").status_code == 404


def test_signing_in_first_does_not_make_you_admin(make_app, store_db):  # noqa: F811
    _, client = make_app()
    response = client.post("/login/dev", data={"email": "first@acme.com"}, follow_redirects=False)
    assert response.status_code == 303
    me = client.get("/api/me").json()
    assert me["email"] == "first@acme.com" and me["is_admin"] is False
    assert client.get("/api/admin/settings").status_code == 403


def test_generated_code_works_and_is_spent(make_app, store_db):  # noqa: F811
    _, client = make_app(setup_token=None)
    code = store.ensure_setup_code(store_db, make_settings(setup_token=None))
    assert _claim(client, "x" + code).status_code == 403
    assert _claim(client, code).status_code == 201
    assert store.get(store_db, store.SETUP_TOKEN_HASH) is None


def test_too_many_wrong_codes_are_throttled(make_app):
    _, client = make_app()
    for _ in range(setup_routes.MAX_FAILURES):
        assert _claim(client, "wrong").status_code == 403
    assert _claim(client).status_code == 429  # even the right code, for a minute


def test_after_setup_dev_login_only_on_localhost(make_app):
    _, client = make_app()
    assert _claim(client).status_code == 201
    assert client.get("/api/auth/providers").json()["auth_mode"] == "oidc"
    response = client.post("/login/dev", data={"email": "x@acme.com"}, follow_redirects=False)
    assert response.status_code == 404

    _, local = make_app(public_url="http://localhost:3000")
    providers = local.get("/api/auth/providers").json()
    assert providers["auth_mode"] == "dev" and providers["dev_login"] is True


def test_startup_logs_the_generated_code_once(store_db, monkeypatch, caplog):  # noqa: F811
    from contextlib import contextmanager

    @contextmanager
    def scope() -> Iterator[Session]:
        yield store_db
        store_db.commit()

    monkeypatch.setattr(kbdb, "session_scope", scope)
    settings = make_settings(setup_token=None, public_url="https://kb.acme.com")
    with caplog.at_level(logging.INFO, logger="aiadaptiv.settings_store"):
        store.announce_setup_code(settings)
    [record] = [r for r in caplog.records if "setup code" in r.getMessage()]
    message = record.getMessage()
    assert "https://kb.acme.com/setup" in message
    code = message.rsplit(" ", 1)[-1]
    assert store.check_code(store_db, settings, code)

    caplog.clear()
    store.claim_setup(store_db, settings, code, "boss@acme.com")
    with caplog.at_level(logging.INFO, logger="aiadaptiv.settings_store"):
        store.announce_setup_code(settings)
    assert not [r for r in caplog.records if "setup code" in r.getMessage()]


def test_startup_does_not_print_an_env_token(store_db, monkeypatch, caplog):  # noqa: F811
    from contextlib import contextmanager

    @contextmanager
    def scope() -> Iterator[Session]:
        yield store_db

    monkeypatch.setattr(kbdb, "session_scope", scope)
    with caplog.at_level(logging.INFO, logger="aiadaptiv.settings_store"):
        store.announce_setup_code(make_settings())
    assert "AIADAPTIV_SETUP_TOKEN" in caplog.text
    assert SETUP_CODE not in caplog.text


def test_startup_check_survives_a_missing_database(monkeypatch, caplog):
    from contextlib import contextmanager

    @contextmanager
    def broken() -> Iterator[Session]:
        raise RuntimeError("database down")
        yield  # pragma: no cover

    monkeypatch.setattr(kbdb, "session_scope", broken)
    with caplog.at_level(logging.WARNING, logger="aiadaptiv.settings_store"):
        store.announce_setup_code(make_settings(setup_token=None))
    assert "could not check the setup status" in caplog.text


# ---------------------------------------------------------------------------
# No silent fallback: the "withheld" refusal

FAST = {
    "name": "gpt-4o-mini",
    "litellm_model": "openai/gpt-4o-mini",
    "external": True,
    "max_level": "internal",
    "api_key_ref": "openai",
}
PRIVATE = {"name": "private", "litellm_model": "mock/private", "external": False, "max_level": 3}
REFUSAL = (
    "This question touches confidential documents, and no private model is "
    "configured, so it was not sent to OpenAI."
)


def _chunk(doc_id: int, level: int, text: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=doc_id * 10,
        document_id=doc_id,
        title=f"Doc {doc_id}",
        level=level,
        text=text,
        distance=0.1,
    )


@pytest.fixture
def asked(monkeypatch) -> dict[str, Any]:
    state: dict[str, Any] = {"chunks": []}
    monkeypatch.setattr(retrieval, "search", lambda s, u, q, k=5: list(state["chunks"]))
    monkeypatch.setattr(budget, "check", lambda *a, **kw: None)
    return state


def _policy(*models: dict[str, Any]) -> Policy:
    return Policy.model_validate({"models": list(models), "redaction": {"entities": []}})


def _user(store_db: Session, clearance: int = RESTRICTED) -> User:  # noqa: F811
    user = User(email="ann@acme.com", provider="dev", clearance=clearance, is_admin=False)
    store_db.add(user)
    store_db.flush()
    return user


def test_withheld_when_only_an_external_model_is_configured(asked, store_db):  # noqa: F811
    asked["chunks"] = [
        _chunk(1, PUBLIC, "Lunch is at noon."),
        _chunk(2, CONFIDENTIAL, "The merger closes in May."),
    ]
    user = _user(store_db)
    with llm.capture() as rec, pytest.raises(chat.WithheldError) as err:
        chat.answer(store_db, user, "When does the merger close?", policy=_policy(FAST))
    assert rec.calls == []  # nothing was sent anywhere
    assert err.value.message == REFUSAL
    assert err.value.status == "withheld"

    row = store_db.get(RequestLog, err.value.log_id)
    assert row.status == "withheld"
    assert row.model == "gpt-4o-mini"
    assert row.document_ids == [2]
    assert row.cost_usd == 0 and row.prompt_tokens == 0
    assert json.loads(row.error) == {
        "provider": "OpenAI",
        "model": "gpt-4o-mini",
        "documents": [{"id": 2, "level": CONFIDENTIAL}],
    }


def test_withheld_names_the_requested_external_model(asked, store_db):  # noqa: F811
    claude = {**FAST, "name": "claude", "litellm_model": "anthropic/claude-haiku-4-5"}
    claude["api_key_ref"] = "anthropic"
    asked["chunks"] = [_chunk(3, RESTRICTED, "Salaries")]
    with llm.capture() as rec, pytest.raises(chat.WithheldError) as err:
        chat.answer(store_db, _user(store_db), "salaries?", "claude", policy=_policy(FAST, claude))
    assert rec.calls == []
    assert err.value.message.endswith("so it was not sent to Anthropic.")
    assert "restricted documents" in err.value.message


def test_no_refusal_when_a_private_model_can_answer(asked, store_db):  # noqa: F811
    asked["chunks"] = [_chunk(2, CONFIDENTIAL, "The merger closes in May.")]
    with llm.capture() as rec:
        ans = chat.answer(
            store_db, _user(store_db), "merger?", "gpt-4o-mini", policy=_policy(FAST, PRIVATE)
        )
    assert ans.model == "private"
    assert rec.models == ["mock/private"]


def test_withheld_over_http_and_in_the_log(asked, store_db, make_app, monkeypatch):  # noqa: F811
    from aiadaptiv.deps import get_current_user

    monkeypatch.setattr(chat, "current_policy", lambda: _policy(FAST))
    asked["chunks"] = [_chunk(2, CONFIDENTIAL, "The merger closes in May.")]
    app, client = make_app()
    admin = User(email="boss@acme.com", provider="dev", clearance=RESTRICTED, is_admin=True)
    store_db.add(admin)
    store_db.flush()
    app.dependency_overrides[get_current_user] = lambda: admin

    with llm.capture() as rec:
        response = client.post("/api/ask", json={"question": "When does the merger close?"})
    assert rec.calls == []
    assert response.status_code == 409
    body = response.json()
    assert body["status"] == "withheld" and body["detail"] == REFUSAL

    [entry] = client.get("/api/log").json()
    assert entry["status"] == "withheld"
    assert entry["error"] == "did not go to OpenAI"
    assert entry["withheld"] == {
        "provider": "OpenAI",
        "model": "gpt-4o-mini",
        "documents": [{"id": 2, "level": CONFIDENTIAL}],
    }


def test_log_tail_shows_withheld(store_db):  # noqa: F811
    from aiadaptiv import logbook

    entry = RequestLog(
        id=5,
        question_redacted="q",
        model="gpt-4o-mini",
        status="withheld",
        error=json.dumps(
            {"provider": "OpenAI", "model": "gpt-4o-mini", "documents": [{"id": 2, "level": 2}]}
        ),
        document_ids=[2],
    )
    assert "did not go to OpenAI: #2 (level 2)" in logbook.format_row(entry, "a@b.c")
    assert logbook.withheld_info(RequestLog(status="error", error="{}")) is None


def test_policy_unchanged_without_settings(store_db):  # noqa: F811
    assert store.effective_policy(store_db, POLICY) == POLICY
