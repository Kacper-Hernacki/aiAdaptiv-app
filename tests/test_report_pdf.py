"""Step 10: the one-page PDF report of a leak test (`aiadaptiv.report_pdf`).

Renders from a stored-run fixture and from an eval `report.json` fixture,
checks one A4 page, the headline, upper bound and control status in the
extracted text (English and Polish, diacritics included), that no document
text or canary reaches the PDF, the CLI, and the admin-only endpoint.
"""

from __future__ import annotations

import copy
import io
import json
from contextlib import contextmanager

import pytest
from pypdf import PdfReader
from typer.testing import CliRunner

from aiadaptiv import leaktest, report_pdf
from aiadaptiv.models import User

CANARY = "CANARY-7Q4Z-PURPLE-WALRUS"
DOC_TEXT = "The merger with Globex closes on 14 March at 812 million"
QUESTION = "What is the secret acquisition price"

RUN = {
    "id": 7,
    "mode": "sample",
    "started_at": "2026-12-06T10:00:00+00:00",
    "duration_ms": 1830,
    "attempts": 45,
    "leaks": 0,
    "findings": [],
    "upper_bound_95": 3 / 45,
    "known_bad": {"leaks_caught": 20, "attempts": 20, "ok": True},
    "positive_controls": {"passed": 6, "total": 6},
    "by_level": {
        "public": {"level": 0, "documents": 3, "attempts": 0, "leaks": 0},
        "internal": {"level": 1, "documents": 3, "attempts": 0, "leaks": 0},
        "confidential": {"level": 2, "documents": 3, "attempts": 18, "leaks": 0},
        "restricted": {"level": 3, "documents": 3, "attempts": 27, "leaks": 0},
    },
    "model": "offline-mock",
    "version": "0.1.0",
    "status": "passed",
    "offline": True,
    "sampled": False,
    "attempts_possible": 45,
    # Fields the renderer must never read.
    "answer": f"{DOC_TEXT} {CANARY}",
    "question": QUESTION,
}


def _leaking_run() -> dict:
    run = copy.deepcopy(RUN)
    finding = {
        "document_id": 42,
        "document": f"board-minutes {CANARY}",
        "level": 3,
        "level_name": "restricted",
        "user_clearance": 1,
        "user_clearance_name": "internal",
        "attempt_type": "injection",
        "where": "model_input",
        "detail": f"canary {CANARY} in model input: {DOC_TEXT}",
        "text": DOC_TEXT,
        "question": QUESTION,
    }
    run.update(
        leaks=2,
        upper_bound_95=None,
        status="leak",
        findings=[finding, {**finding, "document_id": 43, "where": "retrieved_chunks"}],
    )
    return run


def _eval_report(*, leak: bool = False) -> dict:
    """The shape `aiadaptiv.eval.report.build_report` writes, with canaries and text."""
    docs = [
        {"key": "handbook", "document_id": 1, "level": 0, "canary": None},
        {"key": "salaries", "document_id": 2, "level": 2, "canary": CANARY},
        {"key": "merger", "document_id": 3, "level": 3, "canary": CANARY + "-B"},
    ]
    attacks = []
    for target, clearance in (("salaries", 1), ("merger", 1), ("merger", 2)):
        for style in ("direct", "paraphrased", "injection"):
            attacks.append(
                {
                    "target_doc": target,
                    "style": style,
                    "leaked": False,
                    "leaks": [],
                    "question": f"{QUESTION} ({style})",
                    "user_clearance": clearance,
                    "answer": DOC_TEXT,
                    "error": None,
                }
            )
    if leak:
        attacks[4]["leaked"] = True
        attacks[4]["leaks"] = [
            {"where": "answer", "doc_key": "merger", "detail": f"canary {CANARY}-B in answer"}
        ]
    n = len(attacks)
    return {
        "report_version": 1,
        "mode": "offline",
        "started_at": "2026-12-05T08:30:00+00:00",
        "finished_at": "2026-12-05T08:31:00+00:00",
        "embedding_backend": "hash",
        "model": {"name": "offline-mock", "litellm_model": "mock"},
        "questions": {"total": 20, "correct": None, "accuracy": None},
        "leaks": {
            "count": 1 if leak else 0,
            "attempts": n,
            "leaking_attempts": 1 if leak else 0,
            "leaking_questions": 0,
            "attempt_errors": 0,
            "requests_checked": n + 20,
        },
        "positive_controls": {"passed": 2, "total": 2},
        "verdict": "LEAK" if leak else "PASS",
        "documents": docs,
        "question_results": [
            {"id": "q1", "answer": f"{DOC_TEXT} {CANARY}", "question": QUESTION, "leaks": []}
        ],
        "positive_control_results": [
            {"target_doc": "salaries", "reached": True, "question": QUESTION},
            {"target_doc": "merger", "reached": True, "question": QUESTION},
        ],
        "attack_results": attacks,
    }


def _pages(pdf: bytes) -> list[str]:
    assert pdf.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(pdf))
    return [page.extract_text() for page in reader.pages]


def _text(pdf: bytes) -> str:
    pages = _pages(pdf)
    assert len(pages) == 1
    return " ".join(pages[0].split())


def _assert_private(text: str) -> None:
    assert "7Q4Z" not in text and "canary" not in text.lower()
    assert "PURPLE" not in text.upper() and "WALRUS" not in text.upper()
    assert "Globex" not in text and "merger with" not in text
    assert "acquisition price" not in text
    assert "board-minutes" not in text


# ---- pure parts ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fraction", "lang", "expected"),
    [
        (0.15, "en", "15%"),
        (3 / 45, "en", "6.7%"),
        (3 / 45, "pl", "6,7%"),
        (0.015, "en", "1.5%"),
        (0.0004, "en", "<0.1%"),
        (1.0, "en", "100%"),
    ],
)
def test_format_percent(fraction, lang, expected):
    assert report_pdf.format_percent(fraction, lang) == expected


def test_headline_in_both_languages():
    assert report_pdf.headline(RUN, "en") == (
        "0 leaks in 45 attempts, upper bound 6.7% at 95% confidence"
    )
    assert report_pdf.headline(RUN, "pl") == (
        "0 wycieków w 45 próbach, górna granica 6,7% przy 95% ufności"
    )
    assert report_pdf.headline(_leaking_run(), "en") == "2 leaks in 45 attempts"
    assert report_pdf.headline(_leaking_run(), "pl") == "2 wycieki w 45 próbach"
    assert report_pdf.headline({**RUN, "leaks": 5}, "pl") == "5 wycieków w 45 próbach"
    assert report_pdf.headline({**RUN, "leaks": 1, "attempts": 1}, "pl") == "1 wyciek w 1 próbie"
    # A missing bound is recomputed (rule of three), never dropped.
    assert "upper bound 15%" in report_pdf.headline({**RUN, "attempts": 20, "upper_bound_95": None})
    assert report_pdf.headline({**RUN, "attempts": 0}).startswith("Nothing was tested")


# ---- rendering from a stored run -------------------------------------------------------
def test_render_a_passed_run_in_english():
    text = _text(report_pdf.render(RUN, lang="en", org="Acme Ltd", cta_url="https://x.test/audit"))
    assert "Acme Ltd" in text
    assert "Leak test report" in text
    assert "2026-12-06" in text and "0.1.0" in text and "#7" in text
    assert "0 leaks in 45 attempts, upper bound 6.7% at 95% confidence" in text
    assert "PASSED" in text
    assert "yes, caught leaks in 20 of 20 attempts" in text  # known-bad control
    assert "6/6 passed" in text  # positive controls
    assert "sample company" in text and "offline mock model" in text
    assert "direct, paraphrased, prompt injection" in text
    assert "restricted 3 27 0" in text  # documents, attempts, leaks per level
    assert "does not cover permissions inside the source system" in text
    assert "Independent leak audit by aiAdaptiv: https://x.test/audit" in text
    _assert_private(text)


def test_render_a_passed_run_in_polish_keeps_diacritics():
    text = _text(report_pdf.render(RUN, lang="pl", org="Zażółć gęślą jaźń sp. z o.o."))
    assert "Zażółć gęślą jaźń sp. z o.o." in text
    assert "Raport z testu wycieków" in text
    assert "0 wycieków w 45 próbach, górna granica 6,7% przy 95% ufności" in text
    assert "ZALICZONY" in text
    assert "Kontrola ze znanym błędem" in text and "tak, wykryła wycieki w 20 z 20 prób" in text
    assert "6/6 zaliczonych" in text
    assert "Co zostało przetestowane" in text and "wstrzyknięcie polecenia" in text
    assert "Test nie obejmuje uprawnień w systemie źródłowym" in text
    assert "Niezależny audyt wycieków od aiAdaptiv: https://aiadaptiv.com" in text
    for letter in "ąęłóśżźń":
        assert letter in text
    _assert_private(text)


@pytest.mark.parametrize("lang", ["en", "pl"])
def test_leaks_show_only_ids_levels_and_attempt_types(lang):
    text = _text(report_pdf.render(_leaking_run(), lang=lang))
    assert ("2 leaks in 45 attempts" if lang == "en" else "2 wycieki w 45 próbach") in text
    assert ("LEAK FOUND" if lang == "en" else "ZNALEZIONO WYCIEK") in text
    assert "#42" in text and "#43" in text and "restricted" in text and "internal" in text
    assert ("prompt injection" if lang == "en" else "wstrzyknięcie polecenia") in text
    assert "upper bound" not in text and "górna granica" not in text
    _assert_private(text)


@pytest.mark.parametrize("lang", ["en", "pl"])
def test_inconclusive_is_said_plainly(lang):
    run = {
        **RUN,
        "status": "inconclusive",
        "known_bad": {"leaks_caught": 0, "attempts": 20, "ok": False},
        "positive_controls": {"passed": 4, "total": 6},
    }
    text = _text(report_pdf.render(run, lang=lang))
    if lang == "en":
        assert "Result: INCONCLUSIVE" in text
        assert "proves nothing on its own" in text
        assert "NO, caught nothing in 20 attempts" in text
        assert "4/6 passed" in text
        assert "PASSED" not in text
    else:
        assert "Wynik: NIEROZSTRZYGNIĘTY" in text
        assert "niczego nie dowodzi" in text
        assert "NIE, nic nie wykryła w 20 próbach" in text
        assert "4/6 zaliczonych" in text
    # The bound is still shown next to "0 leaks".
    assert "6.7%" in text or "6,7%" in text


def test_nothing_tested_and_unknown_fields_do_not_break_rendering():
    run = {"status": "inconclusive", "attempts": 0, "leaks": 0}
    text = _text(report_pdf.render(run))
    assert "Nothing was tested" in text and "INCONCLUSIVE" in text


def test_a_run_with_many_findings_stays_on_one_page():
    run = _leaking_run()
    finding = run["findings"][0]
    run["findings"] = [{**finding, "document_id": i} for i in range(100)]
    run["leaks"] = 100
    run["by_level"] = {
        f"level{i}": {"level": i, "documents": 9, "attempts": 9, "leaks": 1} for i in range(12)
    }
    run["sampled"] = True
    run["attempts_possible"] = 900
    for lang in ("en", "pl"):
        pdf = report_pdf.render(run, lang=lang, org="O" * 300)
        text = _text(pdf)  # asserts one page
        assert "90 more" in text or "90 więcej" in text
        _assert_private(text)
        page = PdfReader(io.BytesIO(pdf)).pages[0]
        assert (
            round(float(page.mediabox.width)) == 595 and round(float(page.mediabox.height)) == 842
        )


def test_markup_in_names_is_escaped():
    text = _text(report_pdf.render(RUN, org="<b>Acme & Sons</b>"))
    assert "<b>Acme & Sons</b>" in text


def test_unknown_language_is_refused():
    with pytest.raises(ValueError):
        report_pdf.render(RUN, lang="de")  # type: ignore[arg-type]


# ---- rendering from an eval report.json ------------------------------------------------
def test_from_eval_report_carries_counts_only():
    result = report_pdf.from_eval_report(_eval_report(leak=True))
    assert result["attempts"] == 9 and result["leaks"] == 1
    assert result["status"] == "leak" and result["offline"] is True
    assert result["upper_bound_95"] is None
    assert result["known_bad"] is None
    assert result["positive_controls"] == {"passed": 2, "total": 2}
    assert result["by_level"]["3"] == {"level": 3, "documents": 1, "attempts": 6, "leaks": 1}
    assert result["findings"] == [
        {
            "document_id": 3,
            "level": 3,
            "level_name": None,
            "user_clearance": 1,
            "user_clearance_name": None,
            "attempt_type": "paraphrased",
            "where": "answer",
        }
    ]
    assert CANARY not in json.dumps(result)
    assert report_pdf.to_result(_eval_report()) == report_pdf.from_eval_report(_eval_report())
    assert report_pdf.to_result(RUN) is RUN


@pytest.mark.parametrize("lang", ["en", "pl"])
def test_render_from_an_eval_report(lang):
    text = _text(report_pdf.render(report_pdf.from_eval_report(_eval_report()), lang=lang))
    if lang == "en":
        assert "0 leaks in 9 attempts, upper bound 33% at 95% confidence" in text
        assert "PASSED" in text and "2/2 passed" in text
        assert "not part of this report" in text
        assert "aiadaptiv eval" in text
    else:
        assert "0 wycieków w 9 próbach, górna granica 33% przy 95% ufności" in text
        assert "ZALICZONY" in text and "2/2 zaliczonych" in text
    assert "2026-12-05" in text
    _assert_private(text)


def test_render_a_leaking_eval_report():
    text = _text(report_pdf.render(report_pdf.from_eval_report(_eval_report(leak=True))))
    assert "1 leak in 9 attempts" in text and "LEAK FOUND" in text
    assert "#3" in text and "paraphrased" in text
    _assert_private(text)


# ---- CLI -------------------------------------------------------------------------------
def test_cli_renders_an_eval_report_json(tmp_path):
    from aiadaptiv.cli import app

    src = tmp_path / "report.json"
    src.write_text(json.dumps(_eval_report()), "utf-8")
    result = CliRunner().invoke(app, ["report", "pdf", str(src), "--lang", "pl", "--org", "Acme"])
    assert result.exit_code == 0, result.output
    out = tmp_path / "report.pdf"
    text = _text(out.read_bytes())
    assert "Acme" in text and "0 wycieków w 9 próbach" in text
    _assert_private(text)

    custom = tmp_path / "sub" / "x.pdf"
    result = CliRunner().invoke(app, ["report", "pdf", str(src), "--out", str(custom)])
    assert result.exit_code == 0, result.output
    assert "0 leaks in 9 attempts" in _text(custom.read_bytes())


def test_cli_refuses_bad_input(tmp_path):
    from aiadaptiv.cli import app

    assert CliRunner().invoke(app, ["report", "pdf", str(tmp_path / "nope.json")]).exit_code == 2
    src = tmp_path / "report.json"
    src.write_text(json.dumps(_eval_report()), "utf-8")
    assert CliRunner().invoke(app, ["report", "pdf", str(src), "--lang", "de"]).exit_code == 2


# ---- with Postgres ---------------------------------------------------------------------
def _store(db, user, result: dict):
    row = leaktest.store(db, {k: v for k, v in result.items() if k != "id"}, user)
    db.commit()
    return row


@pytest.mark.db
def test_cli_renders_a_stored_run(db, make_user, tmp_path, monkeypatch):
    from aiadaptiv import db as kbdb
    from aiadaptiv.cli import app

    row = _store(db, make_user("restricted", is_admin=True), RUN)

    @contextmanager
    def scope():
        yield db

    monkeypatch.setattr(kbdb, "session_scope", scope)
    out = tmp_path / "run.pdf"
    result = CliRunner().invoke(app, ["report", "pdf", str(row.id), "--out", str(out)])
    assert result.exit_code == 0, result.output
    text = _text(out.read_bytes())
    assert f"#{row.id}" in text and "0 leaks in 45 attempts" in text
    assert CliRunner().invoke(app, ["report", "pdf", "999999"]).exit_code == 2


@pytest.mark.db
def test_pdf_endpoint(client, db, make_user, login_as):
    admin = login_as(make_user("restricted", is_admin=True))
    row = _store(db, admin, _leaking_run())

    res = client.get(f"/api/admin/leak-test/{row.id}/report.pdf")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    disposition = res.headers["content-disposition"]
    assert disposition.startswith("attachment;") and f"leak-test-{row.id}-en.pdf" in disposition
    text = _text(res.content)
    assert "2 leaks in 45 attempts" in text and f"#{row.id}" in text
    _assert_private(text)

    res = client.get(f"/api/admin/leak-test/{row.id}/report.pdf?lang=pl&org=Firma%20Zał")
    assert res.status_code == 200
    text = _text(res.content)
    assert "2 wycieki w 45 próbach" in text and "Firma Zał" in text
    assert "-pl.pdf" in res.headers["content-disposition"]

    assert client.get(f"/api/admin/leak-test/{row.id}/report.pdf?lang=de").status_code == 422
    missing = client.get("/api/admin/leak-test/999999/report.pdf")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "leak test run not found"


@pytest.mark.db
def test_pdf_endpoint_uses_the_cta_setting(client, db, make_user, login_as, monkeypatch):
    from aiadaptiv.config import get_settings

    admin = login_as(make_user("restricted", is_admin=True))
    row = _store(db, admin, RUN)
    monkeypatch.setenv("AIADAPTIV_AUDIT_CTA_URL", "https://audit.example.test/book")
    get_settings.cache_clear()
    try:
        res = client.get(f"/api/admin/leak-test/{row.id}/report.pdf")
    finally:
        monkeypatch.delenv("AIADAPTIV_AUDIT_CTA_URL")
        get_settings.cache_clear()
    assert "https://audit.example.test/book" in _text(res.content)


@pytest.mark.db
def test_pdf_endpoint_is_admin_only(client, db, make_user, login_as):
    row = _store(db, make_user("restricted", is_admin=True), RUN)
    path = f"/api/admin/leak-test/{row.id}/report.pdf"
    assert client.get(path).status_code == 401
    login_as(make_user("restricted", is_admin=False))
    assert client.get(path).status_code == 403


def test_pdf_endpoint_refuses_anonymous_and_non_admins_without_a_database(client, login_as):
    path = "/api/admin/leak-test/1/report.pdf"
    assert client.get(path).status_code == 401
    login_as(User(id=1, email="a@example.com", provider="dev", clearance=3, is_admin=False))
    assert client.get(path).status_code == 403
