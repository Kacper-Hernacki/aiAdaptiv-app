"""Ask page and JSON API (the pipeline itself is `aiadaptiv.chat`).

Routes:
- GET  /ask        HTML form (question + model choice)
- POST /ask        form post; renders the answer, sources, model and cost
- POST /api/ask    JSON `{"question": str, "model": str | null}`
- GET  /api/log    admin-only request log (from `aiadaptiv.logbook`, included here)

Errors (JSON `{"detail", "status", "log_id"}`; the HTML page shows the
message with the same HTTP status):
- 429 monthly budget reached (user or global)
- 503 no approved model may see the retrieved documents. A policy problem on
  the server side, not something the client can fix by retrying differently,
  hence 503 rather than 409.
- 409 withheld: the documents are above every model and the question would
  have gone to an external one, so nothing was sent (`status: "withheld"`;
  the message names the provider)
- 400 unknown model name, or an empty / too long question
- 500 anything else (details only in the log)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from aiadaptiv import chat, logbook, settings_store
from aiadaptiv.config import Policy, PolicyError
from aiadaptiv.db import get_session
from aiadaptiv.deps import get_current_user
from aiadaptiv.models import User
from aiadaptiv.routes import templates

router = APIRouter(tags=["chat"])
router.include_router(logbook.router)

HTTP_STATUS: dict[type[chat.ChatError], int] = {
    chat.BudgetExceededError: status.HTTP_429_TOO_MANY_REQUESTS,
    chat.WithheldError: status.HTTP_409_CONFLICT,
    chat.NoModelError: status.HTTP_503_SERVICE_UNAVAILABLE,
    chat.UnknownModelError: status.HTTP_400_BAD_REQUEST,
    chat.InvalidQuestion: status.HTTP_400_BAD_REQUEST,
}


def http_status(exc: chat.ChatError) -> int:
    return HTTP_STATUS.get(type(exc), status.HTTP_500_INTERNAL_SERVER_ERROR)


class AskRequest(BaseModel):
    # No max_length here: chat.answer refuses (and logs) over-long questions.
    question: str = Field(...)
    model: str | None = None


def _level_name(policy: Policy, level: int) -> str:
    try:
        return policy.level_name(level)
    except PolicyError:
        return str(level)


def answer_json(answer: chat.Answer, policy: Policy) -> dict[str, Any]:
    return {
        "text": answer.text,
        "sources": [
            {"number": s.number, "document_id": s.document_id, "title": s.title}
            for s in answer.sources
        ],
        "model": answer.model,
        "cost_usd": float(answer.cost_usd),
        "effective_level": answer.effective_level,
        "effective_level_name": _level_name(policy, answer.effective_level),
        "redactions": answer.redactions,
        "prompt_tokens": answer.prompt_tokens,
        "completion_tokens": answer.completion_tokens,
        "latency_ms": answer.latency_ms,
        "log_id": answer.log_id,
    }


@router.post("/api/ask")
def api_ask(
    body: AskRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> JSONResponse:
    policy = settings_store.effective_policy(session, chat.current_policy())
    try:
        answer = chat.answer(session, user, body.question, body.model or None, policy=policy)
    except chat.ChatError as exc:
        return JSONResponse(
            {"detail": exc.message, "status": exc.status, "log_id": exc.log_id},
            status_code=http_status(exc),
        )
    return JSONResponse(answer_json(answer, policy))


def _render(
    request: Request,
    user: User,
    policy: Policy,
    *,
    question: str = "",
    model: str = "",
    answer: chat.Answer | None = None,
    error: str | None = None,
    code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "ask.html",
        {
            "user": user,
            "models": [m.name for m in policy.models],
            "question": question,
            "model": model,
            "answer": answer_json(answer, policy) if answer else None,
            "error": error,
        },
        status_code=code,
    )


@router.get("/ask", response_class=HTMLResponse)
def ask_page(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> HTMLResponse:
    return _render(request, user, settings_store.effective_policy(session, chat.current_policy()))


@router.post("/ask", response_class=HTMLResponse)
def ask_submit(
    request: Request,
    question: str = Form(""),
    model: str = Form(""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> HTMLResponse:
    policy = settings_store.effective_policy(session, chat.current_policy())
    try:
        answer = chat.answer(session, user, question, model or None, policy=policy)
    except chat.ChatError as exc:
        return _render(
            request,
            user,
            policy,
            question=question,
            model=model,
            error=f"{exc.message} (log #{exc.log_id})" if exc.log_id else exc.message,
            code=http_status(exc),
        )
    return _render(request, user, policy, question=question, model=model, answer=answer)
