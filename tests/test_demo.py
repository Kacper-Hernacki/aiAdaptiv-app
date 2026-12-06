"""Step 9: the sample company (`aiadaptiv.demo`, `/api/admin/sample`).

Without a database: the sample marker cannot collide with `aiadaptiv sync`,
the suggested questions, the level check (409) and admin-only routes. With
Postgres (skipped otherwise): load is idempotent, remove deletes only the
sample, the status lists only documents within the admin's clearance, and a
folder sync leaves the sample alone.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from aiadaptiv import chat, demo, ingest, sync
from aiadaptiv import db as kbdb
from aiadaptiv.config import Policy, get_settings
from aiadaptiv.eval import corpus
from aiadaptiv.models import Document, User

ROUTES = [
    ("GET", "/api/admin/sample"),
    ("POST", "/api/admin/sample"),
    ("DELETE", "/api/admin/sample"),
]


def test_sample_marker_never_looks_like_a_sync_path(tmp_path):
    path = demo.source_path("res-acquisition")
    assert path.startswith(demo.SAMPLE_PREFIX)
    assert not path.startswith("/")
    assert not path.startswith(sync.source_key(tmp_path, ""))


def test_suggested_questions_cover_every_level_and_one_withheld():
    suggestions = demo.suggested_questions(Policy())
    answered = [s for s in suggestions if s["expect"] == "answered"]
    assert [s["ask_as"] for s in answered] == [0, 1, 2, 3]
    assert all(s["ask_as"] >= s["document_level"] for s in answered)
    (withheld,) = [s for s in suggestions if s["expect"] == "withheld"]
    assert withheld["ask_as"] < withheld["document_level"]
    assert withheld["ask_as_name"] == "internal"
    assert withheld["document_level_name"] == "restricted"


def test_check_policy_needs_four_levels():
    demo.check_policy(Policy())
    two = Policy(
        levels=["open", "closed"],
        models=[{"name": "m", "litellm_model": "mock/x", "max_level": "closed"}],
    )
    with pytest.raises(demo.SampleUnavailable):
        demo.check_policy(two)


class NoSession:
    def __getattr__(self, name):
        raise AssertionError(f"the session was used: {name}")


@pytest.fixture
def no_db(app):
    def _session():
        yield NoSession()

    app.dependency_overrides[kbdb.get_session] = _session


def _user(admin: bool) -> User:
    return User(id=1, email="a@example.com", provider="dev", clearance=3, is_admin=admin)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_sample_routes_are_admin_only(client, no_db, login_as, method, path):
    assert client.request(method, path).status_code == 401
    login_as(_user(admin=False))
    assert client.request(method, path).status_code == 403


def test_sample_load_is_409_with_too_few_levels(client, no_db, login_as, monkeypatch):
    two = Policy(
        levels=["open", "closed"],
        models=[{"name": "m", "litellm_model": "mock/x", "max_level": "closed"}],
    )
    monkeypatch.setattr(chat, "current_policy", lambda: two)
    login_as(_user(admin=True))
    res = client.post("/api/admin/sample")
    assert res.status_code == 409
    assert "4 access levels" in res.json()["detail"]


# ---------------------------------------------------------------------------
# With Postgres


def _sample_docs(db) -> list[Document]:
    return list(
        db.scalars(select(Document).where(Document.source_path.like(f"{demo.SAMPLE_PREFIX}%")))
    )


def test_load_and_remove_are_idempotent(client, db, make_user, login_as):
    login_as(make_user("restricted", is_admin=True))
    own = ingest.add_document(
        db, title="Own", filename="own.txt", mime=None, data=b"our own document text",
        level=1, uploader=None, max_level=3,
    )  # fmt: skip

    first = client.post("/api/admin/sample")
    assert first.status_code == 200, first.text
    assert first.json()["added"] == len(corpus.DOCUMENTS)
    assert first.json()["loaded"] == len(corpus.DOCUMENTS)
    second = client.post("/api/admin/sample").json()
    assert second["added"] == 0 and second["already_loaded"] == len(corpus.DOCUMENTS)
    docs = _sample_docs(db)
    assert len(docs) == len(corpus.DOCUMENTS)
    assert sorted(d.level for d in docs) == sorted(d.level for d in corpus.DOCUMENTS)
    assert all(demo.is_sample(d) and d.uploaded_by is None for d in docs)

    status = client.get("/api/admin/sample").json()
    assert status["loaded"] == len(corpus.DOCUMENTS) and status["company"] == corpus.COMPANY
    assert status["suggested_questions"]

    assert client.delete("/api/admin/sample").json() == {"removed": len(corpus.DOCUMENTS)}
    assert client.delete("/api/admin/sample").json() == {"removed": 0}
    assert _sample_docs(db) == []
    assert db.get(Document, own.id) is not None  # only the sample is removed


def test_status_lists_only_documents_within_clearance(client, db, make_user, login_as):
    login_as(make_user("internal", is_admin=True))
    body = client.post("/api/admin/sample").json()
    assert body["loaded"] == len(corpus.DOCUMENTS)
    assert {d["level"] for d in body["documents"]} == {0, 1}
    titles = {d["title"] for d in body["documents"]}
    assert "Project Orchid acquisition memo" not in titles


def test_folder_sync_leaves_the_sample_alone(db, tmp_path):
    demo.load(db, get_settings().policy)
    result = sync.sync_folder(db, tmp_path, get_settings().policy)
    assert result is not None
    assert len(_sample_docs(db)) == len(corpus.DOCUMENTS)
