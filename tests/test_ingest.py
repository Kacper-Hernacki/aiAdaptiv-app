"""Extraction, chunking and storing documents (ingest.py) and the CLI.

Extraction and chunking tests need no database; the add_document and CLI
tests need Postgres and skip without it.
"""

from __future__ import annotations

import re
from contextlib import contextmanager

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from aiadaptiv import ingest
from aiadaptiv.ingest import (
    EmptyDocument,
    FileTooLarge,
    IngestError,
    UnsupportedFileType,
    UploadNotAllowed,
    add_document,
    chunk,
    extract_text,
)
from aiadaptiv.models import Chunk, Document


def make_pdf(*pages: str) -> bytes:
    """A minimal valid PDF, one page per argument, text in Helvetica."""
    objects: list[bytes] = []
    n_pages = len(pages)
    font_id = 3 + 2 * n_pages
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, text in enumerate(pages):
        content_id = 4 + 2 * i
        lines = text.split("\n")
        ops = ["BT", "/F1 12 Tf", "14 TL", "72 720 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({escaped}) Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode()
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def words(text: str) -> list[str]:
    return re.findall(r"\S+", text)


# ---------------------------------------------------------------------------
# Extraction (no database)


def test_extract_text_plain_and_markdown():
    assert extract_text("notes.txt", b"Hello\r\nworld\x00!") == "Hello\nworld!"
    assert extract_text("README.MD", b"# Title\n\n\n\nBody  text") == "# Title\n\nBody text"
    # UTF-8 BOM is dropped; non-UTF-8 bytes still decode.
    assert extract_text("bom.txt", b"\xef\xbb\xbfZa\xc5\xbc\xc3\xb3\xc5\x82\xc4\x87") == "Zażółć"
    assert extract_text("latin.txt", b"caf\xe9") == "café"


def test_extract_text_pdf_built_in_test():
    data = make_pdf("Quarterly revenue grew 12 percent.\nMargins held.", "Second page here.")
    text = extract_text("report.pdf", data)
    assert "Quarterly revenue grew 12 percent." in text
    assert "Margins held." in text
    assert "Second page here." in text
    assert text.index("Quarterly") < text.index("Second page")


@pytest.mark.parametrize(
    "name", ["evil.exe", "slides.pptx", "old.doc", "old.xls", "noext", "a.html"]
)
def test_extract_text_rejects_other_types(name):
    with pytest.raises(UnsupportedFileType):
        extract_text(name, b"anything")


def test_extract_text_rejects_broken_pdf():
    with pytest.raises(IngestError):
        extract_text("broken.pdf", b"%PDF-1.4 this is not really a pdf")


def test_mime_comes_from_extension():
    assert ingest.mime_for("a.TXT") == "text/plain"
    assert ingest.mime_for("a.md") == "text/markdown"
    assert ingest.mime_for("dir/a.pdf") == "application/pdf"


# ---------------------------------------------------------------------------
# Chunking (no database)


def _sentences(n: int, start: int = 0) -> str:
    return " ".join(
        f"Sentence number {i} talks about topic {i % 7}." for i in range(start, start + n)
    )


def test_chunk_empty_and_short():
    assert chunk("") == []
    assert chunk("   \n\n  ") == []
    assert chunk("One short paragraph.") == ["One short paragraph."]


def test_chunk_respects_size_and_covers_all_text():
    text = "\n\n".join(_sentences(12, start=100 * p) for p in range(6))
    pieces = chunk(text, size=800, overlap=100)
    assert len(pieces) > 3
    assert all(0 < len(p) <= 800 for p in pieces)
    # Every word of the source appears, in order, once overlaps are removed.
    source = words(text)
    position = 0
    for piece in pieces:
        piece_words = words(piece)
        # The piece is a contiguous run of source words.
        start = _find_run(source, piece_words)
        assert start is not None, piece
        assert start <= position, "gap between chunks"
        position = max(position, start + len(piece_words))
    assert position == len(source)


def _find_run(haystack: list[str], needle: list[str]) -> int | None:
    for i in range(len(haystack) - len(needle) + 1):
        if haystack[i : i + len(needle)] == needle:
            return i
    return None


def test_chunk_breaks_on_sentence_boundaries_and_overlaps():
    text = _sentences(60)  # one long paragraph
    pieces = chunk(text, size=800, overlap=100)
    assert len(pieces) >= 3
    for piece in pieces[:-1]:
        assert piece.endswith("."), piece[-40:]
    for previous, current in zip(pieces, pieces[1:], strict=False):
        # The next chunk starts with text from the end of the previous one.
        head = " ".join(words(current)[:3])
        assert head in previous[-120:], (head, previous[-120:])


def test_chunk_prefers_paragraph_boundaries():
    para_a = "Alpha. " * 50  # ~350 chars
    para_b = "Bravo. " * 50
    para_c = "Charlie. " * 50
    pieces = chunk(f"{para_a}\n\n{para_b}\n\n{para_c}", size=800, overlap=0)
    assert pieces[0].endswith("Bravo.")
    assert "Charlie" not in pieces[0]
    assert "\n\n" in pieces[0]


def test_chunk_hard_splits_overlong_words():
    blob = "x" * 2000
    pieces = chunk(f"start {blob} end", size=300, overlap=50)
    assert all(len(p) <= 300 for p in pieces)
    assert "".join(words(" ".join(pieces))).count("x") >= 2000


def test_chunk_validates_arguments():
    with pytest.raises(ValueError):
        chunk("text", size=0)
    with pytest.raises(ValueError):
        chunk("text", size=100, overlap=100)


# ---------------------------------------------------------------------------
# add_document guards that fail before touching the database


class _FakeUser:
    def __init__(self, clearance: int, is_admin: bool = True, id: int = 1):
        self.clearance, self.is_admin, self.id = clearance, is_admin, id


class _NoSession:
    def __getattr__(self, name):  # any use of the session is a test failure
        raise AssertionError(f"session.{name} used")


def _add(**overrides):
    kwargs = dict(
        title="T",
        filename="a.txt",
        mime="text/plain",
        data=b"hello",
        level=1,
        uploader=None,
        max_level=3,
    )
    kwargs.update(overrides)
    return add_document(_NoSession(), **kwargs)


def test_add_document_refuses_uploader_above_own_clearance():
    with pytest.raises(UploadNotAllowed):
        _add(level=3, uploader=_FakeUser(clearance=2))


def test_add_document_refuses_non_admin_uploader():
    with pytest.raises(UploadNotAllowed):
        _add(level=0, uploader=_FakeUser(clearance=3, is_admin=False))


@pytest.mark.parametrize("level", [-1, 4, True, "1"])
def test_add_document_rejects_bad_levels(level):
    with pytest.raises(IngestError):
        _add(level=level)


def test_add_document_size_limit(monkeypatch):
    monkeypatch.setattr(ingest, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(FileTooLarge):
        _add(data=b"x" * 11)


def test_add_document_rejects_unsupported_type():
    with pytest.raises(UnsupportedFileType):
        _add(filename="a.exe")


def test_add_document_rejects_empty_text():
    with pytest.raises(EmptyDocument):
        _add(data=b"  \n\n ")


def test_cli_docs_help():
    from aiadaptiv.cli import app

    result = CliRunner().invoke(app, ["docs", "--help"])
    assert result.exit_code == 0
    assert "add" in result.output and "list" in result.output


def test_cli_docs_add_rejects_unknown_level(tmp_path):
    from aiadaptiv.cli import app

    path = tmp_path / "a.txt"
    path.write_text("hello")
    result = CliRunner().invoke(app, ["docs", "add", str(path), "--level", "top-secret"])
    assert result.exit_code != 0


# ---------------------------------------------------------------------------
# Storing (needs Postgres)


def test_add_document_stores_chunks_with_document_level(db, make_user):
    admin = make_user("confidential", is_admin=True)
    text = "\n\n".join(_sentences(15) for _ in range(4))
    doc = add_document(
        db,
        title="  ",
        filename="../../etc/plan.md",
        mime="application/x-evil",
        data=text.encode(),
        level=2,
        uploader=admin,
    )
    db.commit()
    stored = db.get(Document, doc.id)
    assert stored.level == 2
    assert stored.uploaded_by == admin.id
    assert stored.filename == "plan.md"  # path components dropped
    assert stored.title == "plan"  # blank title -> file stem
    assert stored.mime == "text/markdown"  # from the extension, not the client
    chunks = db.scalars(select(Chunk).where(Chunk.document_id == doc.id)).all()
    assert len(chunks) == len(chunk(text)) > 1
    assert {c.level for c in chunks} == {2}
    assert [c.ordinal for c in sorted(chunks, key=lambda c: c.ordinal)] == list(range(len(chunks)))
    assert all(len(c.embedding) == 384 for c in chunks)


def test_add_document_pdf(db):
    doc = add_document(
        db,
        title="PDF",
        filename="r.pdf",
        mime=None,
        data=make_pdf("Board minutes: approve the merger."),
        level=0,
        uploader=None,
    )
    assert doc.uploaded_by is None
    assert "approve the merger" in doc.chunks[0].text


def test_deleting_document_deletes_chunks(db):
    doc = add_document(
        db, title="x", filename="x.txt", mime=None, data=b"some text", level=0, uploader=None
    )
    db.commit()
    doc_id = doc.id
    db.delete(doc)
    db.commit()
    assert db.scalars(select(Chunk).where(Chunk.document_id == doc_id)).all() == []


@pytest.fixture
def cli_session(db, monkeypatch):
    """Point the CLI's session_scope at the test's rolled-back session."""
    from aiadaptiv import db as kbdb

    @contextmanager
    def scope():
        yield db
        db.flush()

    monkeypatch.setattr(kbdb, "session_scope", scope)
    return db


def test_cli_docs_add_and_list(cli_session, tmp_path):
    from aiadaptiv.cli import app

    path = tmp_path / "handbook.md"
    path.write_text("# Handbook\n\nThe office opens at nine.")
    runner = CliRunner()
    result = runner.invoke(
        app, ["docs", "add", str(path), "--level", "confidential", "--title", "Staff handbook"]
    )
    assert result.exit_code == 0, result.output
    assert "confidential" in result.output
    doc = cli_session.scalars(select(Document).where(Document.title == "Staff handbook")).one()
    assert doc.level == 2 and doc.uploaded_by is None
    assert {c.level for c in doc.chunks} == {2}

    result = runner.invoke(app, ["docs", "list"])
    assert result.exit_code == 0, result.output
    assert "Staff handbook" in result.output
