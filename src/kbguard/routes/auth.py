"""Login and logout. Stub: step 2 fills this in.

Planned routes: GET /login, GET /login/{provider}, GET /auth/{provider}/callback,
GET|POST /login/dev (only when auth_mode == "dev"), GET /logout.
"""

from fastapi import APIRouter

router = APIRouter(tags=["auth"])
