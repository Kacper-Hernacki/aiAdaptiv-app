"""Request dependencies: the signed-in user.

Login (step 2) stores the user's id in `request.session["user_id"]`
(Starlette SessionMiddleware). Tests skip login with
`app.dependency_overrides[get_current_user] = lambda: user` (see the
`login_as` fixture in tests/conftest.py); `require_admin` builds on
`get_current_user`, so the override applies to it too.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from aiadaptiv.db import get_session
from aiadaptiv.models import User


def get_current_user(request: Request, session: Session = Depends(get_session)) -> User:
    user_id = request.session.get("user_id")
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    user = session.get(User, user_id)
    if user is None:
        # Session points at a deleted user: drop it.
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user
