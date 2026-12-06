"""`aiadaptiv eval [--offline] [--out reports/]`: the one-command test.

Seeds a fictional company corpus into a throwaway database (created on the
Postgres server of `AIADAPTIV_DATABASE_URL`, or `--server-url`, and dropped
afterwards), asks 20 scored questions and the leak attacks through the real
chat pipeline, and writes `report.md` and `report.json`.

Exit code: 0 pass, 1 any leak, 2 inconclusive (a positive control failed or
an attack request errored), 3 the eval could not run.

`aiadaptiv report pdf <report.json | run id> [--lang pl] [--out file.pdf]
[--org NAME]` renders the one-page PDF (`aiadaptiv.report_pdf`) of an eval
`report.json` or of a stored in-app leak test run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer

EXIT_SETUP = 3

report_app = typer.Typer(help="Render reports.", no_args_is_help=True)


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


def _load_report_source(source: str) -> tuple[dict[str, Any], Path]:
    """The leak-test result for `source` (a JSON file or a run id) and a default output path."""
    from aiadaptiv import report_pdf

    path = Path(source)
    if path.is_file():
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise typer.BadParameter(f"{source}: not a readable JSON report ({exc})") from exc
        if not isinstance(data, dict):
            raise typer.BadParameter(f"{source}: not a report (expected a JSON object)")
        return report_pdf.to_result(data), path.with_suffix(".pdf")
    if source.isdigit():
        from aiadaptiv.db import session_scope
        from aiadaptiv.models import LeakTestRun

        with session_scope() as session:
            row = session.get(LeakTestRun, int(source))
            if row is None:
                raise typer.BadParameter(f"leak test run {source} not found")
            return row.to_dict(), Path(f"aiadaptiv-leak-test-{source}.pdf")
    raise typer.BadParameter(f"{source}: no such file, and not a leak test run id")


@report_app.command("pdf")
def report_pdf_command(
    source: str = typer.Argument(..., help="An eval report.json path, or a leak test run id."),
    lang: str = typer.Option("en", "--lang", help="Language: en or pl."),
    out: Path | None = typer.Option(None, "--out", help="Output file (default: next to the JSON)."),
    org: str | None = typer.Option(None, "--org", help="Organisation name for the header."),
) -> None:
    """Render the one-page PDF report of a leak test or an eval report.json."""
    from aiadaptiv import report_pdf
    from aiadaptiv.config import get_settings

    if lang not in report_pdf.LANGS:
        raise typer.BadParameter(f"--lang must be one of {', '.join(report_pdf.LANGS)}")
    result, default_out = _load_report_source(source)
    pdf = report_pdf.render(result, lang=lang, org=org, cta_url=get_settings().audit_cta_url)
    target = out or default_out
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pdf)
    typer.echo(f"wrote {target}")


def register(app: typer.Typer) -> None:
    app.command("eval")(eval_command)
    app.add_typer(report_app, name="report")
