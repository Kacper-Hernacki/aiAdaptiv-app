"""`aiadaptiv sync ROOT [--every SECONDS] [--dry-run]`: sync a folder (see aiadaptiv.sync)."""

from __future__ import annotations

import time
from pathlib import Path

import typer


def sync_command(
    root: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="Folder or mounted network share to sync.",
    ),
    every: int = typer.Option(
        0,
        "--every",
        min=0,
        help="Keep running and sync again every N seconds (0 = sync once and exit).",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would change without writing anything."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="List every file."),
) -> None:
    """Add, update and remove documents so they match the files under ROOT.

    Levels come from `folders:` in the policy; files no rule covers get the
    highest level.
    """
    from aiadaptiv import db as kbdb
    from aiadaptiv.config import get_settings
    from aiadaptiv.sync import sync_folder

    policy = get_settings().policy
    if not policy.folders:
        typer.echo(
            "warning: the policy has no `folders:` rules, so every file gets the highest "
            f"level ({policy.level_name(policy.max_level)})",
            err=True,
        )
    kbdb.init_db()
    while True:
        try:
            with kbdb.session_scope() as session:
                result = sync_folder(session, root, policy, dry_run=dry_run)
                if dry_run:
                    session.rollback()
        except Exception as exc:  # keep a --every loop alive across transient errors
            typer.echo(f"error: sync failed: {exc}", err=True)
            if not every:
                raise typer.Exit(1) from exc
        else:
            prefix = "dry run: " if dry_run else ""
            typer.echo(f"{prefix}{root}: {result.summary()}")
            if verbose:
                for label, items in (
                    ("added", result.added),
                    ("updated", result.updated),
                    ("level changed", result.relabelled),
                    ("removed", result.removed),
                ):
                    for item in items:
                        typer.echo(f"  {label}: {item}")
            for relative, error in result.failed:
                typer.echo(f"  failed: {relative}: {error}", err=True)
            if result.failed and not every:
                raise typer.Exit(1)
        if not every:
            return
        time.sleep(every)


def register(app: typer.Typer) -> None:
    app.command("sync")(sync_command)
