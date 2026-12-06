"""First-run setup: the holder of the setup code becomes the first admin.

- GET  /api/setup/status  `{"needs_setup": true}` while setup is pending;
                          410 `{"needs_setup": false}` once it is done.
- POST /api/setup         `{"code", "admin_email"}`: claim setup (no sign-in
                          needed). 201 and the browser is signed in as the new
                          admin; the rest of the wizard uses the admin
                          settings API (`routes.settings_admin`).
- anything else under /api/setup/: 404 while pending, 410 once done.

Nobody becomes admin by signing in first: only the code does that. The code
is `AIADAPTIV_SETUP_TOKEN`, or one the app generated at startup (only its
hash is stored, the code is logged once). It is compared as SHA-256 hashes
with `hmac.compare_digest`; the claim is one transaction whose insert of the
`setup.completed` row cannot succeed twice (`settings_store.claim_setup`).

Errors: 403 wrong code, 410 already done, 422 not an email address, 429 too
many wrong codes in a minute (per process), 503 no code available.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from aiadaptiv import settings_store
from aiadaptiv.auth import AuthError
from aiadaptiv.config import Settings, get_settings
from aiadaptiv.db import get_session

log = logging.getLogger(__name__)

router = APIRouter(tags=["setup"])

GONE = "setup is already complete"
MAX_FAILURES = 10
FAILURE_WINDOW_S = 60.0

_failures: deque[float] = deque()
_failures_lock = threading.Lock()


def _settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def _too_many_failures(now: float) -> bool:
    with _failures_lock:
        while _failures and now - _failures[0] > FAILURE_WINDOW_S:
            _failures.popleft()
        return len(_failures) >= MAX_FAILURES


def _record_failure(now: float) -> None:
    with _failures_lock:
        _failures.append(now)


def reset_failures() -> None:
    """Forget failed attempts (tests)."""
    with _failures_lock:
        _failures.clear()


class SetupRequest(BaseModel):
    code: str = ""
    admin_email: str = ""


def _error(code: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=code)


@router.get("/api/setup/status")
def setup_status(session: Session = Depends(get_session)) -> JSONResponse:
    """Only whether setup is pending; nothing else about the installation."""
    if settings_store.setup_completed(session):
        return JSONResponse({"needs_setup": False}, status_code=status.HTTP_410_GONE)
    return JSONResponse({"needs_setup": True})


@router.post("/api/setup", status_code=status.HTTP_201_CREATED, response_model=None)
def setup_claim(
    body: SetupRequest, request: Request, session: Session = Depends(get_session)
) -> JSONResponse | dict[str, Any]:
    now = time.monotonic()
    if settings_store.setup_completed(session):
        return _error(status.HTTP_410_GONE, GONE)
    if _too_many_failures(now):
        return _error(status.HTTP_429_TOO_MANY_REQUESTS, "too many wrong codes; wait a minute")
    try:
        user = settings_store.claim_setup(session, _settings(request), body.code, body.admin_email)
    except settings_store.SetupAlreadyDone:
        session.rollback()
        return _error(status.HTTP_410_GONE, GONE)
    except settings_store.WrongSetupCode:
        session.rollback()
        _record_failure(now)
        log.warning("setup refused: wrong setup code")
        return _error(status.HTTP_403_FORBIDDEN, "wrong setup code")
    except settings_store.NoSetupCode as exc:
        session.rollback()
        return _error(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    except AuthError:
        session.rollback()
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "enter a valid email address")
    request.session.clear()
    request.session["user_id"] = user.id
    return {"admin_email": user.email, "user_id": user.id}


@router.api_route(
    "/api/setup/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], response_model=None
)
def setup_other(rest: str, session: Session = Depends(get_session)) -> JSONResponse:
    if settings_store.setup_completed(session):
        return _error(status.HTTP_410_GONE, GONE)
    return _error(status.HTTP_404_NOT_FOUND, "Not Found")
