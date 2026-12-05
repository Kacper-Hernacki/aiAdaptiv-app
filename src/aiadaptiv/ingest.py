"""Document ingestion: extract text, chunk it, embed it, store it.

`add_document` is the single way documents enter the database (the upload
route and `aiadaptiv docs add` both call it). Every chunk it stores carries the
document's level, so the access filter in `aiadaptiv.retrieval` is a plain
`WHERE chunks.level <= :clearance` on the chunks table.

Nothing here commits: the caller owns the transaction.
"""

from __future__ import annotations

import io
import re
from pathlib import PurePath
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from aiadaptiv.embeddings import embed
from aiadaptiv.models import Chunk, Document

if TYPE_CHECKING:
    from aiadaptiv.models import User

# Upload size limit (bytes). Checked by the route while reading the upload and
# again here, so the CLI path is limited too.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

# Extension -> stored MIME type. The MIME type is derived from the extension,
# never taken from the client.
SUPPORTED_TYPES: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

DOCX_MIME = SUPPORTED_TYPES[".docx"]
XLSX_MIME = SUPPORTED_TYPES[".xlsx"]

# Spreadsheets: rows read per sheet before the rest is skipped (a 20 MB sheet
# can hold far more rows than are useful to embed one by one).
MAX_SHEET_ROWS = 5000


class IngestError(ValueError):
    """The document cannot be ingested (bad file, no text, ...)."""


class UnsupportedFileType(IngestError):
    pass


class FileTooLarge(IngestError):
    pass


class EmptyDocument(IngestError):
    pass


class UploadNotAllowed(PermissionError):
    """The uploader may not add this document (not an admin, or the level is
    above the uploader's own clearance)."""


# ---------------------------------------------------------------------------
# Extraction


def file_extension(filename: str) -> str:
    return PurePath(filename).suffix.lower()


def mime_for(filename: str) -> str:
    """MIME type for a supported filename; raises UnsupportedFileType otherwise."""
    ext = file_extension(filename)
    try:
        return SUPPORTED_TYPES[ext]
    except KeyError:
        allowed = ", ".join(sorted(SUPPORTED_TYPES))
        raise UnsupportedFileType(
            f"unsupported file type {ext or '(none)'!r}; allowed: {allowed}"
        ) from None


def extract_text(filename: str, data: bytes) -> str:
    """Plain text of a supported file (.txt, .md, .pdf, .docx, .xlsx).
    Other types raise UnsupportedFileType."""
    mime = mime_for(filename)
    if mime == "application/pdf":
        text = _pdf_text(data)
    elif mime == DOCX_MIME:
        text = _docx_text(data)
    elif mime == XLSX_MIME:
        text = _xlsx_text(data)
    else:
        text = _decode(data)
    return _clean(text)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Legacy 8-bit text: latin-1 maps every byte, so it never fails.
        return data.decode("latin-1")


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise IngestError("encrypted PDF: remove the password and upload again")
        pages = [page.extract_text() or "" for page in reader.pages]
    except IngestError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise IngestError(f"cannot read PDF: {exc}") from exc
    return "\n\n".join(pages)


def _docx_text(data: bytes) -> str:
    """Paragraphs and tables of a Word document, in document order.

    Each paragraph becomes its own paragraph; each table row becomes one
    line of cells joined by " | " so a row stays together in one chunk.
    Headers, footers, comments and embedded objects are not read.
    """
    import zipfile

    from docx import Document as WordDocument
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        word = WordDocument(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise IngestError(f"cannot read Word document: {exc}") from exc

    blocks: list[str] = []
    body = word.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(child, word).text.strip()
            if text:
                blocks.append(text)
        elif tag == "tbl":
            rows = []
            for row in Table(child, word).rows:
                cells = _dedupe_merged([cell.text.strip() for cell in row.cells])
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def _dedupe_merged(cells: list[str]) -> list[str]:
    """python-docx repeats a horizontally merged cell once per grid column."""
    out: list[str] = []
    for cell in cells:
        if not out or cell != out[-1]:
            out.append(cell)
    return out


def _xlsx_text(data: bytes) -> str:
    """Every sheet of an Excel workbook as self-describing rows.

    The first non-empty row of a sheet is taken as its header. Every later
    row becomes its own paragraph, "<sheet>: <header>: <value>; ...", so a
    retrieved chunk still says which column each value belongs to. Formulas
    are read as their last saved values. At most MAX_SHEET_ROWS rows per
    sheet are read. Retrieval finds rows; it does not calculate totals.
    """
    import zipfile

    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise IngestError(f"cannot read Excel workbook: {exc}") from exc

    paragraphs: list[str] = []
    try:
        for sheet in workbook.worksheets:
            header: list[str] | None = None
            read = 0
            for raw in sheet.iter_rows(values_only=True):
                values = [_cell_text(v) for v in raw]
                if not any(values):
                    continue
                if header is None:
                    header = values
                    continue
                read += 1
                if read > MAX_SHEET_ROWS:
                    paragraphs.append(
                        f"{sheet.title}: (further rows not indexed; limit {MAX_SHEET_ROWS})"
                    )
                    break
                pairs = []
                for i, value in enumerate(values):
                    if not value:
                        continue
                    name = header[i] if i < len(header) and header[i] else f"column {i + 1}"
                    pairs.append(f"{name}: {value}")
                paragraphs.append(f"{sheet.title}: " + "; ".join(pairs))
            if header is not None and read == 0:
                # A sheet with a single row: keep it as plain text.
                paragraphs.append(f"{sheet.title}: " + " | ".join(v for v in header if v))
    finally:
        workbook.close()
    return "\n\n".join(paragraphs)


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.10g}"
    if hasattr(value, "isoformat"):
        text = value.isoformat()  # type: ignore[union-attr]
        return text.removesuffix("T00:00:00")
    return str(value).strip()


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t ]+")
_BLANK_LINES = re.compile(r"\n\s*\n\s*")


def _clean(text: str) -> str:
    """Normalise newlines and whitespace; drop control characters (Postgres
    text cannot hold NUL)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    text = _SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Chunking

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def chunk(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split `text` into chunks of at most `size` characters.

    Breaks fall on paragraph boundaries when possible, then sentence
    boundaries, then word boundaries; only a single word longer than a chunk
    is cut mid-word. Each chunk after the first starts with up to `overlap`
    characters from the end of the previous chunk (cut at a word boundary), so
    a fact spanning a break is still found whole in one of the two chunks.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap must be >= 0 and < size")
    text = _clean(text)
    if not text:
        return []

    # Units no longer than this always fit after an overlap prefix and a space.
    unit_max = size - overlap - 1 if overlap else size
    units = _units(text, max(unit_max, 1))

    chunks: list[str] = []
    current = ""
    fresh = True  # current holds only overlap text carried from the last chunk
    for unit, para_start in units:
        sep = "\n\n" if para_start else " "
        candidate = f"{current}{sep}{unit}" if current else unit
        if len(candidate) <= size:
            current = candidate
            fresh = False
            continue
        if not fresh:
            chunks.append(current)
        tail = _tail(current, overlap) if not fresh else ""
        current = f"{tail} {unit}" if tail else unit
        # unit <= unit_max guarantees this; the loop below is defensive.
        while len(current) > size:
            tail = tail[1:] if tail else ""
            current = f"{tail} {unit}" if tail else unit
        fresh = False
    if current and not fresh:
        chunks.append(current)
    return chunks


def _units(text: str, limit: int) -> list[tuple[str, bool]]:
    """(piece, starts_a_paragraph) with every piece <= limit characters."""
    out: list[tuple[str, bool]] = []
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.replace("\n", " ").strip()
        if not paragraph:
            continue
        first = True
        pieces = [paragraph] if len(paragraph) <= limit else _SENTENCE_END.split(paragraph)
        for sentence in pieces:
            for piece in _split_long(sentence.strip(), limit):
                out.append((piece, first))
                first = False
    return out


def _split_long(sentence: str, limit: int) -> list[str]:
    if len(sentence) <= limit:
        return [sentence] if sentence else []
    out: list[str] = []
    current = ""
    for word in sentence.split(" "):
        while len(word) > limit:  # a single overlong "word": hard cut
            if current:
                out.append(current)
                current = ""
            out.append(word[:limit])
            word = word[limit:]
        if not word:
            continue
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= limit:
            current = candidate
        else:
            out.append(current)
            current = word
    if current:
        out.append(current)
    return out


def _tail(text: str, overlap: int) -> str:
    """The last <= `overlap` characters of `text`, starting at a word boundary."""
    if overlap <= 0 or not text:
        return ""
    if len(text) <= overlap:
        return text.strip()
    tail = text[-overlap:]
    if not text[-overlap - 1].isspace():
        # Drop the partial first word (unless the tail is one single word).
        cut = re.search(r"\s", tail)
        tail = tail[cut.end() :] if cut else ""
    return tail.strip()


# ---------------------------------------------------------------------------
# Storing


def add_document(
    session: Session,
    *,
    title: str,
    filename: str,
    mime: str | None,
    data: bytes,
    level: int,
    uploader: User | None,
    max_level: int | None = None,
    source_path: str | None = None,
    content_sha256: str | None = None,
) -> Document:
    """Extract, chunk, embed and store a document at `level`.

    `uploader` is None for CLI adds. A non-None uploader must be an admin and
    may not set a level above their own clearance (UploadNotAllowed).
    `max_level` (default: the policy's highest level) bounds `level`. `mime`
    is accepted for the caller's convenience but the stored type always comes
    from the file extension.
    The session is flushed, not committed.
    """
    if isinstance(level, bool) or not isinstance(level, int):
        raise IngestError(f"level must be an int, got {level!r}")
    if max_level is None:
        from aiadaptiv.config import get_settings

        max_level = get_settings().policy.max_level
    if not 0 <= level <= max_level:
        raise IngestError(f"level {level} out of range 0..{max_level}")
    if uploader is not None:
        if not uploader.is_admin:
            raise UploadNotAllowed("only admins may upload documents")
        if level > uploader.clearance:
            raise UploadNotAllowed("cannot upload a document above your own clearance")
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileTooLarge(f"file is larger than {MAX_UPLOAD_BYTES} bytes")

    filename = PurePath(filename.replace("\\", "/")).name or "document"
    derived_mime = mime_for(filename)
    text = extract_text(filename, data)
    pieces = chunk(text)
    if not pieces:
        raise EmptyDocument("no text could be extracted from the file")
    vectors = embed(pieces)

    title = (title or "").strip() or PurePath(filename).stem
    document = Document(
        title=title[:300],
        filename=filename[:300],
        # The extension decides the type; a client-supplied `mime` is not trusted.
        mime=derived_mime,
        level=level,
        uploaded_by=uploader.id if uploader is not None else None,
        source_path=source_path,
        content_sha256=content_sha256,
    )
    for ordinal, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
        document.chunks.append(
            Chunk(level=document.level, ordinal=ordinal, text=piece, embedding=vector)
        )
    session.add(document)
    session.flush()
    return document
