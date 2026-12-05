"""Login and logout.

- GET  /login                     page listing the configured providers
- GET  /login/{provider}          redirect to Microsoft or Google
- GET  /auth/{provider}/callback  finish the OIDC flow, sign the user in
- GET|POST /login/dev             email-only login; 404 unless auth_mode == "dev"
- GET|POST /logout                clear the session

Signing in stores `request.session["user_id"]` (read by
`aiadaptiv.deps.get_current_user`). The session is cleared first, so no state
from before the login survives it.

The Authlib registry is built once per app from `app.state.settings` and kept
on `app.state.oauth`; tests may put their own there (see tests/test_auth.py).
The callback URL is built from the incoming request, so behind a TLS proxy run
uvicorn with `--proxy-headers` so it says https.
"""

from __future__ import annotations

import logging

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
)
from aiadaptiv.config import Settings, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.models import User
from aiadaptiv.routes import templates
from aiadaptiv.users import get_or_create_user

log = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

AFTER_LOGIN = "/"


def _settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def get_oauth(request: Request) -> OAuth:
    oauth = getattr(request.app.state, "oauth", None)
    if oauth is None:
        oauth = build_oauth(_settings(request))
        request.app.state.oauth = oauth
    return oauth


def _login_page(request: Request, error: str | None = None, status_code: int = 200) -> Response:
    settings = _settings(request)
    providers = [{"name": p, "label": PROVIDER_LABELS[p]} for p in configured_providers(settings)]
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "providers": providers,
            "dev_mode": settings.auth_mode == "dev",
            "error": error,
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


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> Response:
    return _login_page(request)


# Declared before /login/{provider} so "dev" is never taken for a provider name.
@router.get("/login/dev", response_class=HTMLResponse)
def dev_login_form(request: Request) -> Response:
    _require_dev_mode(request)
    return _login_page(request)


@router.post("/login/dev")
def dev_login(
    request: Request,
    email: str = Form(...),
    name: str | None = Form(None),
    session: Session = Depends(get_session),
) -> Response:
    _require_dev_mode(request)
    try:
        identity = Identity(clean_email(email), (name or "").strip() or None, "dev")
    except AuthError:
        return _login_page(request, "Enter a valid email address.", status.HTTP_400_BAD_REQUEST)
    _sign_in(request, session, identity)
    return RedirectResponse(AFTER_LOGIN, status.HTTP_303_SEE_OTHER)


@router.get("/login/{provider}")
async def login_start(request: Request, provider: str) -> Response:
    _require_provider(request, provider)
    client = get_oauth(request).create_client(provider)
    redirect_uri = request.url_for("auth_callback", provider=provider)
    return await client.authorize_redirect(request, str(redirect_uri))


@router.get("/auth/{provider}/callback", name="auth_callback")
async def auth_callback(
    request: Request, provider: str, session: Session = Depends(get_session)
) -> Response:
    _require_provider(request, provider)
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
        return _login_page(request, f"Sign-in failed: {exc}", status.HTTP_400_BAD_REQUEST)
    except OAuthError as exc:
        log.info("%s sign-in failed: %s", provider, exc)
        detail = exc.description or exc.error or "authorization failed"
        return _login_page(request, f"Sign-in failed: {detail}", status.HTTP_400_BAD_REQUEST)
    except Exception as exc:  # invalid token signature/claims (joserfc errors), etc.
        log.warning("%s sign-in failed", provider, exc_info=True)
        name = exc.__class__.__name__
        return _login_page(request, f"Sign-in failed ({name}).", status.HTTP_400_BAD_REQUEST)
    await run_in_threadpool(_sign_in, request, session, identity)
    return RedirectResponse(AFTER_LOGIN, status.HTTP_303_SEE_OTHER)


@router.api_route("/logout", methods=["GET", "POST"])
def logout(request: Request) -> Response:
    request.session.clear()
    return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
