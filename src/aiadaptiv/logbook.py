"""The request log: admin-only `GET /api/log` and `aiadaptiv log tail [-n N]`.

Every chat request writes one `RequestLog` row (see `aiadaptiv.chat`). The
question is stored Presidio-redacted, or withheld when redaction cannot run;
no document text is ever logged, only document ids.

- `GET /api/log?limit=N` (admin; default 50, max 500): the latest N rows,
  newest first, as JSON.
- `aiadaptiv log tail [-n N]`: the latest N rows, oldest first (like `tail`).

A `withheld` row (step 14: the question was not sent to an external model)
keeps `{"provider", "model", "documents": [{"id", "level"}]}` as JSON in
`error`; `row_json` returns it as `withheld` and puts a readable
"did not go to <provider>" in `error`.

The router is included by `aiadaptiv.routes.chat`, so `app.py` needs no change.
"""

from __future__ import annotations

import json
from typing import Any

import typer
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiadaptiv.db import get_session
from aiadaptiv.deps import require_admin
from aiadaptiv.models import RequestLog, User

DEFAULT_LIMIT = 50
MAX_LIMIT = 500

router = APIRouter(tags=["log"])


def latest(session: Session, limit: int = DEFAULT_LIMIT) -> list[tuple[RequestLog, str | None]]:
    """The latest `limit` rows with the user's email, newest first."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    statement = (
        select(RequestLog, User.email)
        .outerjoin(User, User.id == RequestLog.user_id)
        .order_by(RequestLog.ts.desc(), RequestLog.id.desc())
        .limit(limit)
    )
    return [(entry, email) for entry, email in session.execute(statement).all()]


def withheld_info(entry: RequestLog) -> dict[str, Any] | None:
    """The provider and documents of a `withheld` row (None for other rows)."""
    if entry.status != "withheld" or not entry.error:
        return None
    try:
        data = json.loads(entry.error)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    documents = [
        {"id": int(d["id"]), "level": int(d["level"])}
        for d in data.get("documents") or []
        if isinstance(d, dict) and "id" in d and "level" in d
    ]
    return {
        "provider": str(data.get("provider") or entry.model or "?"),
        "model": data.get("model") or entry.model,
        "documents": documents,
    }


def _error_text(entry: RequestLog, withheld: dict[str, Any] | None) -> str | None:
    if withheld is None:
        return entry.error
    return f"did not go to {withheld['provider']}"


def row_json(entry: RequestLog, email: str | None = None) -> dict[str, Any]:
    withheld = withheld_info(entry)
    return {
        "id": entry.id,
        "ts": entry.ts.isoformat() if entry.ts else None,
        "user_id": entry.user_id,
        "user_email": email,
        "question_redacted": entry.question_redacted,
        "model": entry.model,
        "effective_level": entry.effective_level,
        "document_ids": list(entry.document_ids or []),
        "prompt_tokens": entry.prompt_tokens,
        "completion_tokens": entry.completion_tokens,
        "cost_usd": float(entry.cost_usd or 0),
        "redactions": entry.redactions,
        "status": entry.status,
        "error": _error_text(entry, withheld),
        "withheld": withheld,
        "latency_ms": entry.latency_ms,
    }


@router.get("/api/log")
def api_log(
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return [row_json(entry, email) for entry, email in latest(session, limit)]


# ---- CLI -----------------------------------------------------------------------
log_app = typer.Typer(help="Read the request log.", no_args_is_help=True)


def format_row(entry: RequestLog, email: str | None) -> str:
    ts = entry.ts.strftime("%Y-%m-%d %H:%M:%S") if entry.ts else "?"
    docs = ",".join(str(d) for d in entry.document_ids or []) or "-"
    line = (
        f"#{entry.id} {ts} {email or entry.user_id or '-'} {entry.status} "
        f"model={entry.model or '-'} level={entry.effective_level} docs={docs} "
        f"tokens={entry.prompt_tokens}/{entry.completion_tokens} "
        f"cost=${float(entry.cost_usd or 0):.6f} redactions={entry.redactions} "
        f"{entry.latency_ms}ms"
    )
    line += f"\n    q: {entry.question_redacted}"
    withheld = withheld_info(entry)
    if withheld is not None:
        docs = ", ".join(f"#{d['id']} (level {d['level']})" for d in withheld["documents"])
        line += f"\n    did not go to {withheld['provider']}: {docs or '-'}"
    elif entry.error:
        line += f"\n    error: {entry.error}"
    return line


@log_app.command("tail")
def tail(
    n: int = typer.Option(
        20, "-n", "--lines", min=1, max=MAX_LIMIT, help="How many recent requests."
    ),
) -> None:
    """Show the most recent requests, oldest first."""
    from aiadaptiv.db import session_scope

    with session_scope() as session:
        rows = latest(session, n)
        lines = [format_row(entry, email) for entry, email in reversed(rows)]
    if not lines:
        typer.echo("no requests logged yet")
        return
    for line in lines:
        typer.echo(line)


def register(app: typer.Typer) -> None:
    app.add_typer(log_app, name="log")
