"""Monthly cost limits.

Spend is the sum of `RequestLog.cost_usd` whose `ts` falls in the current UTC
calendar month (`[first day 00:00 UTC, first day of next month)`). `check`
raises `BudgetExceeded` once the user's spend has reached
`policy.budgets.per_user_monthly_usd`, or everyone's spend has reached
`policy.budgets.global_monthly_usd` (reached = spent >= limit, so a limit of 0
blocks every request). The user limit is checked first.

`check` is called before the model call, so a single request can take spend
slightly past the limit; the next one is refused.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiadaptiv.config import Policy
from aiadaptiv.models import RequestLog, User

Scope = Literal["user", "global"]


class BudgetExceeded(Exception):
    def __init__(self, scope: Scope, spent: Decimal, limit: Decimal) -> None:
        self.scope = scope
        self.spent = spent
        self.limit = limit
        super().__init__(f"{scope} monthly budget reached: spent ${spent} of ${limit}")


def month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Start (inclusive) and end (exclusive) of the UTC calendar month containing `now`."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def month_spend(
    session: Session, user_id: int | None = None, *, now: datetime | None = None
) -> Decimal:
    """Spend this UTC month for `user_id`, or for all users when None."""
    start, end = month_bounds(now)
    stmt = select(func.coalesce(func.sum(RequestLog.cost_usd), 0)).where(
        RequestLog.ts >= start, RequestLog.ts < end
    )
    if user_id is not None:
        stmt = stmt.where(RequestLog.user_id == user_id)
    return Decimal(str(session.execute(stmt).scalar_one()))


def check(session: Session, user: User, policy: Policy, *, now: datetime | None = None) -> None:
    """Raise `BudgetExceeded` if the user's or the global monthly limit is reached."""
    budgets = policy.budgets
    user_limit = Decimal(str(budgets.per_user_monthly_usd))
    spent = month_spend(session, user.id, now=now)
    if spent >= user_limit:
        raise BudgetExceeded("user", spent, user_limit)
    global_limit = Decimal(str(budgets.global_monthly_usd))
    spent = month_spend(session, None, now=now)
    if spent >= global_limit:
        raise BudgetExceeded("global", spent, global_limit)
