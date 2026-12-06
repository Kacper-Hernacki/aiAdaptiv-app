"""JSON endpoints a separate frontend (web/, desktop/) needs to draw its UI.

- GET /api/me      the signed-in user, their clearance and the sign-in options
- GET /api/levels  every level name, and the ones this user may upload at
- GET /api/models  the models the user may pick on the ask page

All three need a signed-in user (401 JSON otherwise, like every `/api/*`
route). They only describe; every access rule is still enforced where the
data is read or written (documents, retrieval, model routing), so nothing
here can widen what a user sees. See docs/api.md.

The policy is the effective one (`settings_store.effective_policy`: the YAML
file with the settings saved in the app on top), like everywhere else.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from aiadaptiv import chat, settings_store
from aiadaptiv.config import Policy, PolicyError, Settings, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.deps import get_current_user
from aiadaptiv.models import User
from aiadaptiv.routes.auth import provider_list

router = APIRouter(tags=["api"])


def _app_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def _level_name(policy: Policy, level: int) -> str:
    try:
        return policy.level_name(level)
    except PolicyError:
        return str(level)


def upload_levels(policy: Policy, user: User) -> list[str]:
    """Levels the user may upload at: admins only, up to their own clearance.

    The same rule the upload routes enforce (`routes.documents._upload`).
    """
    if not user.is_admin:
        return []
    return [name for i, name in enumerate(policy.levels) if i <= user.clearance]


@router.get("/api/me")
def api_me(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    settings = settings_store.effective_settings(session, _app_settings(request))
    policy = settings_store.effective_policy(session, settings.policy)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "provider": user.provider,
        "clearance": user.clearance,
        "clearance_name": _level_name(policy, user.clearance),
        "is_admin": bool(user.is_admin),
        "auth_mode": settings.auth_mode,
        "providers": provider_list(settings),
        "dev_login": settings.auth_mode == "dev",
    }


@router.get("/api/levels")
def api_levels(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    policy = settings_store.effective_policy(session, _app_settings(request).policy)
    return {
        "levels": list(policy.levels),
        "upload_levels": upload_levels(policy, user),
    }


@router.get("/api/models")
def api_models(
    _user: User = Depends(get_current_user), session: Session = Depends(get_session)
) -> list[dict[str, Any]]:
    """Every approved model, in policy order (the first is the default).

    Any of them may be requested: `chat.answer` falls back to an allowed model
    when the requested one may not see the retrieved documents. Connection
    details (litellm model id, api_base) are not exposed.
    """
    policy = settings_store.effective_policy(session, chat.current_policy())
    return [
        {
            "name": m.name,
            "external": m.external,
            "max_level": m.max_level,
            "max_level_name": _level_name(policy, m.max_level),
            "default": i == 0,
        }
        for i, m in enumerate(policy.models)
    ]
