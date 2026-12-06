"""Sample company and in-app leak test (PLAN.md step 9). Admin only.

Routes (JSON; see docs/api.md):
- GET    /api/admin/sample            sample status and suggested questions
- POST   /api/admin/sample            load the sample company (idempotent)
- DELETE /api/admin/sample            remove it
- POST   /api/admin/leak-test         run a leak test (`aiadaptiv.leaktest`)
- GET    /api/admin/leak-test         past runs, newest first
- GET    /api/admin/leak-test/{id}    one run
- GET    /api/admin/leak-test/{id}/report.pdf?lang=en|pl   one-page PDF (step 10)

409 when a leak test is already running, when the sample mode cannot create
its temporary database (never falls back to the live one), or when the
policy has too few levels for the sample company.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from aiadaptiv import chat, demo, leaktest, report_pdf, settings_store
from aiadaptiv.config import Policy, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.deps import require_admin
from aiadaptiv.models import LeakTestRun, User

router = APIRouter(tags=["demo"])

RUN_NOT_FOUND = "leak test run not found"


def _policy(session: Session) -> Policy:
    """The effective policy: the configured one with the app's DB settings on top."""
    return settings_store.effective_policy(session, chat.current_policy())


# ---- sample company ---------------------------------------------------------------
@router.get("/api/admin/sample")
def sample_status(
    session: Session = Depends(get_session), admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return demo.status(session, _policy(session), admin.clearance)


@router.post("/api/admin/sample")
def sample_load(
    session: Session = Depends(get_session), admin: User = Depends(require_admin)
) -> dict[str, Any]:
    policy = _policy(session)
    try:
        demo.check_policy(policy)
    except demo.SampleUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    result = demo.load(session, policy)
    session.commit()
    return {
        "added": result.added,
        "already_loaded": result.already_loaded,
        **demo.status(session, policy, admin.clearance),
    }


@router.delete("/api/admin/sample")
def sample_remove(
    session: Session = Depends(get_session), _admin: User = Depends(require_admin)
) -> dict[str, int]:
    removed = demo.remove(session)
    session.commit()
    return {"removed": removed}


# ---- leak test -----------------------------------------------------------------------
class LeakTestRequest(BaseModel):
    mode: Literal["sample", "my_documents"] = "sample"
    # False: the offline mock model (free, instant). True: the configured models.
    real_model: bool = False


@router.post("/api/admin/leak-test", status_code=status.HTTP_201_CREATED)
def leak_test_run(
    body: LeakTestRequest | None = None,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    body = body or LeakTestRequest()
    offline = not body.real_model
    policy = _policy(session)
    try:
        with leaktest.exclusive():
            if body.mode == leaktest.MODE_SAMPLE:
                result = leaktest.run_sample(policy=policy, offline=offline)
            else:
                result = leaktest.run_my_documents(session, policy=policy, offline=offline)
    except (leaktest.LeakTestBusy, leaktest.LeakTestUnavailable) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    row = leaktest.store(session, result, admin)
    session.commit()
    return row.to_dict()


@router.get("/api/admin/leak-test")
def leak_test_list(
    limit: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_session),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return {
        "running": leaktest.is_running(),
        "runs": [row.to_dict() for row in leaktest.list_runs(session, limit)],
    }


@router.get("/api/admin/leak-test/{run_id}")
def leak_test_get(
    run_id: int,
    session: Session = Depends(get_session),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    row = session.get(LeakTestRun, run_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND)
    return row.to_dict()


@router.get("/api/admin/leak-test/{run_id}/report.pdf")
def leak_test_pdf(
    run_id: int,
    lang: Literal["en", "pl"] = Query("en"),
    org: str | None = Query(None, max_length=100),
    session: Session = Depends(get_session),
    _admin: User = Depends(require_admin),
) -> Response:
    row = session.get(LeakTestRun, run_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND)
    pdf = report_pdf.render(row.to_dict(), lang=lang, org=org, cta_url=get_settings().audit_cta_url)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="aiadaptiv-leak-test-{run_id}-{lang}.pdf"'
        },
    )
