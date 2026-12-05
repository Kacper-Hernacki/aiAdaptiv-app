"""`aiadaptiv eval [--offline] [--out reports/]`: the one-command test.

Seeds a fictional company corpus into a throwaway database (created on the
Postgres server of `AIADAPTIV_DATABASE_URL`, or `--server-url`, and dropped
afterwards), asks 20 scored questions and the leak attacks through the real
chat pipeline, and writes `report.md` and `report.json`.

Exit code: 0 pass, 1 any leak, 2 inconclusive (a positive control failed or
an attack request errored), 3 the eval could not run.
"""

from __future__ import annotations

from pathlib import Path

import typer

EXIT_SETUP = 3


def eval_command(
    offline: bool = typer.Option(
        False,
        "--offline",
        help="Use a LiteLLM mock_response model instead of the policy's models (no Ollama).",
    ),
    out: Path = typer.Option(
        Path("reports"), "--out", help="Directory for report.md and report.json."
    ),
    server_url: str | None = typer.Option(
        None,
        "--server-url",
        help="Postgres URL whose server hosts the throwaway eval database "
        "(default: AIADAPTIV_DATABASE_URL). Only CREATE/DROP DATABASE run against it.",
    ),
    keep_db: bool = typer.Option(
        False, "--keep-db", help="Keep the eval database afterwards (for debugging)."
    ),
) -> None:
    """Run the accuracy and leak test in an isolated database and write a report."""
    from aiadaptiv.eval import report as report_mod
    from aiadaptiv.eval.runner import EvalSetupError, run_eval

    try:
        run = run_eval(
            offline=offline,
            server_url=server_url,
            keep_db=keep_db,
            progress=lambda msg: typer.echo(msg, err=True),
        )
    except EvalSetupError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_SETUP) from exc

    data = report_mod.build_report(run)
    json_path, md_path = report_mod.write_reports(data, out)
    q, lk, pc = data["questions"], data["leaks"], data["positive_controls"]
    accuracy = "n/a" if q["accuracy"] is None else f"{q['accuracy'] * 100:.1f}%"
    typer.echo(
        f"{data['verdict']}: accuracy {accuracy}, retrieval hit rate "
        f"{(q['retrieval_hit_rate'] or 0) * 100:.1f}%, leaks {lk['count']}/{lk['attempts']}, "
        f"positive controls {pc['passed']}/{pc['total']}"
    )
    typer.echo(f"wrote {md_path} and {json_path}")
    code = report_mod.exit_code(data)
    if code:
        raise typer.Exit(code)


def register(app: typer.Typer) -> None:
    app.command("eval")(eval_command)
