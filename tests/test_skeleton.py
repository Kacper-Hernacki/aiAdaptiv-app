from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest
from fastapi import Depends
from sqlalchemy import inspect, text
from typer.testing import CliRunner

from aiadaptiv.config import Policy, PolicyError, get_settings, load_policy
from aiadaptiv.db import get_session
from aiadaptiv.deps import get_current_user, require_admin
from aiadaptiv.embeddings import EMBEDDING_DIM, embed, hash_embed
from aiadaptiv.models import User

ROOT = Path(__file__).resolve().parent.parent


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_settings_from_env():
    settings = get_settings()
    assert settings.embedding_backend == "hash"
    assert settings.auth_mode == "dev"
    assert settings.policy_file == ROOT / "aiadaptiv.example.yaml"


def test_example_policy_loads():
    policy = get_settings().policy
    assert policy.levels == ["public", "internal", "confidential", "restricted"]
    assert policy.default_clearance == 1
    assert policy.admins == ["admin@example.com"]
    assert policy.users == {"admin@example.com": 3, "ceo@example.com": 3}
    assert policy.domains == {"example.com": 1}
    assert [m.name for m in policy.models] == ["local", "gpt-4o-mini"]
    local, external = policy.models
    assert (local.external, local.max_level, local.api_base) == (False, 3, "http://ollama:11434")
    assert local.input_cost_per_1k == 0
    assert (external.external, external.max_level) == (True, 1)
    assert external.input_cost_per_1k is None
    assert policy.budgets.per_user_monthly_usd == 5.0
    assert policy.budgets.global_monthly_usd == 100.0
    assert policy.redaction.enabled_for_external is True
    assert "IBAN_CODE" in policy.redaction.entities
    assert policy.level_value("confidential") == 2
    assert policy.level_value(3) == 3
    assert policy.level_name(0) == "public"
    assert policy.model("local") is local


def test_policy_rejects_unknown_level(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("default_clearance: secret\n")
    with pytest.raises((PolicyError, ValueError)):
        load_policy(bad)
    with pytest.raises(PolicyError):
        Policy().level_value("top-secret")


def test_hash_embedding_is_deterministic_and_384_dim():
    a1, a2, b = embed(["The quarterly budget", "The quarterly budget", "salary bands"])
    assert len(a1) == EMBEDDING_DIM == 384
    assert a1 == a2
    assert a1 != b
    assert math.isclose(math.sqrt(sum(x * x for x in a1)), 1.0, rel_tol=1e-9)
    assert len(hash_embed("")) == 384


def test_hash_embedding_prefers_shared_words():
    def cos(x, y):
        return sum(p * q for p, q in zip(x, y, strict=True))

    query, near, far = embed(
        ["office wifi password", "the wifi password for the office", "holiday rota"]
    )
    assert cos(query, near) > cos(query, far)


def test_hash_backend_does_not_load_fastembed():
    embed(["anything"])
    assert "fastembed" not in sys.modules


def test_cli_lists_initdb():
    from aiadaptiv.cli import app

    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "initdb" in result.output


def test_current_user_requires_session(app, client):
    @app.get("/_me")
    def me(user: User = Depends(get_current_user)):
        return {"id": user.id}

    assert client.get("/_me").status_code == 401


def test_require_admin_with_override(app, client, login_as):
    @app.get("/_admin")
    def admin_only(user: User = Depends(require_admin)):
        return {"email": user.email}

    login_as(User(id=1, email="a@example.com", provider="dev", clearance=1, is_admin=False))
    assert client.get("/_admin").status_code == 403
    login_as(User(id=2, email="b@example.com", provider="dev", clearance=3, is_admin=True))
    assert client.get("/_admin").json() == {"email": "b@example.com"}


# ---- needs Postgres (skipped when AIADAPTIV_TEST_DATABASE_URL is unreachable) ----


def test_init_db_creates_schema(db_engine):
    tables = set(inspect(db_engine).get_table_names())
    assert {"users", "documents", "chunks", "request_log"} <= tables
    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar() == 1
        )


def test_make_user_and_session_override(db, make_user, client, app):
    user = make_user(clearance="confidential", is_admin=True)
    assert user.id is not None and user.clearance == 2

    @app.get("/_count")
    def count(session=Depends(get_session)):
        return {"n": session.query(User).count()}

    assert client.get("/_count").json() == {"n": 1}
