"""Monthly budgets. Pure tests stub `month_spend`; the DB tests (marked `db`)
skip when Postgres is unreachable."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from aiadaptiv import budget
from aiadaptiv.config import Policy
from aiadaptiv.models import RequestLog

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _policy(user: float = 5.0, global_: float = 100.0) -> Policy:
    return Policy.model_validate(
        {"budgets": {"per_user_monthly_usd": user, "global_monthly_usd": global_}}
    )


# ---- pure ------------------------------------------------------------------
def test_month_bounds():
    assert budget.month_bounds(NOW) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    start, end = budget.month_bounds(datetime(2026, 2, 28, 23, 59, tzinfo=UTC))
    assert (start.month, end.month) == (2, 3)


def test_month_bounds_converts_to_utc():
    # 00:30 on 1 Jan in UTC+2 is still December in UTC.
    local = datetime(2027, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    assert budget.month_bounds(local)[0] == datetime(2026, 12, 1, tzinfo=UTC)


def _stub_spend(monkeypatch, per_user: dict[int | None, str]):
    calls = []

    def fake(session, user_id=None, *, now=None):
        calls.append(user_id)
        return Decimal(per_user.get(user_id, "0"))

    monkeypatch.setattr(budget, "month_spend", fake)
    return calls


def test_check_passes_under_limits(monkeypatch):
    calls = _stub_spend(monkeypatch, {7: "4.99", None: "99.99"})
    budget.check(None, SimpleNamespace(id=7), _policy())
    assert calls == [7, None]


def test_check_user_limit_reached(monkeypatch):
    _stub_spend(monkeypatch, {7: "5.00", None: "5.00"})
    with pytest.raises(budget.BudgetExceeded) as exc:
        budget.check(None, SimpleNamespace(id=7), _policy())
    assert exc.value.scope == "user"
    assert exc.value.spent == Decimal("5.00")
    assert exc.value.limit == Decimal("5.0")
    assert "user" in str(exc.value)


def test_check_global_limit_reached(monkeypatch):
    _stub_spend(monkeypatch, {7: "0.10", None: "100.00"})
    with pytest.raises(budget.BudgetExceeded) as exc:
        budget.check(None, SimpleNamespace(id=7), _policy())
    assert exc.value.scope == "global"
    assert exc.value.limit == Decimal("100.0")


def test_zero_limit_blocks(monkeypatch):
    _stub_spend(monkeypatch, {})
    with pytest.raises(budget.BudgetExceeded):
        budget.check(None, SimpleNamespace(id=1), _policy(user=0))


# ---- database ----------------------------------------------------------------
def _log(db, user, cost: str, ts: datetime) -> None:
    db.add(
        RequestLog(
            user_id=user.id if user else None,
            question_redacted="q",
            model="local",
            cost_usd=Decimal(cost),
            status="ok",
            ts=ts,
        )
    )
    db.flush()


@pytest.mark.db
def test_month_spend_sums_current_month_only(db, make_user):
    alice, bob = make_user(), make_user()
    _log(db, alice, "1.25", NOW - timedelta(days=1))
    _log(db, alice, "0.75", datetime(2026, 12, 1, tzinfo=UTC))  # first instant counts
    _log(db, alice, "9.00", datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC))  # last month
    _log(db, alice, "8.00", datetime(2027, 1, 1, tzinfo=UTC))  # next month
    _log(db, bob, "3.00", NOW)
    _log(db, None, "0.50", NOW)  # deleted user still counts globally

    assert budget.month_spend(db, alice.id, now=NOW) == Decimal("2.00")
    assert budget.month_spend(db, bob.id, now=NOW) == Decimal("3.00")
    assert budget.month_spend(db, None, now=NOW) == Decimal("5.50")


@pytest.mark.db
def test_month_spend_empty_is_zero(db, make_user):
    user = make_user()
    assert budget.month_spend(db, user.id, now=NOW) == Decimal("0")


@pytest.mark.db
def test_check_user_limit_db(db, make_user):
    user = make_user()
    _log(db, user, "4.00", NOW)
    budget.check(db, user, _policy(user=5), now=NOW)
    _log(db, user, "1.00", NOW)
    with pytest.raises(budget.BudgetExceeded) as exc:
        budget.check(db, user, _policy(user=5), now=NOW)
    assert exc.value.scope == "user"
    assert exc.value.spent == Decimal("5.00")


@pytest.mark.db
def test_check_global_limit_db(db, make_user):
    spender, other = make_user(), make_user()
    _log(db, spender, "10.00", NOW)
    with pytest.raises(budget.BudgetExceeded) as exc:
        budget.check(db, other, _policy(user=100, global_=10), now=NOW)
    assert exc.value.scope == "global"


@pytest.mark.db
def test_previous_month_not_counted_db(db, make_user):
    user = make_user()
    _log(db, user, "50.00", datetime(2026, 11, 15, tzinfo=UTC))
    budget.check(db, user, _policy(user=5, global_=10), now=NOW)  # no raise
