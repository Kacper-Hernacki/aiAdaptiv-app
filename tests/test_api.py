"""JSON API for a separate frontend: /api/me, /api/levels, /api/models,
/api/auth/providers, and the rule that every `/api/*` route answers JSON
(401 when signed out, never a redirect or HTML).

No database: users are transient `User` objects installed with `login_as`,
`get_session` yields a stub, and the pipeline / queries are monkeypatched
where a route would otherwise read Postgres. The access rules themselves are
covered against Postgres in test_ingest.py / test_chat.py / test_retrieval.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from aiadaptiv import chat
from aiadaptiv import db as kbdb
from aiadaptiv.models import Document, User
from aiadaptiv.routes import documents as documents_routes

HTML = {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


class StubSession:
    """Stands in for a SQLAlchemy session; any database use fails the test."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"unexpected database access: session.{name}")


@pytest.fixture
def no_db(app: FastAPI) -> None:
    def _session() -> Iterator[Any]:
        yield StubSession()

    app.dependency_overrides[kbdb.get_session] = _session


def _user(clearance: int = 1, *, is_admin: bool = False, **kw: Any) -> User:
    return User(
        id=kw.pop("id", 7),
        email=kw.pop("email", "ann@example.com"),
        name=kw.pop("name", "Ann"),
        provider=kw.pop("provider", "dev"),
        clearance=clearance,
        is_admin=is_admin,
    )


def _assert_json(response: Any, code: int) -> Any:
    assert response.status_code == code, response.text
    assert response.headers["content-type"].startswith("application/json")
    assert "location" not in response.headers
    return response.json()


# ---------------------------------------------------------------------------
# 401 JSON for every /api/* route when signed out


API_ROUTES: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/api/me", {}),
    ("GET", "/api/levels", {}),
    ("GET", "/api/models", {}),
    ("POST", "/api/ask", {"json": {"question": "What is the budget?"}}),
    ("GET", "/api/documents", {}),
    ("GET", "/api/documents/1", {}),
    (
        "POST",
        "/api/documents",
        {"files": {"file": ("a.txt", b"hello", "text/plain")}, "data": {"level": "public"}},
    ),
    ("DELETE", "/api/documents/1", {}),
    ("GET", "/api/log", {}),
]


@pytest.mark.parametrize("headers", [{}, HTML], ids=["no-accept", "browser-accept"])
@pytest.mark.parametrize(("method", "path", "kwargs"), API_ROUTES, ids=[r[1] for r in API_ROUTES])
def test_signed_out_api_is_401_json(client, no_db, method, path, kwargs, headers):
    response = client.request(method, path, headers=headers, follow_redirects=False, **kwargs)
    assert _assert_json(response, 401) == {"detail": "not signed in"}


def test_signed_out_with_stale_session_cookie_is_401_json(client, no_db):
    # A cookie that does not decode (wrong key / tampered) is ignored.
    client.cookies.set("aiadaptiv_session", "garbage")
    assert _assert_json(client.get("/api/me", headers=HTML), 401) == {"detail": "not signed in"}


def test_unknown_api_path_is_json_404(client):
    assert _assert_json(client.get("/api/nope", headers=HTML), 404) == {"detail": "Not Found"}


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("GET", "/api/log", {}),
        ("DELETE", "/api/documents/1", {}),
        (
            "POST",
            "/api/documents",
            {"files": {"file": ("a.txt", b"x", "text/plain")}, "data": {"level": "public"}},
        ),
    ],
)
def test_admin_routes_are_403_json_for_non_admins(client, no_db, login_as, method, path, kwargs):
    login_as(_user(3))
    response = client.request(method, path, headers=HTML, follow_redirects=False, **kwargs)
    assert _assert_json(response, 403) == {"detail": "admin only"}


# ---------------------------------------------------------------------------
# /api/auth/providers (public)


def test_auth_providers_is_public(client):
    data = _assert_json(client.get("/api/auth/providers"), 200)
    # Test env: dev mode, no OIDC credentials.
    assert data == {"auth_mode": "dev", "providers": [], "dev_login": True}


# ---------------------------------------------------------------------------
# /api/me


def test_me(client, login_as):
    login_as(_user(2, name="Ann", email="ann@example.com"))
    assert _assert_json(client.get("/api/me", headers=HTML), 200) == {
        "id": 7,
        "email": "ann@example.com",
        "name": "Ann",
        "provider": "dev",
        "clearance": 2,
        "clearance_name": "confidential",
        "is_admin": False,
        "auth_mode": "dev",
        "providers": [],
        "dev_login": True,
    }


def test_me_admin(client, login_as):
    login_as(_user(3, is_admin=True, name=None))
    data = _assert_json(client.get("/api/me"), 200)
    assert (data["is_admin"], data["clearance_name"], data["name"]) == (True, "restricted", None)


# ---------------------------------------------------------------------------
# /api/levels


@pytest.mark.parametrize(
    ("clearance", "is_admin", "upload"),
    [
        (3, False, []),  # not an admin: may not upload at all
        (0, True, ["public"]),
        (1, True, ["public", "internal"]),
        (3, True, ["public", "internal", "confidential", "restricted"]),
    ],
)
def test_levels(client, login_as, clearance, is_admin, upload):
    login_as(_user(clearance, is_admin=is_admin))
    assert _assert_json(client.get("/api/levels"), 200) == {
        "levels": ["public", "internal", "confidential", "restricted"],
        "upload_levels": upload,
    }


def test_upload_above_clearance_still_403(client, no_db, login_as):
    """/api/levels only describes; the upload route keeps enforcing the rule."""
    login_as(_user(1, is_admin=True))
    response = client.post(
        "/api/documents",
        files={"file": ("a.txt", b"secret", "text/plain")},
        data={"level": "restricted"},
        headers=HTML,
    )
    assert _assert_json(response, 403) == {
        "detail": "cannot upload a document above your own clearance"
    }


# ---------------------------------------------------------------------------
# /api/models


def test_models(client, login_as):
    login_as(_user(0))
    assert _assert_json(client.get("/api/models"), 200) == [
        {
            "name": "local",
            "external": False,
            "max_level": 3,
            "max_level_name": "restricted",
            "default": True,
        },
        {
            "name": "gpt-4o-mini",
            "external": True,
            "max_level": 1,
            "max_level_name": "internal",
            "default": False,
        },
    ]


def test_models_do_not_expose_connection_details(client, login_as):
    login_as(_user(3, is_admin=True))
    for model in client.get("/api/models").json():
        assert set(model) == {"name", "external", "max_level", "max_level_name", "default"}


# ---------------------------------------------------------------------------
# /api/ask, /api/documents: JSON even when the client sends a browser Accept


def test_api_ask_json(client, no_db, login_as, monkeypatch):
    user = login_as(_user(1))
    seen: dict[str, Any] = {}

    def fake_answer(session, who, question, model=None, *, policy=None, **kw):
        seen.update(user=who, question=question, model=model)
        return chat.Answer(
            text="It is 5 [1].",
            sources=[chat.Source(number=1, document_id=4, title="Budget")],
            model="local",
            cost_usd=Decimal("0"),
            effective_level=1,
            redactions=0,
            log_id=12,
        )

    monkeypatch.setattr(chat, "answer", fake_answer)
    response = client.post("/api/ask", json={"question": "Budget?", "model": "local"}, headers=HTML)
    data = _assert_json(response, 200)
    assert seen == {"user": user, "question": "Budget?", "model": "local"}
    assert data["text"] == "It is 5 [1]."
    assert data["sources"] == [{"number": 1, "document_id": 4, "title": "Budget"}]
    assert (data["effective_level_name"], data["log_id"]) == ("internal", 12)


def test_api_ask_error_is_json(client, no_db, login_as, monkeypatch):
    login_as(_user(1))

    def fail(*a, **kw):
        raise chat.UnknownModelError("Unknown model 'x'.", log_id=3)

    monkeypatch.setattr(chat, "answer", fail)
    response = client.post("/api/ask", json={"question": "q", "model": "x"}, headers=HTML)
    assert _assert_json(response, 400) == {
        "detail": "Unknown model 'x'.",
        "status": "no_model",
        "log_id": 3,
    }


def test_api_ask_bad_body_is_422_json(client, no_db, login_as):
    login_as(_user(1))
    assert _assert_json(client.post("/api/ask", json={}, headers=HTML), 422)["detail"]


def _doc(**kw: Any) -> Document:
    return Document(
        id=kw.get("id", 4),
        title="Budget",
        filename="budget.txt",
        mime="text/plain",
        level=kw.get("level", 1),
        uploaded_by=None,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_api_documents_list_and_get_json(client, no_db, login_as, monkeypatch):
    user = login_as(_user(1))
    monkeypatch.setattr(
        documents_routes, "visible_documents", lambda s, u: [(_doc(), 2)] if u is user else []
    )
    data = _assert_json(client.get("/api/documents", headers=HTML), 200)
    assert data == [
        {
            "id": 4,
            "title": "Budget",
            "filename": "budget.txt",
            "mime": "text/plain",
            "level": 1,
            "level_name": "internal",
            "uploaded_by": None,
            "created_at": "2026-12-01T00:00:00+00:00",
            "chunks": 2,
        }
    ]

    monkeypatch.setattr(documents_routes, "get_visible_document", lambda s, u, i: _doc(id=i))
    monkeypatch.setattr(
        documents_routes,
        "visible_chunks",
        lambda s, u, d: [SimpleNamespace(text="one"), SimpleNamespace(text="two")],
    )
    data = _assert_json(client.get("/api/documents/4", headers=HTML), 200)
    assert (data["chunks"], data["chunk_texts"]) == (2, ["one", "two"])


def test_api_document_not_visible_is_404_json(client, no_db, login_as, monkeypatch):
    from fastapi import HTTPException

    login_as(_user(0))

    def hidden(s, u, i):
        raise HTTPException(404, documents_routes.NOT_FOUND)

    monkeypatch.setattr(documents_routes, "get_visible_document", hidden)
    assert _assert_json(client.get("/api/documents/9", headers=HTML), 404) == {
        "detail": "document not found"
    }
    login_as(_user(3, is_admin=True))
    assert _assert_json(client.delete("/api/documents/9", headers=HTML), 404) == {
        "detail": "document not found"
    }


def test_no_cors_headers(client, login_as):
    login_as(_user(1))
    response = client.get("/api/me", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
    preflight = client.options(
        "/api/me",
        headers={"origin": "https://evil.example", "access-control-request-method": "GET"},
    )
    assert "access-control-allow-origin" not in preflight.headers
