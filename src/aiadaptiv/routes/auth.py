"""Login and logout.

- GET  /login                     page listing the configured providers
- GET  /login/{provider}          redirect to Microsoft or Google
- GET  /auth/{provider}/callback  finish the OIDC flow, sign the user in
- GET|POST /login/dev             email-only login; 404 unless auth_mode == "dev"
- GET|POST /logout                clear the session
- GET  /api/auth/providers        JSON: auth mode and sign-in options (no login needed)

`next`. `/login`, `/login/dev` (GET query or POST form field) and
`/login/{provider}` take an optional `next`: where to go after signing in.
`/login/{provider}` keeps it in the session (`login_next`) through the OIDC
round trip; the callback reads it back. It is used only if
`aiadaptiv.auth.safe_next` accepts it (a same-origin relative path), else "/".

Signing in stores `request.session["user_id"]` (read by
`aiadaptiv.deps.get_current_user`). The session is cleared first, so no state
from before the login survives it.

The Authlib registry is built once per app from `app.state.settings` and kept
on `app.state.oauth`; tests may put their own there (see tests/test_auth.py).
The callback URL (`callback_url`) is `settings.public_url` + the route path
when `AIADAPTIV_PUBLIC_URL` is set; otherwise it is built from the incoming
request (behind a TLS proxy run uvicorn with `--proxy-headers` so it says
https). Every other redirect the backend sends is a relative path, which the
browser resolves against the origin it is on, so it needs no public URL.
"""

from __future__ import annotations

import logging
from typing import Any

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from aiadaptiv.auth import (
    PROVIDER_LABELS,
    AuthError,
    Identity,
    build_oauth,
    claims_options,
    clean_email,
    configured_providers,
    identity_from_claims,
    safe_next,
)
from aiadaptiv.config import Settings, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.models import User
from aiadaptiv.routes import templates
from aiadaptiv.users import get_or_create_user

log = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

AFTER_LOGIN = "/"
NEXT_SESSION_KEY = "login_next"


def _settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def get_oauth(request: Request) -> OAuth:
    oauth = getattr(request.app.state, "oauth", None)
    if oauth is None:
        oauth = build_oauth(_settings(request))
        request.app.state.oauth = oauth
    return oauth


def provider_list(settings: Settings) -> list[dict[str, str]]:
    return [
        {"name": p, "label": PROVIDER_LABELS[p], "login_url": f"/login/{p}"}
        for p in configured_providers(settings)
    ]


def callback_url(request: Request, provider: str) -> str:
    """Absolute OIDC redirect URI for `provider`.

    Authlib keeps it in the session state and sends the same value with the
    token request in the callback.
    """
    public_url = _settings(request).public_url
    if public_url:
        return public_url + request.app.url_path_for("auth_callback", provider=provider)
    return str(request.url_for("auth_callback", provider=provider))


def _login_page(
    request: Request,
    error: str | None = None,
    status_code: int = 200,
    next_url: str = AFTER_LOGIN,
) -> Response:
    settings = _settings(request)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "providers": provider_list(settings),
            "dev_mode": settings.auth_mode == "dev",
            "error": error,
            # Only ever a safe path; "/" is the default and needs no parameter.
            "next": next_url if next_url != AFTER_LOGIN else None,
        },
        status_code=status_code,
    )


def _sign_in(request: Request, session: Session, identity: Identity) -> User:
    user = get_or_create_user(
        session, identity.email, identity.name, identity.provider, _settings(request).policy
    )
    session.commit()
    request.session.clear()
    request.session["user_id"] = user.id
    return user


def _require_provider(request: Request, provider: str) -> None:
    if provider not in configured_providers(_settings(request)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown sign-in provider")


def _require_dev_mode(request: Request) -> None:
    if _settings(request).auth_mode != "dev":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


@router.get("/api/auth/providers")
def api_auth_providers(request: Request) -> dict[str, Any]:
    """What the sign-in page needs; public (the HTML login page shows the same)."""
    settings = _settings(request)
    return {
        "auth_mode": settings.auth_mode,
        "providers": provider_list(settings),
        "dev_login": settings.auth_mode == "dev",
    }


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None) -> Response:
    return _login_page(request, next_url=safe_next(next, AFTER_LOGIN))


# Declared before /login/{provider} so "dev" is never taken for a provider name.
@router.get("/login/dev", response_class=HTMLResponse)
def dev_login_form(request: Request, next: str | None = None) -> Response:
    _require_dev_mode(request)
    return _login_page(request, next_url=safe_next(next, AFTER_LOGIN))


@router.post("/login/dev")
def dev_login(
    request: Request,
    email: str = Form(...),
    name: str | None = Form(None),
    next_form: str | None = Form(None, alias="next"),
    session: Session = Depends(get_session),
) -> Response:
    _require_dev_mode(request)
    next_url = safe_next(next_form or request.query_params.get("next"), AFTER_LOGIN)
    try:
        identity = Identity(clean_email(email), (name or "").strip() or None, "dev")
    except AuthError:
        return _login_page(
            request, "Enter a valid email address.", status.HTTP_400_BAD_REQUEST, next_url
        )
    _sign_in(request, session, identity)
    return RedirectResponse(next_url, status.HTTP_303_SEE_OTHER)


@router.get("/login/{provider}")
async def login_start(request: Request, provider: str, next: str | None = None) -> Response:
    _require_provider(request, provider)
    # Stored already validated; replaced (or dropped) on every new attempt.
    next_url = safe_next(next, AFTER_LOGIN)
    if next_url != AFTER_LOGIN:
        request.session[NEXT_SESSION_KEY] = next_url
    else:
        request.session.pop(NEXT_SESSION_KEY, None)
    client = get_oauth(request).create_client(provider)
    return await client.authorize_redirect(request, callback_url(request, provider))


@router.get("/auth/{provider}/callback", name="auth_callback")
async def auth_callback(
    request: Request, provider: str, session: Session = Depends(get_session)
) -> Response:
    _require_provider(request, provider)
    # Validated again on the way out, in case the session was set elsewhere.
    next_url = safe_next(request.session.pop(NEXT_SESSION_KEY, None), AFTER_LOGIN)
    client = get_oauth(request).create_client(provider)
    try:
        token = await client.authorize_access_token(
            request, claims_options=claims_options(_settings(request), provider)
        )
        claims = token.get("userinfo")
        if not claims:
            # No validated ID token (or no nonce in our state): never trust an
            # unsigned userinfo answer for identity.
            raise AuthError("the provider did not return a valid ID token")
        identity = identity_from_claims(provider, dict(claims))
    except AuthError as exc:
        log.info("%s sign-in refused: %s", provider, exc)
        return _login_page(request, f"Sign-in failed: {exc}", status.HTTP_400_BAD_REQUEST, next_url)
    except OAuthError as exc:
        log.info("%s sign-in failed: %s", provider, exc)
        detail = exc.description or exc.error or "authorization failed"
        return _login_page(
            request, f"Sign-in failed: {detail}", status.HTTP_400_BAD_REQUEST, next_url
        )
    except Exception as exc:  # invalid token signature/claims (joserfc errors), etc.
        log.warning("%s sign-in failed", provider, exc_info=True)
        name = exc.__class__.__name__
        return _login_page(
            request, f"Sign-in failed ({name}).", status.HTTP_400_BAD_REQUEST, next_url
        )
    await run_in_threadpool(_sign_in, request, session, identity)
    return RedirectResponse(next_url, status.HTTP_303_SEE_OTHER)


@router.api_route("/logout", methods=["GET", "POST"])
def logout(request: Request) -> Response:
    request.session.clear()
    return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
