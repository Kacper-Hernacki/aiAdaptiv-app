"""`aiadaptiv docs add PATH --level LEVEL [--title T]` and `aiadaptiv docs list`.

CLI adds have no uploading user (`Document.uploaded_by` is NULL): whoever can
run the CLI already has the database credentials.
"""

from __future__ import annotations

from pathlib import Path

import typer

docs_app = typer.Typer(help="Manage documents.", no_args_is_help=True)


@docs_app.command("add")
def add(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    level: str = typer.Option(..., "--level", "-l", help="Access level name (or number)."),
    title: str | None = typer.Option(None, "--title", "-t", help="Defaults to the file name."),
) -> None:
    """Extract, chunk, embed and store a .txt, .md, .pdf, .docx or .xlsx file."""
    from aiadaptiv import db as kbdb
    from aiadaptiv import ingest
    from aiadaptiv.config import PolicyError, get_settings

    policy = get_settings().policy
    try:
        level_value = policy.level_value(level)
    except PolicyError as exc:
        raise typer.BadParameter(str(exc), param_hint="--level") from exc
    if path.stat().st_size > ingest.MAX_UPLOAD_BYTES:
        typer.echo(f"error: file is larger than {ingest.MAX_UPLOAD_BYTES} bytes", err=True)
        raise typer.Exit(1)
    data = path.read_bytes()
    try:
        with kbdb.session_scope() as session:
            document = ingest.add_document(
                session,
                title=title or path.stem,
                filename=path.name,
                mime=None,
                data=data,
                level=level_value,
                uploader=None,
                max_level=policy.max_level,
            )
            doc_id, n_chunks = document.id, len(document.chunks)
    except ingest.IngestError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(
        f"added document {doc_id} ({policy.level_name(level_value)}, {n_chunks} chunks): "
        f"{title or path.stem}"
    )


@docs_app.command("list")
def list_documents() -> None:
    """List every document (the CLI is not limited by a clearance)."""
    from sqlalchemy import func, select

    from aiadaptiv import db as kbdb
    from aiadaptiv.config import get_settings
    from aiadaptiv.models import Chunk, Document

    policy = get_settings().policy
    with kbdb.session_scope() as session:
        rows = session.execute(
            select(Document.id, Document.level, Document.title, func.count(Chunk.id))
            .outerjoin(Chunk, Chunk.document_id == Document.id)
            .group_by(Document.id)
            .order_by(Document.id)
        ).all()
    if not rows:
        typer.echo("no documents")
        return
    for doc_id, level, doc_title, n in rows:
        name = policy.levels[level] if 0 <= level < len(policy.levels) else str(level)
        typer.echo(f"{doc_id:>5}  {name:<14}{n:>5} chunks  {doc_title}")


def register(app: typer.Typer) -> None:
    app.add_typer(docs_app, name="docs")
