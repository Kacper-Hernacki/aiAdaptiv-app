"""`aiadaptiv` command line (Typer).

Later steps add commands in their own module, which defines
`register(app: typer.Typer) -> None`, and enable it by uncommenting their one
line in EXTENSIONS below. Example module:

    import typer

    users_app = typer.Typer(help="Manage users.")

    @users_app.command("list")
    def list_users() -> None: ...

    def register(app: typer.Typer) -> None:
        app.add_typer(users_app, name="users")

A single top-level command (like `aiadaptiv eval`) registers with
`app.command("eval")(eval_command)` instead.
"""

from __future__ import annotations

import importlib

import typer

app = typer.Typer(
    help="aiAdaptiv app: team knowledge base and AI access layer.", no_args_is_help=True
)


@app.callback()
def main() -> None:
    """aiAdaptiv app: team knowledge base and AI access layer."""
    # A callback keeps `aiadaptiv initdb` a subcommand even while it is the only one.


@app.command()
def initdb() -> None:
    """Enable pgvector and create all tables (safe to run repeatedly)."""
    from aiadaptiv.db import init_db

    init_db()
    typer.echo("database ready")


# ---------------------------------------------------------------------------
# Command modules from later steps. One line each; uncomment yours.
# (Kept on separate lines with comments between them so parallel branches
# merge without conflicts.)
EXTENSIONS: list[str] = [
    # step 2 — aiadaptiv users list | set-level
    "aiadaptiv.cli_users",
    #
    # step 3 — aiadaptiv docs add
    "aiadaptiv.cli_docs",
    #
    # step 6 — aiadaptiv log tail
    "aiadaptiv.logbook",
    #
    # step 7 — aiadaptiv eval
    "aiadaptiv.cli_eval",
    #
    # folder sync — aiadaptiv sync ROOT
    "aiadaptiv.cli_sync",
]
# ---------------------------------------------------------------------------

for _module in EXTENSIONS:
    importlib.import_module(_module).register(app)


if __name__ == "__main__":
    app()
