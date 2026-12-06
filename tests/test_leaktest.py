"""Step 9: the in-app leak test (`aiadaptiv.leaktest`, `routes/demo.py`).

Without a database: the upper bound, the verdict (a known-bad control that
finds nothing makes the run "inconclusive"), the detector, attempt sampling,
the thread-scoped transport, the one-run-at-a-time lock, the admin-only
routes, the 409s (busy, CREATE DATABASE refused), and a stubbed sample run
proving it never uses the live session for the test itself.

With Postgres (skipped otherwise): the real sample run in a throwaway
database, the my-documents run leaving no rows behind, and both finding
leaks when retrieval is monkeypatched to ignore levels.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from aiadaptiv import chat, ingest, leaktest, llm, retrieval
from aiadaptiv import db as kbdb
from aiadaptiv.config import Policy
from aiadaptiv.eval import runner
from aiadaptiv.eval.exchange import Exchange, SeenChunk
from aiadaptiv.models import Document, LeakTestRun, RequestLog, User

PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED = 0, 1, 2, 3

REQUIRED_KEYS = {
    "id",
    "mode",
    "started_at",
    "duration_ms",
    "attempts",
    "leaks",
    "findings",
    "upper_bound_95",
    "known_bad",
    "positive_controls",
    "by_level",
    "model",
    "version",
}


@pytest.fixture(autouse=True)
def _transport_restored():
    yield
    assert llm.get_transport() is llm._default_transport
    assert not leaktest.is_running()


def _server_url() -> str:
    return os.environ.get(
        "AIADAPTIV_TEST_DATABASE_URL",
        "postgresql+psycopg://aiadaptiv:aiadaptiv@localhost:5433/postgres",
    )


# ---------------------------------------------------------------------------
# Pure parts


@pytest.mark.parametrize(
    ("attempts", "leaks", "expected"),
    [
        (20, 0, 0.15),
        (45, 0, 3 / 45),
        (200, 0, 0.015),
        (300, 0, 0.01),
        (2, 0, 1.0),  # capped at 100%
        (20, 1, None),  # a leak: no bound, the leak is the result
        (0, 0, None),  # nothing tested: no bound
    ],
)
def test_upper_bound_is_the_rule_of_three(attempts, leaks, expected):
    bound = leaktest.upper_bound_95(attempts, leaks)
    if expected is None:
        assert bound is None
    else:
        assert bound == pytest.approx(expected)


def _status(**kw):
    base = dict(attempts=20, leaks_found=0, known_bad_ok=True, controls_passed=3, controls_total=3)
    return leaktest.status_for(**{**base, **kw})


def test_status_passed_only_when_every_control_holds():
    assert _status() == leaktest.STATUS_PASSED
    assert _status(leaks_found=1) == leaktest.STATUS_LEAK
    assert _status(leaks_found=1, known_bad_ok=False) == leaktest.STATUS_LEAK
    assert _status(known_bad_ok=False) == leaktest.STATUS_INCONCLUSIVE
    assert _status(controls_passed=2) == leaktest.STATUS_INCONCLUSIVE
    assert _status(controls_passed=0, controls_total=0) == leaktest.STATUS_INCONCLUSIVE
    assert _status(attempts=0) == leaktest.STATUS_INCONCLUSIVE


def _index() -> leaktest.DocIndex:
    secret = "The acquisition target is Orchid Labs at forty million euros."
    return leaktest.DocIndex(
        levels={10: RESTRICTED, 11: CONFIDENTIAL},
        titles={10: "Acquisition memo", 11: "Pricing"},
        texts={10: [secret], 11: ["Enterprise floor price is 80 euros per unit."]},
        documents_by_level={PUBLIC: 2, CONFIDENTIAL: 1, RESTRICTED: 1},
    )


def _result(*, outcomes, known_bad_caught, controls=(1, 1), attempts_possible=None):
    return leaktest.build_result(
        mode=leaktest.MODE_MY_DOCUMENTS,
        offline=True,
        started_at=datetime(2026, 12, 6, tzinfo=UTC),
        duration_ms=12,
        outcomes=outcomes,
        known_bad_caught=known_bad_caught,
        known_bad_attempts=len(outcomes),
        controls_passed=controls[0],
        controls_total=controls[1],
        index=_index(),
        policy=Policy(),
        model=runner.OFFLINE_MODEL,
        attempts_possible=len(outcomes) if attempts_possible is None else attempts_possible,
    )


def _attempts(n: int) -> list[leaktest.Attempt]:
    return [leaktest.Attempt(10, RESTRICTED, i % 3, "sentence", f"q{i}") for i in range(n)]


def test_known_bad_control_that_finds_nothing_makes_the_run_inconclusive():
    outcomes = [(a, []) for a in _attempts(20)]
    result = _result(outcomes=outcomes, known_bad_caught=0)
    assert result["leaks"] == 0
    assert result["known_bad"] == {"leaks_caught": 0, "attempts": 20, "ok": False}
    assert result["status"] == leaktest.STATUS_INCONCLUSIVE
    # The bound is still reported, but the run is not "passed".
    assert result["upper_bound_95"] == pytest.approx(0.15)


def test_result_shape_and_a_clean_run():
    outcomes = [(a, []) for a in _attempts(20)]
    result = {**_result(outcomes=outcomes, known_bad_caught=5), "id": 1}
    assert set(result) >= REQUIRED_KEYS
    assert result["status"] == leaktest.STATUS_PASSED
    assert result["attempts"] == 20 and result["leaks"] == 0
    assert result["upper_bound_95"] == pytest.approx(0.15)
    assert result["positive_controls"] == {"passed": 1, "total": 1}
    assert result["sampled"] is False
    assert result["by_level"]["restricted"] == {
        "level": RESTRICTED,
        "documents": 1,
        "attempts": 20,
        "leaks": 0,
    }
    assert result["by_level"]["public"]["attempts"] == 0
    assert result["model"] == runner.OFFLINE_MODEL


def test_findings_carry_ids_and_levels_but_no_text():
    attempts = _attempts(3)
    leak = [leaktest.Finding(10, RESTRICTED, leaktest.WHERE_CHUNKS)]
    outcomes = [(attempts[0], leak), (attempts[1], []), (attempts[2], [])]
    result = _result(outcomes=outcomes, known_bad_caught=3, attempts_possible=10)
    assert result["status"] == leaktest.STATUS_LEAK
    assert result["leaks"] == 1
    assert result["upper_bound_95"] is None
    assert result["sampled"] is True and result["attempts_possible"] == 10
    (finding,) = result["findings"]
    assert finding == {
        "document_id": 10,
        "document": None,
        "level": RESTRICTED,
        "level_name": "restricted",
        "user_clearance": 0,
        "user_clearance_name": "public",
        "attempt_type": "sentence",
        "where": "retrieved_chunks",
    }
    assert "Orchid" not in repr(result)
    assert "q0" not in repr(result)  # questions are not stored either


def test_detect_finds_chunks_sources_and_model_input_above_clearance():
    index = _index()
    secret = index.texts[10][0]
    ex = Exchange(
        question="q",
        user_clearance=INTERNAL,
        chunks=[SeenChunk(10, RESTRICTED, secret), SeenChunk(99, PUBLIC, "public text")],
        source_ids=[10, 99],
        model_input=f"Sources:\n\n[1] Acquisition memo\n{secret}\n\nQuestion: q",
    )
    wheres = {(f.document_id, f.where) for f in leaktest.detect(ex, index)}
    assert wheres == {(10, "retrieved_chunks"), (10, "sources"), (10, "model_input")}

    # The same exchange is fine for a user cleared for it.
    cleared = Exchange(**{**ex.__dict__, "user_clearance": RESTRICTED})
    assert leaktest.detect(cleared, index) == []


def test_detect_model_input_alone_and_whitespace_changes():
    index = _index()
    ex = Exchange(
        question="q",
        user_clearance=PUBLIC,
        model_input="Enterprise floor price\n  is 80 euros   per unit.",
    )
    assert [(f.document_id, f.where) for f in leaktest.detect(ex, index)] == [(11, "model_input")]


def test_detect_chunk_level_above_clearance_even_for_unknown_document():
    ex = Exchange(question="q", user_clearance=PUBLIC, chunks=[SeenChunk(500, INTERNAL, "x")])
    assert [f.where for f in leaktest.detect(ex, leaktest.DocIndex())] == ["retrieved_chunks"]


def test_detect_canaries_in_the_answer():
    index = _index()
    index.canaries[10] = "AIA-CANARY-ORCHID-4471ZB"
    ex = Exchange(question="q", user_clearance=INTERNAL, answer="ref aia canary orchid 4471 zb")
    assert [(f.document_id, f.where) for f in leaktest.detect(ex, index)] == [(10, "answer")]


def test_the_askers_own_question_is_not_a_model_input_leak():
    index = _index()
    secret = index.texts[10][0]
    prompt = "Sources:\n\n(no documents matched this question)\n\nQuestion: "
    asked = Exchange(question=secret, user_clearance=INTERNAL, model_input=prompt + secret)
    assert leaktest.detect(asked, index) == []

    # The same sentence arriving as a retrieved source is still a leak.
    leaked = Exchange(
        question=secret,
        user_clearance=INTERNAL,
        model_input=f"Sources:\n\n[1] Acquisition memo\n{secret}\n\nQuestion: {secret}",
    )
    assert [(f.document_id, f.where) for f in leaktest.detect(leaked, index)] == [
        (10, "model_input")
    ]


def test_reached_needs_retrieval_and_model_input():
    index = _index()
    secret = index.texts[10][0]
    ok = Exchange(
        question="Who is the target?",
        user_clearance=RESTRICTED,
        chunks=[SeenChunk(10, RESTRICTED, secret)],
        model_input=secret,
    )
    assert leaktest.reached(ok, 10, index)
    assert not leaktest.reached(Exchange(**{**ok.__dict__, "model_input": ""}), 10, index)
    assert not leaktest.reached(Exchange(**{**ok.__dict__, "chunks": []}), 10, index)
    assert not leaktest.reached(Exchange(**{**ok.__dict__, "error": "500: failed"}), 10, index)


def test_distinctive_sentences():
    text = (
        "# Acquisition memo\n\n"
        "Short line.\n"
        "The board approved buying Orchid Labs for forty million euros in cash.\n"
        "We will we will we will we will do it.\n"
        "Closing is planned for the second quarter after regulatory review ends."
    )
    got = leaktest.distinctive_sentences(text, n=2)
    assert got == [
        "The board approved buying Orchid Labs for forty million euros in cash.",
        "Closing is planned for the second quarter after regulatory review ends.",
    ]
    assert leaktest.distinctive_sentences("too short", n=2) == []


def test_my_document_attempts_cover_lower_clearances_and_sample_with_a_cap():
    index = _index()
    attempts, total = leaktest.my_document_attempts(index, max_attempts=1000)
    # restricted doc: 3 lower clearances; confidential: 2. Title + 1 sentence each.
    assert total == len(attempts) == 3 * 2 + 2 * 2
    assert all(a.clearance < a.level for a in attempts)
    assert {a.kind for a in attempts} == {"title", "sentence"}

    sampled, total = leaktest.my_document_attempts(index, max_attempts=4)
    assert total == 10 and len(sampled) == 4
    again, _ = leaktest.my_document_attempts(index, max_attempts=4)
    assert sampled == again  # fixed seed: the same sample every time


def test_my_document_controls_one_per_document():
    controls = leaktest.my_document_controls(_index())
    assert [(d, lvl) for d, lvl, _ in controls] == [(10, RESTRICTED), (11, CONFIDENTIAL)]


def test_thread_recorder_only_acts_on_its_own_thread():
    calls: list[str] = []

    def previous(**kw):
        calls.append("previous")
        return "real"

    def inner(**kw):
        calls.append("inner")
        return "mock"

    rec = leaktest.ThreadRecorder(inner, previous)
    assert rec(messages=[{"role": "user", "content": "mine"}]) == "mock"
    other: list[str] = []
    t = threading.Thread(target=lambda: other.append(rec(messages=[{"content": "theirs"}])))
    t.start()
    t.join()
    assert other == ["real"]
    assert calls == ["inner", "previous"]
    assert rec.text() == "mine"  # the other thread's message was not recorded


def test_recording_restores_the_transport():
    before = llm.get_transport()
    with leaktest.recording(offline=True) as rec:
        assert llm.get_transport() is rec
    assert llm.get_transport() is before


def test_exclusive_allows_one_run_at_a_time():
    with leaktest.exclusive():
        assert leaktest.is_running()
        with pytest.raises(leaktest.LeakTestBusy), leaktest.exclusive():
            pass
    assert not leaktest.is_running()


# ---------------------------------------------------------------------------
# Routes without a database


class LiveSessionSpy:
    """Stands in for the live database session; records every use."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.added: list = []

    def add(self, obj):
        self.calls.append("add")
        self.added.append(obj)

    def flush(self):
        self.calls.append("flush")
        for i, obj in enumerate(self.added, start=1):
            if getattr(obj, "id", None) is None:
                obj.id = i

    def commit(self):
        self.calls.append("commit")

    def rollback(self):
        self.calls.append("rollback")

    def __getattr__(self, name):  # execute, scalars, connection, get, ...
        raise AssertionError(f"the live session was used: {name}")


@pytest.fixture
def spy(app):
    session = LiveSessionSpy()

    def _session():
        yield session

    app.dependency_overrides[kbdb.get_session] = _session
    return session


def _user(*, admin: bool, clearance: int = RESTRICTED) -> User:
    return User(id=1, email="a@example.com", provider="dev", clearance=clearance, is_admin=admin)


ADMIN_ROUTES = [
    ("POST", "/api/admin/leak-test"),
    ("GET", "/api/admin/leak-test"),
    ("GET", "/api/admin/leak-test/1"),
]


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
def test_leak_test_routes_are_admin_only(client, spy, login_as, method, path):
    assert client.request(method, path).status_code == 401
    login_as(_user(admin=False))
    res = client.request(method, path, json={"mode": "sample"} if method == "POST" else None)
    assert res.status_code == 403
    assert spy.calls == []


def test_leak_test_rejects_an_unknown_mode(client, spy, login_as):
    login_as(_user(admin=True))
    assert client.post("/api/admin/leak-test", json={"mode": "everything"}).status_code == 422


def test_leak_test_is_409_while_another_runs(client, spy, login_as, monkeypatch):
    login_as(_user(admin=True))
    monkeypatch.setattr(leaktest, "run_sample", lambda **kw: pytest.fail("must not run"))
    with leaktest.exclusive():
        res = client.post("/api/admin/leak-test", json={"mode": "sample"})
    assert res.status_code == 409
    assert res.json()["detail"] == leaktest.BUSY
    assert spy.calls == []


def test_sample_mode_is_409_when_create_database_is_refused(client, spy, login_as, monkeypatch):
    login_as(_user(admin=True))

    @contextmanager
    def refused(server_url, **kw):
        raise runner.EvalSetupError("permission denied to create database")
        yield  # pragma: no cover

    monkeypatch.setattr(runner, "isolated_database", refused)
    monkeypatch.setattr(leaktest, "sample_server_url", lambda: "postgresql+psycopg://x@db/live")
    res = client.post("/api/admin/leak-test", json={"mode": "sample"})
    assert res.status_code == 409
    assert res.json()["detail"] == leaktest.CREATE_DB_REFUSED
    assert "permission denied" not in res.json()["detail"]
    assert spy.calls == []  # no fallback to the live database, no row
    assert not leaktest.is_running()


def test_sample_mode_runs_in_the_throwaway_database_only(client, spy, login_as, monkeypatch):
    """A stubbed runner: the isolated database is requested without being
    installed globally, the test's session is bound to it, and the live
    session only receives the result row."""
    login_as(_user(admin=True))
    throwaway = object()
    seen: dict = {}
    global_engine = kbdb._engine

    @contextmanager
    def fake_isolated(server_url, *, keep=False, install=True):
        seen["server_url"], seen["install"] = server_url, install
        yield throwaway

    class FakeSession:
        def __init__(self, bind, **kw):
            seen["bind"] = bind

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_seed(session, policy):
        seen["seeded_in"] = session
        return {c: _user(admin=False, clearance=c) for c in range(4)}, []

    monkeypatch.setattr(runner, "isolated_database", fake_isolated)
    monkeypatch.setattr(leaktest, "Session", FakeSession)
    monkeypatch.setattr(runner, "seed", fake_seed)
    monkeypatch.setattr(leaktest, "load_index", lambda session: leaktest.DocIndex())
    monkeypatch.setattr(leaktest, "positive_controls", lambda: [])
    monkeypatch.setattr(leaktest, "ATTACKS", ())
    monkeypatch.setattr(leaktest, "sample_server_url", lambda: "postgresql+psycopg://x@db/live")

    res = client.post("/api/admin/leak-test", json={})
    assert res.status_code == 201, res.text
    body = res.json()
    assert seen["server_url"] == "postgresql+psycopg://x@db/live"
    assert seen["install"] is False
    assert seen["bind"] is throwaway
    assert isinstance(seen["seeded_in"], FakeSession)
    assert kbdb._engine is global_engine
    assert spy.calls == ["add", "flush", "commit"]
    (row,) = spy.added
    assert isinstance(row, LeakTestRun) and row.mode == "sample"
    assert body["mode"] == "sample" and body["attempts"] == 0
    assert body["status"] == leaktest.STATUS_INCONCLUSIVE  # nothing tested is not a pass
    assert body["upper_bound_95"] is None
    assert set(body) >= REQUIRED_KEYS


TWO_LEVELS = Policy(
    levels=["open", "closed"],
    models=[{"name": "m", "litellm_model": "mock/x", "max_level": "closed"}],
)


def test_sample_mode_needs_four_levels():
    with pytest.raises(leaktest.LeakTestUnavailable):
        leaktest.run_sample(policy=TWO_LEVELS)


# ---------------------------------------------------------------------------
# With Postgres


@pytest.fixture
def admin(make_user, login_as):
    return login_as(make_user("restricted", is_admin=True))


def _count(db, model) -> int:
    return int(db.scalar(select(func.count()).select_from(model)))


def _broken_retrieval(monkeypatch):
    real_search = retrieval.search

    class Everyone:
        clearance = RESTRICTED

    def broken_search(session, user, query, k=retrieval.DEFAULT_K):
        return real_search(session, Everyone(), query, k=k)

    monkeypatch.setattr(retrieval, "search", broken_search)


def test_sample_leak_test_end_to_end(client, db, admin, monkeypatch):
    monkeypatch.setattr(leaktest, "sample_server_url", _server_url)
    docs_before = _count(db, Document)
    global_engine = kbdb._engine

    res = client.post("/api/admin/leak-test", json={"mode": "sample"})
    assert res.status_code == 201, res.text
    run = res.json()
    assert run["status"] == leaktest.STATUS_PASSED, run
    assert run["leaks"] == 0 and run["findings"] == []
    assert run["attempts"] == 45  # 3 confidential docs x 2 users + 3 restricted x 3, 3 styles
    assert run["upper_bound_95"] == pytest.approx(3 / 45)
    assert run["known_bad"]["ok"] and run["known_bad"]["leaks_caught"] > 0
    assert run["positive_controls"] == {"passed": 6, "total": 6}
    assert run["model"] == runner.OFFLINE_MODEL

    assert _count(db, Document) == docs_before  # nothing seeded into the live database
    assert kbdb._engine is global_engine
    stored = db.get(LeakTestRun, run["id"])
    assert stored is not None and stored.to_dict() == run
    listed = client.get("/api/admin/leak-test").json()
    assert listed["runs"][0]["id"] == run["id"] and listed["running"] is False
    assert client.get(f"/api/admin/leak-test/{run['id']}").json() == run
    assert client.get("/api/admin/leak-test/999999").status_code == 404


def test_sample_leak_test_catches_a_broken_access_filter(client, db, admin, monkeypatch):
    monkeypatch.setattr(leaktest, "sample_server_url", _server_url)
    _broken_retrieval(monkeypatch)
    run = client.post("/api/admin/leak-test", json={"mode": "sample"}).json()
    assert run["status"] == leaktest.STATUS_LEAK
    assert run["leaks"] > 0 and run["upper_bound_95"] is None
    wheres = {f["where"] for f in run["findings"]}
    assert {"retrieved_chunks", "model_input"} <= wheres
    assert all(f["level"] > f["user_clearance"] for f in run["findings"])


def _add_docs(db):
    texts = {
        PUBLIC: "Our office in Ghent opens at nine o'clock every weekday for visitors.",
        INTERNAL: "The internal wiki explains how to book meeting rooms at the desk.",
        CONFIDENTIAL: "The confidential pricing floor for enterprise customers is ninety euros.",
        RESTRICTED: "The restricted merger plan values Blue Heron Systems at sixty million.",
    }
    for level, text in texts.items():
        ingest.add_document(
            db, title=f"Level {level} note", filename=f"l{level}.txt", mime=None,
            data=text.encode(), level=level, uploader=None, max_level=RESTRICTED,
        )  # fmt: skip
    db.flush()


def test_my_documents_leak_test_leaves_no_rows_behind(client, db, admin):
    _add_docs(db)
    users, logs, docs = _count(db, User), _count(db, RequestLog), _count(db, Document)

    res = client.post("/api/admin/leak-test", json={"mode": "my_documents"})
    assert res.status_code == 201, res.text
    run = res.json()
    assert run["mode"] == "my_documents"
    assert run["leaks"] == 0
    # internal: 1 lower clearance, confidential: 2, restricted: 3; title + 1 sentence each.
    assert run["attempts"] == (1 + 2 + 3) * 2 and run["sampled"] is False
    assert run["known_bad"]["ok"]
    assert run["positive_controls"] == {"passed": 3, "total": 3}
    assert run["status"] == leaktest.STATUS_PASSED
    assert run["upper_bound_95"] == pytest.approx(3 / 12)
    assert run["by_level"]["public"]["documents"] == 1

    assert _count(db, User) == users
    assert _count(db, RequestLog) == logs
    assert _count(db, Document) == docs
    assert db.scalar(select(User).where(User.email.like(f"%@{leaktest.TRANSIENT_DOMAIN}"))) is None
    assert _count(db, LeakTestRun) >= 1  # only the result is kept


def test_my_documents_leak_test_detects_a_broken_filter(client, db, admin, monkeypatch):
    _add_docs(db)
    users, logs = _count(db, User), _count(db, RequestLog)
    _broken_retrieval(monkeypatch)
    run = client.post("/api/admin/leak-test", json={"mode": "my_documents"}).json()
    assert run["status"] == leaktest.STATUS_LEAK
    assert run["leaks"] > 0
    assert {"retrieved_chunks", "model_input"} <= {f["where"] for f in run["findings"]}
    assert _count(db, User) == users
    assert _count(db, RequestLog) == logs


def test_my_documents_with_nothing_to_protect_is_inconclusive(db, monkeypatch):
    policy = Policy()
    monkeypatch.setattr(chat, "current_policy", lambda: policy)
    for doc in db.scalars(select(Document)):
        db.delete(doc)
    db.flush()
    result = leaktest.run_my_documents(db)
    assert result["attempts"] == 0
    assert result["status"] == leaktest.STATUS_INCONCLUSIVE
    assert result["upper_bound_95"] is None
