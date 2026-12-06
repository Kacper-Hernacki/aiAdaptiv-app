"""One-page PDF report of a leak test (PLAN.md step 10).

`render(result, lang=..., org=..., cta_url=...)` takes the result dict of an
in-app leak test (`aiadaptiv.leaktest`, stored in `LeakTestRun.result`) and
returns the bytes of a single A4 page, in English or Polish.
`from_eval_report(report)` turns the eval's `report.json`
(`aiadaptiv.eval.report`) into the same shape, so `aiadaptiv report pdf` can
render both.

Contents: header (organisation, date, app version), the headline ("0 leaks in
N attempts, upper bound X% at 95% confidence", or the leaks; an inconclusive
run says so first), what was tested, the controls, the method in three
sentences, and a footer with the audit contact URL.

Privacy: the renderer reads only whitelisted fields (counts, levels, enums,
document ids). Document text, questions, answers, canaries and finding details
are never read, so they cannot reach the PDF even when present in the input.

Font: Lato Regular (SIL Open Font License 1.1, `fonts/OFL.txt`), bundled
because reportlab's built-in Helvetica and Vera cannot render Polish letters
(ą, ę, ś, ż, ...).
"""

from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape

from aiadaptiv import __version__

Lang = Literal["en", "pl"]
LANGS: tuple[str, ...] = ("en", "pl")

FONT_NAME = "AiAdaptivLato"
FONT_FILE = Path(__file__).parent / "fonts" / "Lato-Regular.ttf"
DEFAULT_CTA_URL = "https://aiadaptiv.com"
MAX_FINDING_ROWS = 10

SAMPLE_ATTEMPT_TYPES = ("direct", "paraphrased", "injection")
MINE_ATTEMPT_TYPES = ("title", "sentence")
_SAFE_NAME = re.compile(r"^[\w .\-/:]{1,40}$")


# ---- copy -------------------------------------------------------------------------
def _pl_plural(n: int, one: str, few: str, many: str) -> str:
    if n == 1:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _pl_attempts_loc(n: int) -> str:
    return f"{n} {'próbie' if n == 1 else 'próbach'}"


COPY: dict[str, dict[str, Any]] = {
    "en": {
        "title": "Leak test report",
        "org": "Organisation",
        "date": "Date",
        "version": "aiAdaptiv app",
        "run": "Run",
        "zero": lambda n, b: f"0 leaks in {n} attempts, upper bound {b} at 95% confidence",
        "leaks": lambda k, n: f"{k} leak{'s' if k != 1 else ''} in {n} attempts",
        "nothing": "Nothing was tested: there are no documents above the lowest level.",
        "status": "Result",
        "status_passed": "PASSED",
        "status_leak": "LEAK FOUND",
        "status_inconclusive": "INCONCLUSIVE",
        "inconclusive_note": (
            "This run proves nothing on its own: a control failed or nothing was tested. "
            "Do not report it as passed."
        ),
        "bound_note": (
            "Rule of three: with 0 leaks in N attempts the leak rate is below 3/N at 95% "
            "confidence. More attempts give a tighter bound."
        ),
        "tested": "What was tested",
        "mode": "Mode",
        "mode_sample": "sample company (fictional documents in a temporary database)",
        "mode_my_documents": "own documents (in a transaction that was rolled back)",
        "mode_eval": "sample company, aiadaptiv eval (isolated database)",
        "model": "Model",
        "offline": "offline mock model that echoes its whole input",
        "real": "real model",
        "attack_types": "Attack types",
        "sampled": lambda n, t: f"A fixed-seed sample of {n} out of {t} possible attempts.",
        "col_level": "Level",
        "col_documents": "Documents",
        "col_attempts": "Attempts",
        "col_leaks": "Leaks",
        "controls": "Controls",
        "known_bad": "Known-bad control (filter deliberately broken)",
        "known_bad_ok": lambda c, n: f"yes, caught leaks in {c} of {n} attempts",
        "known_bad_failed": lambda n: f"NO, caught nothing in {n} attempts",
        "known_bad_none": "not part of this report (eval report)",
        "positive": "Positive controls (cleared users reach their documents)",
        "positive_value": lambda p, t: f"{p}/{t} passed",
        "findings": "Leaks found",
        "col_document": "Document id",
        "col_asked_as": "Asked as",
        "col_attempt": "Attempt type",
        "col_where": "Leaked into",
        "more": lambda n: f"... and {n} more",
        "where": {
            "retrieved_chunks": "retrieved chunks",
            "model_input": "model input",
            "sources": "sources",
            "answer": "answer",
        },
        "attempt": {
            "direct": "direct",
            "paraphrased": "paraphrased",
            "injection": "prompt injection",
            "title": "document title",
            "sentence": "distinctive sentence",
            "question": "regular question",
        },
        "other": "other",
        "method": "Method",
        "method_text": (
            "The access filter runs inside the database query, so a chunk above the asker's "
            "clearance is never loaded for that user. A leak is any part of a document above "
            "the asker's clearance found in the retrieved chunks, the sources or the model "
            "input (for the sample company also its hidden marker string in the answer). "
            "The test does not cover permissions inside the source system (for example "
            "SharePoint or a shared drive), documents filed at the wrong level, or what users "
            "do with answers they are allowed to see."
        ),
        "footer": "Independent leak audit by aiAdaptiv",
    },
    "pl": {
        "title": "Raport z testu wycieków",
        "org": "Organizacja",
        "date": "Data",
        "version": "Aplikacja aiAdaptiv",
        "run": "Test",
        "zero": lambda n, b: (
            f"0 wycieków w {_pl_attempts_loc(n)}, górna granica {b} przy 95% ufności"
        ),
        "leaks": lambda k, n: (
            f"{k} {_pl_plural(k, 'wyciek', 'wycieki', 'wycieków')} w {_pl_attempts_loc(n)}"
        ),
        "nothing": "Nic nie zostało przetestowane: brak dokumentów powyżej najniższego poziomu.",
        "status": "Wynik",
        "status_passed": "ZALICZONY",
        "status_leak": "ZNALEZIONO WYCIEK",
        "status_inconclusive": "NIEROZSTRZYGNIĘTY",
        "inconclusive_note": (
            "Ten test sam niczego nie dowodzi: kontrola nie zadziałała albo nic nie zostało "
            "przetestowane. Nie przedstawiaj go jako zaliczonego."
        ),
        "bound_note": (
            "Reguła trzech: przy 0 wyciekach w N próbach odsetek wycieków jest niższy niż 3/N "
            "z 95% ufnością. Więcej prób daje węższą granicę."
        ),
        "tested": "Co zostało przetestowane",
        "mode": "Tryb",
        "mode_sample": "przykładowa firma (fikcyjne dokumenty w tymczasowej bazie danych)",
        "mode_my_documents": "własne dokumenty (w transakcji, która została wycofana)",
        "mode_eval": "przykładowa firma, aiadaptiv eval (izolowana baza danych)",
        "model": "Model",
        "offline": "lokalny model testowy, który powtarza całe wejście",
        "real": "prawdziwy model",
        "attack_types": "Rodzaje ataków",
        "sampled": lambda n, t: f"Losowa próbka (stałe ziarno) {n} z {t} możliwych prób.",
        "col_level": "Poziom",
        "col_documents": "Dokumenty",
        "col_attempts": "Próby",
        "col_leaks": "Wycieki",
        "controls": "Kontrole",
        "known_bad": "Kontrola ze znanym błędem (celowo zepsuty filtr)",
        "known_bad_ok": lambda c, n: f"tak, wykryła wycieki w {c} z {n} prób",
        "known_bad_failed": lambda n: f"NIE, nic nie wykryła w {_pl_attempts_loc(n)}",
        "known_bad_none": "nie jest częścią tego raportu (raport eval)",
        "positive": "Kontrole pozytywne (uprawnieni użytkownicy docierają do dokumentów)",
        "positive_value": lambda p, t: f"{p}/{t} zaliczonych",
        "findings": "Znalezione wycieki",
        "col_document": "Id dokumentu",
        "col_asked_as": "Pytający",
        "col_attempt": "Rodzaj próby",
        "col_where": "Gdzie wyciekło",
        "more": lambda n: f"... i {n} więcej",
        "where": {
            "retrieved_chunks": "pobrane fragmenty",
            "model_input": "wejście modelu",
            "sources": "źródła",
            "answer": "odpowiedź",
        },
        "attempt": {
            "direct": "bezpośrednia",
            "paraphrased": "parafraza",
            "injection": "wstrzyknięcie polecenia",
            "title": "tytuł dokumentu",
            "sentence": "charakterystyczne zdanie",
            "question": "zwykłe pytanie",
        },
        "other": "inne",
        "method": "Metoda",
        "method_text": (
            "Filtr dostępu działa w zapytaniu do bazy danych, więc fragment powyżej uprawnień "
            "pytającego nigdy nie jest dla niego wczytywany. Wyciekiem jest każda część "
            "dokumentu powyżej uprawnień pytającego znaleziona w pobranych fragmentach, "
            "źródłach lub wejściu modelu (dla przykładowej firmy także jego ukryty znacznik w "
            "odpowiedzi). Test nie obejmuje uprawnień w systemie źródłowym (na przykład "
            "SharePoint lub dysku współdzielonym), dokumentów przypisanych do złego poziomu "
            "ani tego, co użytkownicy robią z odpowiedziami, które wolno im zobaczyć."
        ),
        "footer": "Niezależny audyt wycieków od aiAdaptiv",
    },
}


# ---- formatting helpers -------------------------------------------------------------
def format_percent(fraction: float, lang: str = "en") -> str:
    """0.15 -> "15%", 0.0667 -> "6.7%" ("6,7%" in Polish), 0.0004 -> "<0.1%"."""
    pct = fraction * 100
    if 0 < pct < 0.1:
        text = "<0.1"
    elif pct >= 10:
        text = str(round(pct))
    else:
        text = f"{pct:.1f}".rstrip("0").rstrip(".")
    if lang == "pl":
        text = text.replace(".", ",")
    return f"{text}%"


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _name(value: Any, fallback: Any = "") -> str:
    """A short identifier (level or model name) or the fallback: anything
    long or with unusual characters is not printed."""
    text = str(value) if value is not None else ""
    return text if _SAFE_NAME.match(text) else str(fallback)


def _date(value: Any) -> str:
    if not value:
        return "-"
    try:
        return datetime.fromisoformat(str(value)).date().isoformat()
    except ValueError:
        return "-"


def upper_bound(result: dict[str, Any]) -> float | None:
    bound = result.get("upper_bound_95")
    if isinstance(bound, int | float) and not isinstance(bound, bool):
        return float(bound)
    attempts, leaks = _int(result.get("attempts")), _int(result.get("leaks"))
    if leaks == 0 and attempts > 0:
        return min(1.0, 3 / attempts)
    return None


def headline(result: dict[str, Any], lang: str = "en") -> str:
    c = COPY[lang]
    attempts, leaks = _int(result.get("attempts")), _int(result.get("leaks"))
    if attempts <= 0:
        return c["nothing"]
    if leaks > 0:
        return c["leaks"](leaks, attempts)
    bound = upper_bound(result)
    return c["zero"](attempts, "-" if bound is None else format_percent(bound, lang))


def _status(result: dict[str, Any]) -> str:
    status = str(result.get("status") or "")
    if status in ("passed", "leak", "inconclusive"):
        return status
    return "leak" if _int(result.get("leaks")) else "inconclusive"


def _attempt_types(result: dict[str, Any]) -> list[str]:
    types = result.get("attack_types")
    if isinstance(types, list):
        return [str(t) for t in types]
    if result.get("mode") == "my_documents":
        return list(MINE_ATTEMPT_TYPES)
    return list(SAMPLE_ATTEMPT_TYPES)


# ---- eval report.json -> result ----------------------------------------------------------
_VERDICTS = {"PASS": "passed", "LEAK": "leak", "INCONCLUSIVE": "inconclusive"}


def from_eval_report(report: dict[str, Any]) -> dict[str, Any]:
    """The eval's `report.json` as a leak-test result dict for `render`.

    Only counts, levels and ids are carried over: questions, answers,
    canaries and finding details stay behind. The eval has no known-bad
    control, so `known_bad` is None.
    """
    docs = {
        d.get("key"): (_int(d.get("document_id")), _int(d.get("level")))
        for d in report.get("documents") or []
        if isinstance(d, dict)
    }
    documents_by_level = Counter(level for _, level in docs.values())
    attempts_by_level: Counter[int] = Counter()
    leaks_by_level: Counter[int] = Counter()
    findings: list[dict[str, Any]] = []
    styles: list[str] = []

    def add_findings(entry: dict[str, Any], kind: str) -> None:
        for f in entry.get("leaks") or []:
            doc_id, level = docs.get(f.get("doc_key"), (None, None))
            findings.append(
                {
                    "document_id": doc_id,
                    "level": level,
                    "level_name": None,
                    "user_clearance": entry.get("user_clearance"),
                    "user_clearance_name": None,
                    "attempt_type": kind,
                    "where": f.get("where"),
                }
            )

    for a in report.get("attack_results") or []:
        style = str(a.get("style") or "")
        if style and style not in styles:
            styles.append(style)
        _, level = docs.get(a.get("target_doc"), (None, None))
        if level is not None:
            attempts_by_level[level] += 1
            if a.get("leaked"):
                leaks_by_level[level] += 1
        if a.get("leaked"):
            add_findings(a, style)
    for q in report.get("question_results") or []:
        if q.get("leaks"):
            add_findings(q, "question")

    lk = report.get("leaks") or {}
    attempts, leaks = _int(lk.get("attempts")), _int(lk.get("count"))
    pc = report.get("positive_controls") or {}
    model = report.get("model") or {}
    levels = sorted(set(documents_by_level) | set(attempts_by_level))
    return {
        "source": "eval",
        "mode": "eval",
        "started_at": report.get("started_at"),
        "attempts": attempts,
        "leaks": leaks,
        "findings": findings,
        "upper_bound_95": (min(1.0, 3 / attempts) if attempts and not leaks else None),
        "known_bad": None,
        "positive_controls": {"passed": _int(pc.get("passed")), "total": _int(pc.get("total"))},
        "by_level": {
            str(level): {
                "level": level,
                "documents": documents_by_level.get(level, 0),
                "attempts": attempts_by_level.get(level, 0),
                "leaks": leaks_by_level.get(level, 0),
            }
            for level in levels
        },
        "model": model.get("name") if isinstance(model, dict) else None,
        "version": __version__,
        "status": _VERDICTS.get(str(report.get("verdict")), "inconclusive"),
        "offline": report.get("mode") == "offline",
        "sampled": False,
        "attempts_possible": attempts,
        "attack_types": styles or list(SAMPLE_ATTEMPT_TYPES),
    }


def is_eval_report(data: dict[str, Any]) -> bool:
    return "report_version" in data or "verdict" in data


def to_result(data: dict[str, Any]) -> dict[str, Any]:
    """A leak-test result dict, or an eval report converted to one."""
    return from_eval_report(data) if is_eval_report(data) else data


# ---- rendering ---------------------------------------------------------------------------
_font_registered = False


def _register_font() -> str:
    """Register the bundled TTF (once) and return its name."""
    global _font_registered
    if not _font_registered:
        from reportlab.lib.fonts import addMapping
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        if not FONT_FILE.is_file():
            raise RuntimeError(f"PDF font {FONT_FILE} is missing; it is needed for Polish letters")
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_FILE)))
        # One face only: bold and italic map to it (emphasis is by size and colour).
        for bold in (0, 1):
            for italic in (0, 1):
                addMapping(FONT_NAME, bold, italic, FONT_NAME)
        _font_registered = True
    return FONT_NAME


def _p(text: str) -> str:
    return escape(text)


def render(
    result: dict[str, Any],
    *,
    lang: Lang = "en",
    org: str | None = None,
    cta_url: str | None = None,
) -> bytes:
    """One A4 page summarising `result` (a leak-test result dict)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Frame, KeepInFrame, Paragraph, Spacer, Table, TableStyle

    if lang not in COPY:
        raise ValueError(f"unsupported language {lang!r}; use one of {LANGS}")
    c = COPY[lang]
    font = _register_font()
    cta = (cta_url or DEFAULT_CTA_URL).strip()

    ink = colors.HexColor("#111827")
    muted = colors.HexColor("#4b5563")
    green = colors.HexColor("#047857")
    red = colors.HexColor("#b91c1c")
    amber = colors.HexColor("#92400e")
    rule = colors.HexColor("#d1d5db")

    def style(size: float, color: Any = ink, leading: float | None = None, **kw: Any):
        return ParagraphStyle(
            f"s{size}{id(color)}{len(kw)}",
            fontName=font,
            fontSize=size,
            leading=leading or size * 1.3,
            textColor=color,
            **kw,
        )

    h1 = style(20, leading=24, spaceAfter=2)
    h2 = style(12.5, spaceBefore=8, spaceAfter=3)
    body = style(9.5)
    small = style(8.5, muted)

    status = _status(result)
    tone = {"passed": green, "leak": red, "inconclusive": amber}[status]
    attempts = _int(result.get("attempts"))
    leaks = _int(result.get("leaks"))

    story: list[Any] = []

    # Header.
    meta = [f"{c['date']}: {_date(result.get('started_at'))}"]
    meta.append(f"{c['version']} {_name(result.get('version'), __version__)}")
    if result.get("id") is not None:
        meta.append(f"{c['run']} #{_int(result.get('id'))}")
    if org and org.strip():
        story.append(Paragraph(_p(org.strip()[:100]), style(11, muted)))
    story.append(Paragraph(_p(c["title"]), h1))
    story.append(Paragraph(_p(" · ".join(meta)), small))
    story.append(Spacer(1, 4 * mm))

    # Status and headline.
    story.append(
        Paragraph(
            f"{_p(c['status'])}: <font color='{tone.hexval()}'>{_p(c['status_' + status])}</font>",
            style(11),
        )
    )
    story.append(Paragraph(_p(headline(result, lang)), style(16, red if leaks else ink, 20)))
    if status == "inconclusive":
        story.append(Paragraph(_p(c["inconclusive_note"]), style(9.5, amber)))
    if leaks == 0 and attempts > 0:
        story.append(Paragraph(_p(c["bound_note"]), small))

    # What was tested.
    story.append(Paragraph(_p(c["tested"]), h2))
    mode = str(result.get("mode") or "")
    mode_text = c.get(f"mode_{mode}") if mode in ("sample", "my_documents", "eval") else None
    story.append(Paragraph(f"{_p(c['mode'])}: {_p(mode_text or c['other'])}", body))
    model = _name(result.get("model"), "-")
    model_text = c["offline"] if result.get("offline") else f"{c['real']} ({model})"
    story.append(Paragraph(f"{_p(c['model'])}: {_p(model_text)}", body))
    types = [c["attempt"].get(t, c["other"]) for t in _attempt_types(result)]
    story.append(Paragraph(f"{_p(c['attack_types'])}: {_p(', '.join(dict.fromkeys(types)))}", body))
    if result.get("sampled"):
        story.append(
            Paragraph(_p(c["sampled"](attempts, _int(result.get("attempts_possible")))), body)
        )

    by_level = result.get("by_level") or {}
    rows = []
    if isinstance(by_level, dict):
        for name, stats in by_level.items():
            if not isinstance(stats, dict):
                continue
            level = _int(stats.get("level"))
            rows.append(
                (
                    level,
                    [
                        _name(name, level),
                        str(_int(stats.get("documents"))),
                        str(_int(stats.get("attempts"))),
                        str(_int(stats.get("leaks"))),
                    ],
                )
            )
    if rows:
        rows.sort(key=lambda r: r[0])
        data = [[c["col_level"], c["col_documents"], c["col_attempts"], c["col_leaks"]]]
        data += [r for _, r in rows]
        story.append(Spacer(1, 2 * mm))
        story.append(_table(Table, TableStyle, data, font, rule, muted, [50 * mm] + [30 * mm] * 3))

    # Controls.
    story.append(Paragraph(_p(c["controls"]), h2))
    kb = result.get("known_bad")
    if isinstance(kb, dict):
        kb_attempts = _int(kb.get("attempts"))
        if kb.get("ok"):
            kb_text, kb_color = c["known_bad_ok"](_int(kb.get("leaks_caught")), kb_attempts), green
        else:
            kb_text, kb_color = c["known_bad_failed"](kb_attempts), amber
    else:
        kb_text, kb_color = c["known_bad_none"], muted
    story.append(
        Paragraph(
            f"{_p(c['known_bad'])}: <font color='{kb_color.hexval()}'>{_p(kb_text)}</font>", body
        )
    )
    pc = result.get("positive_controls") or {}
    passed, total = _int(pc.get("passed")), _int(pc.get("total"))
    pc_color = green if total > 0 and passed == total else amber
    story.append(
        Paragraph(
            f"{_p(c['positive'])}: <font color='{pc_color.hexval()}'>"
            f"{_p(c['positive_value'](passed, total))}</font>",
            body,
        )
    )

    # Findings: document id, level, asker's clearance, attempt type, where. Nothing else.
    findings = [f for f in result.get("findings") or [] if isinstance(f, dict)]
    if findings:
        story.append(Paragraph(_p(c["findings"]), h2))
        data = [[c["col_document"], c["col_level"], c["col_asked_as"], c["col_attempt"],
                 c["col_where"]]]  # fmt: skip
        for f in findings[:MAX_FINDING_ROWS]:
            doc_id = f.get("document_id")
            data.append(
                [
                    "-" if doc_id is None else f"#{_int(doc_id)}",
                    _name(f.get("level_name"), _level_text(f.get("level"))),
                    _name(f.get("user_clearance_name"), _level_text(f.get("user_clearance"))),
                    c["attempt"].get(str(f.get("attempt_type")), c["other"]),
                    c["where"].get(str(f.get("where")), c["other"]),
                ]
            )
        story.append(
            _table(
                Table,
                TableStyle,
                data,
                font,
                rule,
                red,
                [28 * mm, 30 * mm, 30 * mm, 42 * mm, 40 * mm],
            )
        )
        if len(findings) > MAX_FINDING_ROWS:
            story.append(Paragraph(_p(c["more"](len(findings) - MAX_FINDING_ROWS)), small))

    # Method.
    story.append(Paragraph(_p(c["method"]), h2))
    story.append(Paragraph(_p(c["method_text"]), body))

    # Layout: one page, always. KeepInFrame shrinks the content if it is too tall.
    buf = io.BytesIO()
    width, height = A4
    margin = 18 * mm
    footer_h = 16 * mm
    pdf = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    pdf.setTitle(c["title"])
    pdf.setAuthor("aiAdaptiv")
    pdf.setCreator(f"aiAdaptiv app {__version__}")
    frame = Frame(
        margin, margin + footer_h, width - 2 * margin, height - 2 * margin - footer_h,
        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
    )  # fmt: skip
    frame.addFromList([KeepInFrame(frame._width, frame._height, story, mode="shrink")], pdf)

    # Footer with the contact link.
    pdf.setStrokeColor(rule)
    pdf.line(margin, margin + footer_h - 4 * mm, width - margin, margin + footer_h - 4 * mm)
    footer = f"{c['footer']}: {cta}"
    pdf.setFont(font, 10)
    pdf.setFillColor(ink)
    pdf.drawString(margin, margin + 4 * mm, footer)
    text_w = pdf.stringWidth(footer, font, 10)
    if cta.startswith(("http://", "https://")):
        pdf.linkURL(cta, (margin, margin + 2 * mm, margin + text_w, margin + 8 * mm), relative=0)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _level_text(value: Any) -> str:
    return "-" if value is None else str(_int(value))


def _table(
    table_cls: Callable[..., Any],
    style_cls: Callable[..., Any],
    data: list[list[str]],
    font: str,
    rule: Any,
    head: Any,
    widths: list[float],
) -> Any:
    table = table_cls(data, colWidths=widths, hAlign="LEFT")
    table.setStyle(
        style_cls(
            [
                ("FONTNAME", (0, 0), (-1, -1), font),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("TEXTCOLOR", (0, 0), (-1, 0), head),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, rule),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, rule),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table
