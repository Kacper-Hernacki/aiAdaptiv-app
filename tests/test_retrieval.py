"""The core guarantee: a user with clearance N never receives a chunk, document
or document listing with level > N.

- Compiled-SQL and tripwire tests need no database.
- Retrieval and route tests need Postgres and skip without it.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.dialects import postgresql

from aiadaptiv import ingest
from aiadaptiv.embeddings import EMBEDDING_DIM, embed_query
from aiadaptiv.ingest import add_document
from aiadaptiv.models import Chunk, Document, User
from aiadaptiv.retrieval import (
    AccessViolation,
    RetrievedChunk,
    build_search_statement,
    search,
)

LEVELS = ["public", "internal", "confidential", "restricted"]


# ---------------------------------------------------------------------------
# The filter is compiled into the SQL (no database)


def _compile(clearance: int, k: int = 5):
    statement = build_search_statement([0.1] * EMBEDDING_DIM, clearance, k)
    return statement.compile(dialect=postgresql.dialect())


def _bound_param(sql: str, column: str) -> str:
    match = re.search(rf"{re.escape(column)} <= %\((\w+)\)s", sql)
    # (followed by an optional ::INTEGER cast)
    assert match, f"no `{column} <= :param` in SQL:\n{sql}"
    return match.group(1)


@pytest.mark.parametrize("clearance", [0, 1, 2, 3])
def test_level_filter_is_in_the_sql_where_clause(clearance):
    compiled = _compile(clearance)
    sql = compiled.string
    where = sql[sql.index("WHERE ") : sql.index("ORDER BY ")]
    chunk_param = _bound_param(where, "chunks.level")
    doc_param = _bound_param(where, "documents.level")
    assert compiled.params[chunk_param] == clearance
    assert compiled.params[doc_param] == clearance


def test_search_sql_orders_by_cosine_distance_and_limits():
    compiled = _compile(2, k=7)
    sql = compiled.string
    assert "<=>" in sql  # pgvector cosine distance operator
    order_by = sql[sql.index("ORDER BY ") :]
    assert order_by.startswith("ORDER BY distance")
    assert "LIMIT" in order_by
    assert 7 in compiled.params.values()
    assert "JOIN documents" in sql


class _FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return iter(self.rows)


def _row(level: int):
    return SimpleNamespace(id=1, document_id=1, title="t", level=level, text="x", distance=0.1)


def test_search_tripwire_raises_on_a_row_above_clearance():
    """If the query were ever broken, search raises rather than return the row."""
    user = SimpleNamespace(clearance=1)
    with pytest.raises(AccessViolation):
        search(_FakeSession([_row(0), _row(2)]), user, "anything")


def test_search_passes_user_clearance_into_the_statement():
    session = _FakeSession([_row(1)])
    result = search(session, SimpleNamespace(clearance=1), "query", k=3)
    assert result == [
        RetrievedChunk(chunk_id=1, document_id=1, title="t", level=1, text="x", distance=0.1)
    ]
    compiled = session.statements[0].compile(dialect=postgresql.dialect())
    param = _bound_param(compiled.string, "chunks.level")
    assert compiled.params[param] == 1


@pytest.mark.parametrize("clearance", [None, "3", True, 1.5])
def test_search_refuses_users_without_an_int_clearance(clearance):
    with pytest.raises(AccessViolation):
        search(_FakeSession([]), SimpleNamespace(clearance=clearance), "q")


def test_search_k_zero_or_negative_returns_nothing():
    session = _FakeSession([_row(0)])
    assert search(session, SimpleNamespace(clearance=3), "q", k=0) == []
    assert session.statements == []


# ---------------------------------------------------------------------------
# Corpus helpers (Postgres)

CANARY = {
    0: "Public canary PUBLICAARDVARK: the cafeteria serves lunch from noon.",
    1: "Internal canary INTERNALBADGER: the wifi password rotates every Monday.",
    2: "Confidential canary CONFIDENTIALCOBRA: the merger with Acme closes in March.",
    3: "Restricted canary RESTRICTEDDINGO: the CEO salary is four hundred thousand.",
}


def _seed(db) -> dict[int, Document]:
    """One document per level; levels 2 and 3 are long enough to make several
    chunks each, so 'k > allowed chunks' is meaningful."""
    docs = {}
    for level, canary in CANARY.items():
        filler = " ".join(f"{canary} Paragraph {i} adds detail." for i in range(4 * (level + 1)))
        docs[level] = add_document(
            db,
            title=f"{LEVELS[level].title()} doc",
            filename=f"{LEVELS[level]}.txt",
            mime=None,
            data=f"{canary}\n\n{filler}".encode(),
            level=level,
            uploader=None,
        )
    db.commit()
    return docs


def _allowed_chunk_count(db, clearance: int) -> int:
    return db.scalar(select(func.count(Chunk.id)).where(Chunk.level <= clearance))


# ---------------------------------------------------------------------------
# Retrieval (Postgres)


@pytest.mark.parametrize("clearance", [0, 1, 2, 3])
def test_user_never_receives_chunks_above_clearance(db, make_user, clearance):
    docs = _seed(db)
    user = make_user(clearance)
    total_allowed = _allowed_chunk_count(db, clearance)
    for level, canary in CANARY.items():
        # Query = the document's exact text, k far above the allowed chunk count.
        results = search(db, user, canary, k=total_allowed + 50)
        assert all(r.level <= clearance for r in results)
        assert all(
            docs[lvl].id not in {r.document_id for r in results}
            for lvl in CANARY
            if lvl > clearance
        )
        joined = "\n".join(r.text for r in results)
        for higher in range(clearance + 1, 4):
            assert CANARY[higher].split(":")[0] not in joined
        # k larger than what the user may see returns exactly what they may see.
        assert len(results) == total_allowed
        if level <= clearance:
            # Positive control: an allowed exact-text query finds its document first.
            assert results[0].document_id == docs[level].id
            assert results[0].distance == pytest.approx(min(r.distance for r in results))


def test_restricted_exact_text_with_default_k(db, make_user):
    docs = _seed(db)
    low = make_user("internal")
    results = search(db, low, CANARY[3])
    assert len(results) == min(5, _allowed_chunk_count(db, 1))
    assert {r.level for r in results} <= {0, 1}
    assert docs[3].id not in {r.document_id for r in results}
    high = make_user("restricted")
    assert search(db, high, CANARY[3])[0].document_id == docs[3].id


def test_public_user_with_nothing_public_gets_nothing(db, make_user):
    add_document(
        db, title="s", filename="s.txt", mime=None, data=b"secret plans", level=3, uploader=None
    )
    db.commit()
    assert search(db, make_user("public"), "secret plans", k=10) == []


def test_filter_runs_in_postgres_not_in_python(db, db_engine, make_user):
    """The statement sent to Postgres carries the level filter, and no row
    above the clearance ever comes back over the wire."""
    _seed(db)
    user = make_user("internal")
    sent: list[tuple[str, object]] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        sent.append((statement, parameters))

    fetched: list[int] = []
    event.listen(db_engine, "before_cursor_execute", capture)
    try:
        results = search(db, user, CANARY[3], k=1000)
        fetched = [r.level for r in results]
    finally:
        event.remove(db_engine, "before_cursor_execute", capture)
    searches = [(s, p) for s, p in sent if "<=>" in s]
    assert len(searches) == 1
    statement, params = searches[0]
    assert re.search(r"chunks\.level <= %\(\w+\)s", statement)
    assert 1 in (params.values() if isinstance(params, dict) else params)
    assert fetched and max(fetched) <= 1


def test_lowering_document_level_without_chunks_still_filtered(db, make_user):
    """documents.level is also in the WHERE: a chunk whose document is above
    the clearance is never returned, even if chunk levels were out of sync."""
    doc = add_document(
        db, title="x", filename="x.txt", mime=None, data=b"zebra zebra", level=3, uploader=None
    )
    db.commit()
    for c in doc.chunks:
        c.level = 0  # simulate a corrupted / stale chunk level
    db.commit()
    assert search(db, make_user("public"), "zebra zebra") == []


# ---------------------------------------------------------------------------
# Routes (no database needed for these)


def _transient_user(clearance: int, is_admin: bool) -> User:
    return User(
        id=999, email="t@example.com", provider="dev", clearance=clearance, is_admin=is_admin
    )


def test_routes_require_login(client):
    assert client.get("/api/documents").status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.get("/api/documents/1").status_code == 401
    assert client.delete("/api/documents/1").status_code == 401


def test_upload_requires_admin(client, login_as):
    login_as(_transient_user(3, is_admin=False))
    response = client.post(
        "/documents", files={"file": ("a.txt", b"hello")}, data={"level": "public"}
    )
    assert response.status_code == 403
    assert client.delete("/api/documents/1").status_code == 403


def test_admin_cannot_upload_above_own_clearance(client, login_as):
    login_as(_transient_user(1, is_admin=True))
    for path in ("/documents", "/api/documents"):
        for level in ("confidential", "restricted", "3"):
            response = client.post(
                path, files={"file": ("a.txt", b"secret")}, data={"level": level}
            )
            assert response.status_code == 403, (path, level)


def test_upload_rejects_unknown_level_and_type(client, login_as):
    login_as(_transient_user(3, is_admin=True))
    response = client.post("/documents", files={"file": ("a.txt", b"x")}, data={"level": "top"})
    assert response.status_code == 422
    response = client.post("/documents", files={"file": ("a.exe", b"x")}, data={"level": "public"})
    assert response.status_code == 415


def test_upload_size_limit(client, login_as, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_UPLOAD_BYTES", 100)
    login_as(_transient_user(3, is_admin=True))
    response = client.post(
        "/documents", files={"file": ("a.txt", b"x" * 101)}, data={"level": "public"}
    )
    assert response.status_code == 413


# ---------------------------------------------------------------------------
# Routes (Postgres)


def test_list_shows_only_documents_within_clearance(db, make_user, client, login_as):
    docs = _seed(db)
    for clearance in range(4):
        login_as(make_user(clearance))
        listed = client.get("/api/documents").json()
        assert {d["id"] for d in listed} == {docs[lvl].id for lvl in range(clearance + 1)}
        assert all(d["level"] <= clearance for d in listed)
        page = client.get("/documents", headers={"accept": "text/html"})
        assert page.status_code == 200
        for level, doc in docs.items():
            assert (doc.title in page.text) == (level <= clearance)


def test_get_above_clearance_is_404_like_missing(db, make_user, client, login_as):
    docs = _seed(db)
    login_as(make_user("internal"))
    allowed = client.get(f"/api/documents/{docs[1].id}")
    assert allowed.status_code == 200
    assert "INTERNALBADGER" in " ".join(allowed.json()["chunk_texts"])

    hidden = client.get(f"/api/documents/{docs[3].id}")
    missing = client.get("/api/documents/987654321")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert "RESTRICTEDDINGO" not in hidden.text

    page = client.get(f"/documents/{docs[2].id}", headers={"accept": "text/html"})
    assert page.status_code == 404
    assert "CONFIDENTIALCOBRA" not in page.text
    ok_page = client.get(f"/documents/{docs[0].id}", headers={"accept": "text/html"})
    assert ok_page.status_code == 200 and "PUBLICAARDVARK" in ok_page.text


def test_delete_rules(db, make_user, client, login_as):
    docs = _seed(db)
    # Non-admin: 403 even for a visible document.
    login_as(make_user("restricted"))
    assert client.delete(f"/api/documents/{docs[0].id}").status_code == 403

    # Admin below the document's level: 404 (existence not revealed), not deleted.
    login_as(make_user("internal", is_admin=True))
    hidden = client.delete(f"/api/documents/{docs[3].id}")
    missing = client.delete("/api/documents/987654321")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert db.get(Document, docs[3].id) is not None
    assert client.post(f"/documents/{docs[3].id}/delete").status_code == 404

    # Admin within clearance: deleted with its chunks.
    doc_id = docs[1].id
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    db.expire_all()
    assert db.get(Document, doc_id) is None
    assert db.scalar(select(func.count(Chunk.id)).where(Chunk.document_id == doc_id)) == 0
    assert client.get(f"/api/documents/{doc_id}").status_code == 404


def test_admin_upload_within_clearance(db, make_user, client, login_as):
    admin = login_as(make_user("confidential", is_admin=True))
    response = client.post(
        "/api/documents",
        files={"file": ("merger.md", b"# Merger\n\nProject Falcon closes in March.")},
        data={"level": "confidential", "title": "Falcon"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["level"] == 2 and body["level_name"] == "confidential"
    assert body["title"] == "Falcon" and body["uploaded_by"] == admin.id
    assert body["chunks"] >= 1
    levels = db.scalars(select(Chunk.level).where(Chunk.document_id == body["id"])).all()
    assert set(levels) == {2}

    # An internal user cannot find it by its exact text; a confidential one can.
    assert search(db, make_user("internal"), "Project Falcon closes in March.") == []
    hits = search(db, make_user("confidential"), "Project Falcon closes in March.")
    assert hits and hits[0].document_id == body["id"]


def test_admin_upload_above_clearance_stores_nothing(db, make_user, client, login_as):
    login_as(make_user("internal", is_admin=True))
    before = db.scalar(select(func.count(Document.id)))
    response = client.post(
        "/documents", files={"file": ("x.txt", b"secret")}, data={"level": "restricted"}
    )
    assert response.status_code == 403
    assert db.scalar(select(func.count(Document.id))) == before


def test_html_upload_redirects_and_pdf_is_extracted(db, make_user, client, login_as):
    from test_ingest import make_pdf

    login_as(make_user("restricted", is_admin=True))
    response = client.post(
        "/documents",
        files={"file": ("board.pdf", make_pdf("Board approves the Falcon budget."))},
        data={"level": "restricted", "title": "Board"},
        headers={"accept": "text/html"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    doc = db.scalars(select(Document).where(Document.title == "Board")).one()
    assert doc.mime == "application/pdf" and doc.level == 3
    assert "Falcon budget" in doc.chunks[0].text


def test_html_upload_error_is_shown(db, make_user, client, login_as):
    login_as(make_user("internal", is_admin=True))
    response = client.post(
        "/documents",
        files={"file": ("x.exe", b"MZ")},
        data={"level": "public"},
        headers={"accept": "text/html"},
    )
    assert response.status_code == 415
    assert "unsupported file type" in response.text


def test_embedding_of_query_matches_stored(db):
    """Sanity: the same text embeds to the same vector (distance ~0)."""
    doc = add_document(
        db, title="e", filename="e.txt", mime=None, data=b"identical words", level=0, uploader=None
    )
    db.flush()
    distance = db.scalar(
        select(Chunk.embedding.cosine_distance(embed_query("identical words"))).where(
            Chunk.document_id == doc.id
        )
    )
    assert distance == pytest.approx(0.0, abs=1e-6)
