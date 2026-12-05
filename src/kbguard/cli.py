"""`kbguard` command line (Typer).

Later steps add commands in their own module, which defines
`register(app: typer.Typer) -> None`, and enable it by uncommenting their one
line in EXTENSIONS below. Example module:

    import typer

    users_app = typer.Typer(help="Manage users.")

    @users_app.command("list")
    def list_users() -> None: ...

    def register(app: typer.Typer) -> None:
        app.add_typer(users_app, name="users")

A single top-level command (like `kbguard eval`) registers with
`app.command("eval")(eval_command)` instead.
"""

from __future__ import annotations

import importlib

import typer

app = typer.Typer(help="kbguard: team knowledge base and AI access layer.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """kbguard: team knowledge base and AI access layer."""
    # A callback keeps `kbguard initdb` a subcommand even while it is the only one.


@app.command()
def initdb() -> None:
    """Enable pgvector and create all tables (safe to run repeatedly)."""
    from kbguard.db import init_db

    init_db()
    typer.echo("database ready")


# ---------------------------------------------------------------------------
# Command modules from later steps. One line each; uncomment yours.
# (Kept on separate lines with comments between them so parallel branches
# merge without conflicts.)
EXTENSIONS: list[str] = [
    # step 2 — kbguard users list | set-level
    # "kbguard.cli_users",
    #
    # step 3 — kbguard docs add
    # "kbguard.cli_docs",
    #
    # step 6 — kbguard log tail
    # "kbguard.logbook",
    #
    # step 7 — kbguard eval
    # "kbguard.cli_eval",
]
# ---------------------------------------------------------------------------

for _module in EXTENSIONS:
    importlib.import_module(_module).register(app)


if __name__ == "__main__":
    app()
