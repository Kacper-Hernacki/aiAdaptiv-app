"""FastAPI application factory.

Run with: uvicorn aiadaptiv.app:create_app --factory
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from aiadaptiv import __version__
from aiadaptiv.config import Settings, get_settings
from aiadaptiv.routes import api, auth, chat, demo, documents, settings_admin, setup


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if settings.setup_announce:
            # While setup is pending: log the one-time setup code (step 14).
            from starlette.concurrency import run_in_threadpool

            from aiadaptiv.settings_store import announce_setup_code

            await run_in_threadpool(announce_setup_code, settings)
        yield

    app = FastAPI(title="aiAdaptiv app", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="aiadaptiv_session",
        same_site="lax",
        https_only=settings.cookie_secure,
    )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/ask")

    app.include_router(auth.router)
    app.include_router(documents.router)
    app.include_router(chat.router)
    app.include_router(api.router)
    app.include_router(demo.router)
    app.include_router(setup.router)
    app.include_router(settings_admin.router)
    return app
