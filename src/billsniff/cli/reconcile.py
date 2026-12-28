"""`billsniff reconcile`: check one event's invoices against its budget."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import NoReturn

import click

from billsniff import narration
from billsniff.cli.formatting import error, section
from billsniff.cli.results import print_result
from billsniff.domain import Budget
from billsniff.gateways.ollama import OllamaError
from billsniff.gateways.pdf_text import PdfTextError
from billsniff.ingest.budget import load_budget
from billsniff.pipeline import PipelineResult, run_pipeline
from billsniff.reconciliation import AttributionInvariantError
from billsniff.reporting.pdf import ReportError, render_pdf

EXIT_INVARIANT = 1
EXIT_INPUT = 2
EXIT_MODEL = 3


def _fail(message: str, code: int) -> NoReturn:
    error(f"Error: {message}")
    raise SystemExit(code)


def _load_budget(event: Path) -> Budget:
    path = event / "budget.json"
    if not path.is_file():
        _fail(
            f"no budget.json in {event}. `billsniff init FOLDER` creates an example.",
            EXIT_INPUT,
        )
    try:
        return load_budget(path)
    except (OSError, ValueError) as exc:
        _fail(f"cannot read {path}: {exc}", EXIT_INPUT)


def _documents(event: Path, offline: bool) -> list[Path]:
    folder, suffix = ("canonical", ".json") if offline else ("invoices", ".pdf")
    directory = event / folder
    found = (
        sorted(p for p in directory.iterdir() if p.suffix.lower() == suffix)
        if directory.is_dir()
        else []
    )
    if not found:
        _fail(f"no {suffix} files in {directory}", EXIT_INPUT)
    return found


def _reconcile(budget: Budget, documents: list[Path], offline: bool) -> PipelineResult:
    def announce(position: int, path: Path) -> None:
        click.echo(f"Reading {position}/{len(documents)}: {path.name}", err=True)

    try:
        outcome = run_pipeline(budget, documents, offline=offline, on_document=announce)
    except PdfTextError as exc:
        _fail(str(exc), EXIT_INPUT)
    except OllamaError as exc:
        _fail(
            f"{exc}\nNo report was written. `billsniff doctor` checks the setup.",
            EXIT_MODEL,
        )
    except AttributionInvariantError as exc:
        _fail(f"the figures do not add up: {exc}", EXIT_INVARIANT)
    if not outcome.invoices:
        reasons = "\n".join(f"  {o.source.name}: {o.failure}" for o in outcome.failed)
        _fail(f"none of the invoices could be read.\n{reasons}", EXIT_INPUT)
    return outcome


def _summarise(budget: Budget, outcome: PipelineResult) -> str | None:
    try:
        return narration.narrate(
            outcome.result,
            event_name=f"Offer {budget.offer_id}",
            currency=budget.currency,
            supplier_names=tuple(i.supplier_name for i in outcome.invoices),
        )
    except (narration.NarrationError, OllamaError) as exc:
        error(f"Warning: summary skipped: {exc}")
        return None


def _write(
    budget: Budget, outcome: PipelineResult, out: Path, summary: str | None
) -> None:
    failures = [{"source": str(o.source), "failure": o.failure} for o in outcome.failed]
    artifact = {
        "offer_id": budget.offer_id,
        "budgeted_net": budget.net_total,
        "result": dataclasses.asdict(outcome.result),
        "extraction_failures": failures,
    }
    try:
        out.mkdir(parents=True, exist_ok=True)
        (out / "result.json").write_text(
            json.dumps(artifact, indent=2, default=str), encoding="utf-8"
        )
        render_pdf(
            budget,
            outcome.invoices,
            outcome.result,
            failures,
            out / "report.pdf",
            narration=summary,
        )
    except (OSError, ReportError) as exc:
        _fail(f"cannot write the report to {out}: {exc}", EXIT_INPUT)


def run(event: Path, out: Path, *, offline: bool, summary: bool = False) -> None:
    """Reconcile the event in `event`, print the result and write the report."""
    budget = _load_budget(event)
    outcome = _reconcile(budget, _documents(event, offline), offline)
    print_result(budget, outcome)

    text = _summarise(budget, outcome) if summary else None
    if text:
        section("Summary (written by AI from the findings above)")
        click.echo(f"  {text}")

    _write(budget, outcome, out, text)
    click.echo(f"\nReport:  {out / 'report.pdf'}\nData:    {out / 'result.json'}")


@click.command("reconcile")
@click.argument("event", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option(
    "--out",
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder for the report.  [default: EVENT/report]",
)
@click.option(
    "--summary", is_flag=True, help="Add a short summary written by the AI model."
)
@click.option(
    "--offline",
    is_flag=True,
    help="Read transcribed invoices from EVENT/canonical/*.json instead of the PDFs.",
)
def reconcile_command(
    event: Path, out: Path | None, summary: bool, offline: bool
) -> None:
    """Check the invoices in EVENT against its budget.

    EVENT is a folder holding budget.json and invoices/*.pdf. `billsniff init`
    creates one.

    \b
    Exit codes:
      0  report written
      1  the figures do not add up, so no report was written
      2  an input or output problem
      3  Ollama or a model is not available
    """  # noqa: D301
    if offline and summary:
        raise click.UsageError("--summary needs the AI model, so not with --offline.")
    run(event, out or event / "report", offline=offline, summary=summary)
