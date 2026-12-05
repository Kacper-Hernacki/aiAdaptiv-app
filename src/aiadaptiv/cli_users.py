"""`aiadaptiv users list` and `aiadaptiv users set-level EMAIL LEVEL`.

Users are created at first sign-in; these commands only inspect and change
existing ones. See `aiadaptiv.users` for how clearance is decided.
"""

from __future__ import annotations

import typer
from sqlalchemy import select

from aiadaptiv.config import PolicyError, get_settings
from aiadaptiv.db import session_scope
from aiadaptiv.models import User
from aiadaptiv.users import set_clearance

users_app = typer.Typer(help="Manage users and their clearance.", no_args_is_help=True)


def _level_label(policy, value: int) -> str:
    try:
        return f"{policy.level_name(value)} ({value})"
    except PolicyError:
        return f"? ({value})"


@users_app.command("list")
def list_users() -> None:
    """List users with their clearance, admin flag and provider."""
    policy = get_settings().policy
    with session_scope() as session:
        users = session.scalars(select(User).order_by(User.email)).all()
        if not users:
            typer.echo("no users yet (users are created at first sign-in)")
            return
        rows = [
            (
                u.email,
                _level_label(policy, u.clearance),
                "admin" if u.is_admin else "",
                u.provider,
                u.name or "",
            )
            for u in users
        ]
    headers = ("EMAIL", "CLEARANCE", "ADMIN", "PROVIDER", "NAME")
    widths = [max(len(str(r[i])) for r in [headers, *rows]) for i in range(len(headers))]
    for row in [headers, *rows]:
        typer.echo("  ".join(str(c).ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())


@users_app.command("set-level")
def set_level(
    email: str = typer.Argument(..., help="The user's email."),
    level: str = typer.Argument(..., help="Level name (e.g. confidential) or number."),
) -> None:
    """Set a user's clearance. Kept across later sign-ins."""
    policy = get_settings().policy
    try:
        value = policy.level_value(level)
    except PolicyError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    try:
        with session_scope() as session:
            user = set_clearance(session, email, value, policy)
            label = f"{user.email}: clearance {_level_label(policy, user.clearance)}"
    except (LookupError, PermissionError) as exc:
        typer.echo(f"error: {exc.args[0]}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(label)


def register(app: typer.Typer) -> None:
    app.add_typer(users_app, name="users")
