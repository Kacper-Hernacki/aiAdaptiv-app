"""Shared test fixtures.

- `app` / `client`: the FastAPI app and a TestClient. They need no database;
  when the test also uses `db` (directly or via `make_user`), the app's
  `get_session` is overridden to use that same session.
- `db_engine` (session scope): a fresh, uniquely named Postgres database
  (`aiadaptiv_test_<random>`) created on the server from
  AIADAPTIV_TEST_DATABASE_URL, with `init_db` applied, dropped at the end. It is
  also installed as the global engine (`aiadaptiv.db.set_engine`). If Postgres
  is unreachable every test using it is skipped. `docker compose up -d db`
  provides one on port 5433.
- `db`: a Session per test inside an outer transaction rolled back after the
  test; code under test may call `commit()` (it commits a savepoint).
- `make_user(clearance=..., email=..., is_admin=..., name=..., provider=...)`.
- `login_as(user)`: makes `get_current_user` return `user` for the app.

Tests always run with the `hash` embedding backend and the example policy.

Settings saved in the app (`aiadaptiv.settings_store`, step 14): for tests
that use `app` without `db`, the store reads as empty (its one read function
is replaced), so routes see the YAML policy and the environment and never
touch a database. The setup-code startup check is off (`setup_announce`).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parent.parent

os.environ["AIADAPTIV_EMBEDDING_BACKEND"] = "hash"
os.environ["AIADAPTIV_AUTH_MODE"] = "dev"
os.environ["AIADAPTIV_SECRET_KEY"] = "test-secret-key"
os.environ["AIADAPTIV_POLICY_FILE"] = str(ROOT / "aiadaptiv.example.yaml")
os.environ["AIADAPTIV_SETUP_ANNOUNCE"] = "false"

from aiadaptiv import db as kbdb  # noqa: E402
from aiadaptiv.config import get_settings  # noqa: E402
from aiadaptiv.models import User  # noqa: E402

get_settings.cache_clear()

DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://aiadaptiv:aiadaptiv@localhost:5433/postgres"


def _admin_url() -> str:
    return os.environ.get("AIADAPTIV_TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    admin_url = make_url(_admin_url())
    admin = create_engine(
        admin_url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 2}
    )
    try:
        with admin.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:  # unreachable / refused / auth failed
        admin.dispose()
        pytest.skip(
            f"Postgres unreachable at {admin_url.render_as_string()}: {exc.__class__.__name__}"
        )

    name = f"aiadaptiv_test_{uuid.uuid4().hex[:12]}"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(admin_url.set(database=name), pool_pre_ping=True)
    previous = kbdb._engine
    try:
        kbdb.init_db(engine)
        kbdb.set_engine(engine)
        yield engine
    finally:
        kbdb.set_engine(previous)
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def db(db_engine: Engine) -> Iterator[Session]:
    connection = db_engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def app(request: pytest.FixtureRequest) -> Iterator[FastAPI]:
    get_settings.cache_clear()
    from aiadaptiv.app import create_app

    application = create_app()
    if "db" in request.fixturenames:
        session: Session = request.getfixturevalue("db")

        def _session() -> Iterator[Session]:
            yield session

        application.dependency_overrides[kbdb.get_session] = _session
    else:
        from aiadaptiv import settings_store

        monkeypatch: pytest.MonkeyPatch = request.getfixturevalue("monkeypatch")
        monkeypatch.setattr(settings_store, "_rows", lambda _session, _keys: {})
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    policy = get_settings().policy

    def _make_user(
        clearance: int | str = "internal",
        *,
        email: str | None = None,
        is_admin: bool = False,
        name: str | None = None,
        provider: str = "dev",
    ) -> User:
        user = User(
            email=email or f"user-{uuid.uuid4().hex[:8]}@example.com",
            name=name,
            provider=provider,
            clearance=policy.level_value(clearance),
            is_admin=is_admin,
        )
        db.add(user)
        db.flush()
        return user

    return _make_user


@pytest.fixture
def login_as(app: FastAPI) -> Callable[[User], User]:
    from aiadaptiv.deps import get_current_user

    def _login_as(user: User) -> User:
        app.dependency_overrides[get_current_user] = lambda: user
        return user

    return _login_as
