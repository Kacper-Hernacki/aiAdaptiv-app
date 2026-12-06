"""Documents: list, upload, view, delete.

Visibility rule, applied in the SQL of every lookup: a user sees a document
iff `document.level <= user.clearance`. A document above the user's clearance
answers exactly like one that does not exist (404, same body), so its
existence is not revealed.

Routes:
- GET  /documents                 HTML list (+ upload form for admins)
- POST /documents                 upload (admin; multipart file, title, level)
- GET  /documents/{id}            HTML view of the document's text
- POST /documents/{id}/delete     delete from the HTML page (admin)
- GET  /api/documents             JSON list
- POST /api/documents             upload, JSON
- GET  /api/documents/{id}        JSON metadata + chunk texts
- DELETE /api/documents/{id}      delete (admin)

An admin may not upload above their own clearance (403). Levels come from the
effective policy (`settings_store.effective_policy`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiadaptiv import ingest, settings_store
from aiadaptiv.config import PolicyError, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.deps import get_current_user, require_admin
from aiadaptiv.models import Chunk, Document, User
from aiadaptiv.routes import templates

router = APIRouter(tags=["documents"])

NOT_FOUND = "document not found"
READ_CHUNK = 64 * 1024


# ---------------------------------------------------------------------------
# Queries (the level filter is always in the WHERE clause)


def visible_documents(session: Session, user: User) -> list[tuple[Document, int]]:
    """Documents the user may read with their chunk counts, newest first."""
    counts = (
        select(Chunk.document_id, func.count(Chunk.id).label("n"))
        .group_by(Chunk.document_id)
        .subquery()
    )
    statement = (
        select(Document, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.document_id == Document.id)
        .where(Document.level <= user.clearance)
        .order_by(Document.created_at.desc(), Document.id.desc())
    )
    return [(doc, int(n)) for doc, n in session.execute(statement).all()]


def get_visible_document(session: Session, user: User, document_id: int) -> Document:
    """The document if it exists and the user may read it, else 404."""
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.level <= user.clearance)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return document


def visible_chunks(session: Session, user: User, document: Document) -> list[Chunk]:
    return list(
        session.scalars(
            select(Chunk)
            .where(Chunk.document_id == document.id, Chunk.level <= user.clearance)
            .order_by(Chunk.ordinal)
        )
    )


def _level_name(level: int) -> str:
    try:
        return get_settings().policy.level_name(level)
    except PolicyError:
        return str(level)


def _document_json(document: Document, chunk_count: int | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": document.id,
        "title": document.title,
        "filename": document.filename,
        "mime": document.mime,
        "level": document.level,
        "level_name": _level_name(document.level),
        "uploaded_by": document.uploaded_by,
        "created_at": document.created_at.isoformat() if document.created_at else None,
    }
    if chunk_count is not None:
        data["chunks"] = chunk_count
    return data


def _wants_html(request: Request) -> bool:
    return "text/html" in request.headers.get("accept", "")


# ---------------------------------------------------------------------------
# Upload


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    """Read at most `limit` bytes; 413 as soon as the upload is larger."""
    parts: list[bytes] = []
    size = 0
    while True:
        block = await upload.read(READ_CHUNK)
        if not block:
            break
        size += len(block)
        if size > limit:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, f"file is larger than {limit} bytes"
            )
        parts.append(block)
    return b"".join(parts)


async def _upload(
    session: Session, user: User, file: UploadFile, title: str, level: str
) -> Document:
    policy = settings_store.effective_policy(session)
    try:
        level_value = policy.level_value(level)
    except PolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    # Checked before the file is read or anything touches the database.
    if level_value > user.clearance:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "cannot upload a document above your own clearance"
        )
    filename = file.filename or ""
    try:
        ingest.mime_for(filename)
    except ingest.UnsupportedFileType as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    data = await _read_limited(file, ingest.MAX_UPLOAD_BYTES)
    try:
        document = ingest.add_document(
            session,
            title=title,
            filename=filename,
            mime=None,
            data=data,
            level=level_value,
            uploader=user,
            max_level=policy.max_level,
        )
    except ingest.UploadNotAllowed as exc:
        session.rollback()
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except ingest.UnsupportedFileType as exc:
        session.rollback()
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    except ingest.FileTooLarge as exc:
        session.rollback()
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ingest.IngestError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    session.commit()
    return document


@router.post("/api/documents", status_code=status.HTTP_201_CREATED)
async def api_upload(
    file: UploadFile = File(...),
    title: str = Form(""),
    level: str = Form(...),
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    document = await _upload(session, user, file, title, level)
    return _document_json(document, len(document.chunks))


@router.post("/documents", status_code=status.HTTP_201_CREATED, response_model=None)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(""),
    level: str = Form(...),
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> Response | dict[str, Any]:
    """Multipart upload. Browsers (Accept: text/html) are redirected back to
    the list, or shown the list with the error; other clients get JSON."""
    if not _wants_html(request):
        document = await _upload(session, user, file, title, level)
        return _document_json(document, len(document.chunks))
    try:
        await _upload(session, user, file, title, level)
    except HTTPException as exc:
        return _render_list(request, session, user, error=str(exc.detail), code=exc.status_code)
    return RedirectResponse("/documents", status_code=status.HTTP_303_SEE_OTHER)


# ---------------------------------------------------------------------------
# List and view


def _render_list(
    request: Request,
    session: Session,
    user: User,
    *,
    error: str | None = None,
    code: int = 200,
) -> HTMLResponse:
    policy = settings_store.effective_policy(session)
    rows = [{**_document_json(doc), "chunks": n} for doc, n in visible_documents(session, user)]
    return templates.TemplateResponse(
        request,
        "documents.html",
        {
            "view": "list",
            "user": user,
            "documents": rows,
            # An admin may only pick levels up to their own clearance.
            "upload_levels": [name for i, name in enumerate(policy.levels) if i <= user.clearance],
            "max_upload_mb": ingest.MAX_UPLOAD_BYTES // (1024 * 1024),
            "error": error,
        },
        status_code=code,
    )


@router.get("/documents", response_class=HTMLResponse)
def list_page(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> HTMLResponse:
    return _render_list(request, session, user)


@router.get("/api/documents")
def api_list(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return [_document_json(doc, n) for doc, n in visible_documents(session, user)]


@router.get("/documents/{document_id}", response_class=HTMLResponse)
def view_page(
    request: Request,
    document_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> HTMLResponse:
    document = get_visible_document(session, user, document_id)
    return templates.TemplateResponse(
        request,
        "documents.html",
        {
            "view": "detail",
            "user": user,
            "document": _document_json(document),
            "chunks": [c.text for c in visible_chunks(session, user, document)],
            "error": None,
        },
    )


@router.get("/api/documents/{document_id}")
def api_get(
    document_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    document = get_visible_document(session, user, document_id)
    chunks = visible_chunks(session, user, document)
    data = _document_json(document, len(chunks))
    data["chunk_texts"] = [c.text for c in chunks]
    return data


# ---------------------------------------------------------------------------
# Delete


def _delete(session: Session, user: User, document_id: int) -> None:
    document = get_visible_document(session, user, document_id)
    session.delete(document)
    session.commit()


@router.delete("/api/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete(
    document_id: int,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> Response:
    _delete(session, user, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/documents/{document_id}/delete")
def delete_from_page(
    document_id: int,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    _delete(session, user, document_id)
    return RedirectResponse("/documents", status_code=status.HTTP_303_SEE_OTHER)
