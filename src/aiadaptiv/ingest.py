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
}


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
    """Plain text of a .txt, .md or .pdf file. Other types raise UnsupportedFileType."""
    mime = mime_for(filename)
    text = _pdf_text(data) if mime == "application/pdf" else _decode(data)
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
    )
    for ordinal, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
        document.chunks.append(
            Chunk(level=document.level, ordinal=ordinal, text=piece, embedding=vector)
        )
    session.add(document)
    session.flush()
    return document
