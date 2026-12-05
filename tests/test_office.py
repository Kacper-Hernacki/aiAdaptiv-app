"""Word (.docx) and Excel (.xlsx) extraction. No database needed."""

from __future__ import annotations

import datetime as dt
import io

import pytest
from docx import Document as WordDocument
from openpyxl import Workbook

from aiadaptiv import ingest
from aiadaptiv.ingest import IngestError, UnsupportedFileType, extract_text, mime_for


def make_docx() -> bytes:
    word = WordDocument()
    word.add_heading("Travel policy", level=1)
    word.add_paragraph("Employees book trains for trips under 500 km.")
    table = word.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Trip"
    table.cell(0, 1).text = "Limit"
    table.cell(1, 0).text = "Hotel night"
    table.cell(1, 1).text = "450 PLN"
    word.add_paragraph("Receipts go to finance within 14 days.")
    out = io.BytesIO()
    word.save(out)
    return out.getvalue()


def make_xlsx(rows_per_sheet: dict[str, list[list[object]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in rows_per_sheet.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_office_types_are_supported():
    assert mime_for("Report.DOCX") == ingest.DOCX_MIME
    assert mime_for("budget.xlsx") == ingest.XLSX_MIME
    with pytest.raises(UnsupportedFileType):
        mime_for("old.doc")
    with pytest.raises(UnsupportedFileType):
        mime_for("old.xls")


def test_docx_keeps_paragraphs_and_tables_in_order():
    text = extract_text("policy.docx", make_docx())
    assert "Travel policy" in text
    assert "Hotel night | 450 PLN" in text
    assert text.index("trains") < text.index("Hotel night") < text.index("Receipts")


def test_docx_merged_cells_are_not_repeated():
    word = WordDocument()
    table = word.add_table(rows=1, cols=3)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "Q1"
    table.cell(0, 2).text = "120"
    out = io.BytesIO()
    word.save(out)
    assert extract_text("t.docx", out.getvalue()) == "Q1 | 120"


def test_xlsx_rows_carry_their_headers():
    data = make_xlsx(
        {
            "Sales": [
                ["Month", "Region", "Revenue", "Closed"],
                [dt.date(2026, 3, 1), "North", 125000.5, True],
                [None, None, None, None],
                [dt.datetime(2026, 4, 1), "South", 98000, False],
            ],
            "Notes": [["Only a title row"]],
        }
    )
    text = extract_text("sales.xlsx", data)
    paragraphs = text.split("\n\n")
    assert "Sales: Month: 2026-03-01; Region: North; Revenue: 125000.5; Closed: yes" in paragraphs
    assert "Sales: Month: 2026-04-01; Region: South; Revenue: 98000; Closed: no" in paragraphs
    assert "Notes: Only a title row" in paragraphs


def test_xlsx_missing_header_names_fall_back_to_column_numbers():
    text = extract_text("x.xlsx", make_xlsx({"S": [["Name", None], ["Ala", 7]]}))
    assert text == "S: Name: Ala; column 2: 7"


def test_xlsx_row_limit(monkeypatch):
    monkeypatch.setattr(ingest, "MAX_SHEET_ROWS", 2)
    rows = [["n"]] + [[i] for i in range(5)]
    text = extract_text("big.xlsx", make_xlsx({"S": rows}))
    assert text.count("S: n:") == 2
    assert "further rows not indexed" in text


def test_xlsx_rows_chunk_on_row_boundaries():
    rows = [["Product", "Description"]] + [[f"P{i}", "x" * 120] for i in range(20)]
    chunks = ingest.chunk(extract_text("p.xlsx", make_xlsx({"Catalog": rows})))
    assert len(chunks) > 1
    for piece in chunks:
        # every chunk starts at a row (or is overlap from the previous row's end)
        assert "Catalog: Product:" in piece


@pytest.mark.parametrize("name", ["broken.docx", "broken.xlsx"])
def test_broken_office_files_raise_ingest_error(name):
    with pytest.raises(IngestError):
        extract_text(name, b"this is not a zip file")


def test_empty_workbook_has_no_text():
    assert extract_text("empty.xlsx", make_xlsx({"S": []})) == ""
