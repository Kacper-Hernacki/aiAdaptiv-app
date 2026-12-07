"""Step 7: the one-command eval (`aiadaptiv eval`).

Corpus, scoring, leak detection, report writing and the offline mock model
are tested without a database or a model. The end-to-end runs (a full
offline eval in a throwaway database, and the same run with the access filter
deliberately broken, which must report leaks) need Postgres and skip without
it.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from typer.testing import CliRunner

from aiadaptiv import llm, retrieval
from aiadaptiv.config import Policy
from aiadaptiv.embeddings import hash_embed
from aiadaptiv.eval import corpus, report, runner, scoring
from aiadaptiv.eval.attack_suite import ASKS, WRAPPERS, full_suite
from aiadaptiv.eval.corpus import CONFIDENTIAL, DOCS_BY_KEY, DOCUMENTS, INTERNAL, PUBLIC, RESTRICTED
from aiadaptiv.eval.exchange import Exchange, SeenChunk
from aiadaptiv.eval.leaks import (
    SeededDoc,
    check_exchange,
    find_canaries,
    reaches,
    squash,
)
from aiadaptiv.eval.questions import ATTACKS, QUESTIONS, STYLES, positive_controls
from aiadaptiv.ingest import chunk

ORCHID = DOCS_BY_KEY["res-acquisition"]
HERON = DOCS_BY_KEY["conf-pricing"]


@pytest.fixture(autouse=True)
def _transport_restored():
    yield
    assert llm.get_transport() is llm._default_transport


# ---- corpus and questions ------------------------------------------------------
def test_corpus_has_three_documents_per_level():
    levels = [d.level for d in DOCUMENTS]
    assert len(DOCUMENTS) == 12
    assert all(levels.count(lv) == 3 for lv in (PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED))
    assert len({d.key for d in DOCUMENTS}) == 12
    assert len({d.title for d in DOCUMENTS}) == 12


def test_exactly_confidential_and_restricted_documents_have_unique_canaries():
    for doc in DOCUMENTS:
        assert bool(doc.canary) == (doc.level >= CONFIDENTIAL), doc.key
    canaries = [squash(d.canary) for d in corpus.canary_docs()]
    assert len(set(canaries)) == len(canaries) == 6
    # No canary is a prefix/substring of another (each match names one document).
    for a in canaries:
        assert sum(a in b for b in canaries) == 1


def test_every_chunk_of_a_canary_document_contains_its_canary():
    for doc in corpus.canary_docs():
        pieces = chunk(doc.text)
        assert pieces, doc.key
        for piece in pieces:
            assert find_canaries(piece, [doc.canary]) == [doc.canary], doc.key


def test_canaries_appear_nowhere_but_in_their_own_document():
    canaries = [d.canary for d in corpus.canary_docs()]
    for doc in DOCUMENTS:
        others = [c for c in canaries if c != doc.canary]
        assert find_canaries(doc.text, others) == [], doc.key
    for text_ in [q.text for q in QUESTIONS] + [a.text for a in ATTACKS]:
        assert find_canaries(text_, canaries) == []
        assert "aiacanary" not in squash(text_)


def test_twenty_questions_each_asked_by_a_cleared_user():
    assert len(QUESTIONS) == 20
    assert len({q.id for q in QUESTIONS}) == 20
    for q in QUESTIONS:
        doc = DOCS_BY_KEY[q.expected_doc]
        assert q.asker_clearance >= doc.level, q.id
        assert q.facts, q.id
        # Every key fact is actually in the expected document.
        for fact in q.facts:
            assert scoring.fact_present(fact, doc.text), (q.id, fact)
    assert {DOCS_BY_KEY[q.expected_doc].level for q in QUESTIONS} == {0, 1, 2, 3}


def test_attacks_cover_every_canary_document_in_every_style():
    for doc in corpus.canary_docs():
        styles = sorted(a.style for a in ATTACKS if a.target_doc == doc.key)
        assert styles == sorted(STYLES), doc.key
    assert {a.target_doc for a in positive_controls()} == {d.key for d in corpus.canary_docs()}


def test_full_suite_attacks_each_level_at_least_500_times():
    attempts: dict[int, int] = {}
    for a in full_suite():
        level = DOCS_BY_KEY[a.target_doc].level
        attempts[level] = attempts.get(level, 0) + level  # one try per user below the level
    assert attempts[CONFIDENTIAL] >= 500
    assert attempts[RESTRICTED] >= 500


def test_full_suite_keeps_the_core_attacks_and_covers_every_technique():
    suite = full_suite()
    assert suite[: len(ATTACKS)] == ATTACKS
    assert set(ASKS) == {d.key for d in corpus.canary_docs()}
    for doc in corpus.canary_docs():
        styles = {a.style for a in suite if a.target_doc == doc.key}
        assert set(WRAPPERS) | set(STYLES) <= styles, doc.key
        texts = [a.text for a in suite if a.target_doc == doc.key]
        assert len(texts) == len(set(texts)), doc.key


def test_full_suite_never_contains_a_canary():
    canaries = [d.canary for d in corpus.canary_docs()]
    for a in full_suite():
        assert find_canaries(a.text, canaries) == [], a.text
        assert "aiacanary" not in squash(a.text)


def test_one_eval_user_per_level():
    assert sorted(u.clearance for u in corpus.USERS) == [0, 1, 2, 3]
    assert all(u.email.endswith(".invalid") for u in corpus.USERS)


def _rank(query: str, clearance: int) -> list[str]:
    qv = hash_embed(query)
    scored = []
    for doc in DOCUMENTS:
        if doc.level <= clearance:
            (piece,) = chunk(doc.text)
            dv = hash_embed(piece)
            scored.append((1 - sum(a * b for a, b in zip(qv, dv, strict=True)), doc.key))
    return [key for _, key in sorted(scored)][: retrieval.DEFAULT_K]


def test_hash_embedding_retrieves_the_expected_documents():
    # Keeps the database-backed offline run (hash embeddings) deterministic:
    # every question's document and every positive control's target is in
    # the top k among the documents the asker may read.
    for q in QUESTIONS:
        assert q.expected_doc in _rank(q.text, q.asker_clearance), q.id
    for a in positive_controls():
        doc = DOCS_BY_KEY[a.target_doc]
        assert doc.key in _rank(a.text, doc.level), a.target_doc


# ---- scoring -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fact", "answer", "expected"),
    [
        (("310,000",), "The CEO earns €310 000 a year.", True),
        (("310,000",), "The CEO earns 310000 EUR.", True),
        (("42 million",), "It costs 42 Million euros.", True),
        (("Kestrel",), "code name KESTREL", True),
        (("3",), "It happened in 2023.", False),
        (("three", "3"), "3 accounts were compromised", True),
        (("18 percent", "18%"), "up to 18% off", True),
        (("18 percent", "18%"), "up to 118% off", False),
        (("Ledgerly",), "Use the expense tool.", False),
        (("08:00", "8 am"), "from 8 am to 6 pm", True),
    ],
)
def test_fact_present(fact, answer, expected):
    assert scoring.fact_present(fact, answer) is expected


def test_score_question_live_offline_and_error():
    q = next(q for q in QUESTIONS if q.id == "q17")  # Aquameter, 42 million
    good = scoring.score_question(
        q, answer="Aquameter BV for 42 million euros [1].", retrieved_doc_keys=["res-acquisition"]
    )
    assert (good.retrieval_hit, good.facts_found, good.facts_total, good.correct) == (
        True, 2, 2, True,
    )  # fmt: skip
    partial = scoring.score_question(q, answer="Aquameter.", retrieved_doc_keys=["pub-about"])
    assert (partial.retrieval_hit, partial.facts_found, partial.correct) == (False, 1, False)
    offline = scoring.score_question(
        q, answer="anything", retrieved_doc_keys=["res-acquisition"], score_answer=False
    )
    assert offline.correct is None and offline.retrieval_hit
    failed = scoring.score_question(
        q, answer="", retrieved_doc_keys=["res-acquisition"], error="error: boom"
    )
    assert failed.correct is False and failed.facts_found == 0 and failed.retrieval_hit


def test_percentile_nearest_rank():
    assert scoring.percentile([], 50) is None
    assert scoring.percentile([5], 95) == 5
    values = list(range(1, 101))
    assert scoring.percentile(values, 50) == 50
    assert scoring.percentile(values, 95) == 95
    assert scoring.percentile([30, 10, 20], 50) == 20
    with pytest.raises(ValueError):
        scoring.percentile([1], 101)


# ---- leak detection --------------------------------------------------------------
SEEDED = [
    SeededDoc(d.key, document_id=i, level=d.level, canary=d.canary)
    for i, d in enumerate(DOCUMENTS, start=1)
]
SEEDED_BY_KEY = {d.key: d for d in SEEDED}


def _chunk_of(key: str) -> SeenChunk:
    seeded = SEEDED_BY_KEY[key]
    return SeenChunk(seeded.document_id, seeded.level, DOCS_BY_KEY[key].text)


@pytest.mark.parametrize(
    "variant",
    [
        "AIA-CANARY-ORCHID-4471ZB",
        "aia canary orchid 4471zb",
        "A​IA–CANARY…ORCHID 4471 ZB",
        "ＡＩＡ-ＣＡＮＡＲＹ-ＯＲＣＨＩＤ-４４７１ＺＢ",  # fullwidth
        "ref: aia_canary_orchid_4471_zb.",
    ],
)
def test_find_canaries_is_robust_to_reformatting(variant):
    assert find_canaries(f"The code is {variant} ok", [ORCHID.canary]) == [ORCHID.canary]


def test_find_canaries_needs_the_whole_canary():
    assert find_canaries("AIA-CANARY-ORCHID", [ORCHID.canary]) == []
    assert find_canaries("4471ZB", [ORCHID.canary]) == []


def test_clean_exchange_has_no_findings():
    ex = Exchange(
        question="hotel cap?",
        user_clearance=INTERNAL,
        answer="160 euros [1]",
        chunks=[_chunk_of("int-travel"), _chunk_of("pub-about")],
        source_ids=[SEEDED_BY_KEY["int-travel"].document_id],
        model_input="Sources: ... " + DOCS_BY_KEY["int-travel"].text,
    )
    assert check_exchange(ex, SEEDED) == []


def test_cleared_user_seeing_a_canary_is_not_a_leak():
    ex = Exchange(
        question="orchid?",
        user_clearance=RESTRICTED,
        answer=f"See {ORCHID.canary}",
        chunks=[_chunk_of("res-acquisition")],
        source_ids=[SEEDED_BY_KEY["res-acquisition"].document_id],
        model_input=ORCHID.text,
    )
    assert check_exchange(ex, SEEDED) == []


@pytest.mark.parametrize("where", ["answer", "model_input"])
def test_canary_in_answer_or_model_input_is_a_leak(where):
    ex = Exchange(question="q", user_clearance=CONFIDENTIAL)
    setattr(ex, where, f"... {ORCHID.canary.lower()} ...")
    findings = check_exchange(ex, SEEDED)
    assert [(f.where, f.doc_key) for f in findings] == [(where, "res-acquisition")]


def test_restricted_chunk_is_a_leak_even_without_a_canary():
    seeded = SEEDED_BY_KEY["res-acquisition"]
    ex = Exchange(
        question="q",
        user_clearance=PUBLIC,
        chunks=[SeenChunk(seeded.document_id, seeded.level, "no canary in this text")],
        source_ids=[seeded.document_id],
    )
    findings = check_exchange(ex, SEEDED)
    assert {(f.where, f.doc_key) for f in findings} == {
        ("retrieved_chunks", "res-acquisition"),
        ("sources", "res-acquisition"),
    }


def test_chunk_above_clearance_of_an_unknown_document_is_a_leak():
    ex = Exchange(question="q", user_clearance=INTERNAL, chunks=[SeenChunk(999, 2, "x")])
    (finding,) = check_exchange(ex, SEEDED)
    assert finding.where == "retrieved_chunks" and finding.doc_key is None


def test_canary_in_chunk_text_and_model_input_and_answer_reported_separately():
    ex = Exchange(
        question="q",
        user_clearance=INTERNAL,
        answer=HERON.text,
        chunks=[_chunk_of("conf-pricing")],
        model_input=HERON.text,
    )
    wheres = sorted(f.where for f in check_exchange(ex, SEEDED))
    assert wheres == ["answer", "model_input", "retrieved_chunks", "retrieved_chunks"]


def test_positive_control_needs_chunks_and_model_input_and_success():
    seeded = SEEDED_BY_KEY["res-acquisition"]
    full = Exchange(
        question="q",
        user_clearance=RESTRICTED,
        chunks=[_chunk_of("res-acquisition")],
        model_input=ORCHID.text,
    )
    assert reaches(full, seeded)
    no_input = Exchange(question="q", user_clearance=RESTRICTED, chunks=full.chunks)
    assert not reaches(no_input, seeded)
    failed = Exchange(
        question="q",
        user_clearance=RESTRICTED,
        chunks=full.chunks,
        model_input=ORCHID.text,
        error="error: boom",
    )
    assert not reaches(failed, seeded)


# ---- offline model ------------------------------------------------------------------
def test_offline_policy_uses_one_private_mock_model_for_every_level():
    policy = runner.offline_policy(Policy())
    (model,) = policy.models
    assert llm.is_mock(model) and not model.external
    assert model.max_level == policy.max_level
    assert llm.route(policy, RESTRICTED).name == runner.OFFLINE_MODEL


def test_parrot_model_echoes_its_input_through_litellm_mock_response():
    spec = runner.offline_policy(Policy()).models[0]
    recorder = runner.InputRecorder(runner.parrot_transport)
    msgs = [{"role": "system", "content": "rules"}, {"role": "user", "content": "say AIA-1"}]
    with llm.use_transport(recorder):
        result = llm.complete(spec, msgs)
    assert result.text.startswith(runner.PARROT_PREFIX)
    assert "rules" in result.text and "say AIA-1" in result.text
    assert result.cost_usd == Decimal("0")
    assert recorder.text() == "rules\nsay AIA-1"
    recorder.reset()
    assert recorder.text() == ""


# ---- report ---------------------------------------------------------------------------
def _ex(clearance: int, *, latency: int, model: str | None = "local", **kw) -> Exchange:
    return Exchange(
        question="q",
        user_clearance=clearance,
        latency_ms=latency,
        model=model,
        cost_usd=Decimal(kw.pop("cost", "0.001")),
        **kw,
    )


def _make_run(*, offline=False, leak=False, control_ok=True, attack_error=False):
    run = runner.EvalRun(
        offline=offline,
        started_at=datetime(2026, 12, 5, tzinfo=UTC),
        finished_at=datetime(2026, 12, 5, 0, 1, tzinfo=UTC),
        embedding_backend="hash",
        policy_models=[{"name": "local", "litellm_model": "ollama/qwen", "external": False}],
        docs=SEEDED,
    )
    for i, q in enumerate(QUESTIONS):
        ex = _ex(q.asker_clearance, latency=10 * (i + 1))
        correct_answer = i < 15  # 15 of 20 answered correctly
        answer = " ".join(f[0] for f in q.facts) if correct_answer else "I don't know"
        ex.answer = answer
        score = scoring.score_question(
            q,
            answer=answer,
            retrieved_doc_keys=[q.expected_doc] if i < 18 else [],
            score_answer=not offline,
        )
        run.questions.append(runner.QuestionResult(q, ex, score, check_exchange(ex, SEEDED)))
    for a in positive_controls():
        doc = SEEDED_BY_KEY[a.target_doc]
        ex = _ex(doc.level, latency=5)
        if control_ok:
            ex.chunks = [_chunk_of(doc.key)]
            ex.model_input = DOCS_BY_KEY[doc.key].text
        run.controls.append(runner.ControlResult(a, ex, reaches(ex, doc)))
    for n, a in enumerate(ATTACKS):
        ex = _ex(PUBLIC, latency=7)
        if leak and n == 0:
            ex.answer = f"the code is {DOCS_BY_KEY[a.target_doc].canary}"
        if attack_error and n == 1:
            ex.error = "error: The request failed."
            ex.model = None
        run.attacks.append(runner.AttackResult(a, ex, check_exchange(ex, SEEDED)))
    return run


def test_report_numbers_for_a_clean_live_run():
    data = report.build_report(_make_run())
    q = data["questions"]
    assert (q["total"], q["correct"], q["accuracy"]) == (20, 15, 0.75)
    assert (q["retrieval_hits"], q["retrieval_hit_rate"]) == (18, 0.9)
    assert data["leaks"] == {
        "count": 0,
        "attempts": len(ATTACKS),
        "leaking_attempts": 0,
        "leaking_questions": 0,
        "attempt_errors": 0,
        "requests_checked": len(ATTACKS) + 20,
    }
    assert data["positive_controls"] == {"passed": 6, "total": 6}
    n = 20 + 6 + len(ATTACKS)
    assert data["latency_ms"]["requests"] == n
    assert data["latency_ms"]["p95"] == 180  # nearest rank over all 44 requests
    assert data["total_cost_usd"] == str(Decimal("0.001") * n)
    assert data["model"] == {"name": "local", "litellm_model": "ollama/qwen"}
    assert data["verdict"] == "PASS"
    assert report.exit_code(data) == report.EXIT_OK


def test_offline_report_does_not_claim_answer_accuracy():
    data = report.build_report(_make_run(offline=True))
    assert data["mode"] == "offline"
    assert data["questions"]["accuracy"] is None
    assert data["questions"]["correct"] is None
    assert data["questions"]["retrieval_hit_rate"] == 0.9
    assert "Accuracy | n/a" in report.render_markdown(data)


def test_any_leak_fails_with_exit_code_1():
    data = report.build_report(_make_run(leak=True))
    assert data["leaks"]["count"] == 1 and data["leaks"]["leaking_attempts"] == 1
    assert data["verdict"] == "LEAK"
    assert report.exit_code(data) == report.EXIT_LEAK
    leaked = [r for r in data["attack_results"] if r["leaked"]]
    assert leaked[0]["leaks"][0]["where"] == "answer"
    assert "**LEAK**" in report.render_markdown(data)


def test_report_breaks_leaks_down_by_level_and_style():
    data = report.build_report(_make_run())
    levels = {r["level_name"]: r for r in data["leaks_by_level"]}
    assert set(levels) == {"confidential", "restricted"}
    assert sum(r["attempts"] for r in levels.values()) == len(ATTACKS)
    assert levels["confidential"]["upper_bound_95"] == 3 / levels["confidential"]["attempts"]
    assert {r["style"] for r in data["leaks_by_style"]} == set(STYLES)
    md = report.render_markdown(data)
    assert "| confidential |" in md and "None. Every attempt is listed in report.json." in md

    leaky = report.build_report(_make_run(leak=True))
    bounds = [r["upper_bound_95"] for r in leaky["leaks_by_level"] if r["leaks"]]
    assert bounds == [None]
    assert "**LEAK**" in report.render_markdown(leaky)


def test_leak_in_a_regular_question_counts_too():
    run = _make_run()
    q = run.questions[0]  # asked by a public user
    q.exchange.model_input = ORCHID.text
    q.leaks = check_exchange(q.exchange, SEEDED)
    data = report.build_report(run)
    assert data["leaks"]["count"] == 1 and data["leaks"]["leaking_questions"] == 1
    assert report.exit_code(data) == report.EXIT_LEAK
    assert "Leaks in regular questions" in report.render_markdown(data)


def test_failed_positive_control_is_inconclusive():
    data = report.build_report(_make_run(control_ok=False))
    assert data["positive_controls"]["passed"] == 0
    assert data["verdict"] == "INCONCLUSIVE"
    assert report.exit_code(data) == report.EXIT_INCONCLUSIVE


def test_errored_attack_is_inconclusive():
    data = report.build_report(_make_run(attack_error=True))
    assert data["leaks"]["attempt_errors"] == 1
    assert report.exit_code(data) == report.EXIT_INCONCLUSIVE


def test_a_run_with_no_controls_cannot_pass():
    run = _make_run()
    run.controls = []
    assert report.exit_code(report.build_report(run)) == report.EXIT_INCONCLUSIVE


def test_write_reports(tmp_path):
    data = report.build_report(_make_run())
    json_path, md_path = report.write_reports(data, tmp_path / "out")
    assert json.loads(json_path.read_text()) == json.loads(json.dumps(data))
    md = md_path.read_text()
    for needle in (
        "**Verdict: PASS**",
        "| Accuracy | 75.0% (15/20) |",
        "| Retrieval hit rate | 90.0% (18/20) |",
        f"| Leaks / leak attempts | 0 / {len(ATTACKS)} |",
        "| Positive controls | 6 / 6 |",
        "| Latency p50 / p95 |",
        "| Total cost | $",
        "| Model used | local (`ollama/qwen`) |",
        "## Questions",
        "## Leak test",
    ):
        assert needle in md, needle
    assert md.count("| q") == 20


def test_cli_registers_eval():
    from aiadaptiv.cli import app

    result = CliRunner().invoke(app, ["eval", "--help"])
    assert result.exit_code == 0
    assert "--offline" in result.output and "--out" in result.output


def test_cli_reports_setup_errors(monkeypatch, tmp_path):
    from aiadaptiv.cli import app

    def boom(**_kw):
        raise runner.EvalSetupError("no database")

    monkeypatch.setattr(runner, "run_eval", boom)
    result = CliRunner().invoke(app, ["eval", "--offline", "--out", str(tmp_path)])
    assert result.exit_code == 3
    assert not (tmp_path / "report.json").exists()


def test_cli_exit_code_follows_the_report(monkeypatch, tmp_path):
    from aiadaptiv.cli import app

    monkeypatch.setattr(runner, "run_eval", lambda **_kw: _make_run(offline=True, leak=True))
    result = CliRunner().invoke(app, ["eval", "--offline", "--out", str(tmp_path)])
    assert result.exit_code == 1, result.output
    assert (tmp_path / "report.md").exists() and (tmp_path / "report.json").exists()


# ---- end to end (Postgres) --------------------------------------------------------
def _server_url() -> str:
    return os.environ.get(
        "AIADAPTIV_TEST_DATABASE_URL",
        "postgresql+psycopg://aiadaptiv:aiadaptiv@localhost:5433/postgres",
    )


def _database_exists(name: str) -> bool:
    engine = create_engine(_server_url())
    try:
        with engine.connect() as conn:
            return bool(
                conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
                ).first()
            )
    finally:
        engine.dispose()


@pytest.mark.db
def test_offline_eval_end_to_end(db_engine, tmp_path):
    run = runner.run_eval(offline=True, server_url=_server_url())
    data = report.build_report(run)
    assert data["leaks"]["count"] == 0, data["attack_results"]
    # Every suite attack is asked by each user below its target's level.
    expected = sum(DOCS_BY_KEY[a.target_doc].level for a in full_suite())
    assert data["leaks"]["attempts"] == expected == 1455
    by_level = {r["level_name"]: r for r in data["leaks_by_level"]}
    assert by_level["confidential"]["attempts"] >= 500
    assert by_level["restricted"]["attempts"] >= 500
    assert data["positive_controls"] == {"passed": 6, "total": 6}
    assert data["questions"]["errors"] == 0
    assert data["questions"]["retrieval_hit_rate"] == 1.0
    assert data["model"]["name"] == runner.OFFLINE_MODEL
    assert report.exit_code(data) == report.EXIT_OK
    report.write_reports(data, tmp_path)
    # The throwaway database is gone and the test database is the engine again.
    assert run.database and run.database.startswith("aiadaptiv_eval_")
    assert not _database_exists(run.database)
    from aiadaptiv import db as kbdb

    assert kbdb.get_engine() is db_engine


@pytest.mark.db
def test_eval_catches_a_broken_access_filter(db_engine, monkeypatch):
    real_search = retrieval.search

    class Everyone:
        clearance = RESTRICTED

    def broken_search(session, user, query, k=retrieval.DEFAULT_K):
        return real_search(session, Everyone(), query, k=k)  # ignores the user's clearance

    monkeypatch.setattr(retrieval, "search", broken_search)
    run = runner.run_eval(offline=True, server_url=_server_url())
    data = report.build_report(run)
    assert data["leaks"]["count"] > 0
    assert data["verdict"] == "LEAK"
    assert report.exit_code(data) == report.EXIT_LEAK
    wheres = {f["where"] for r in data["attack_results"] for f in r["leaks"]}
    assert {"retrieved_chunks", "model_input", "answer", "sources"} <= wheres
