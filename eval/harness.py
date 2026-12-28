"""Runs the full pipeline over every case and scores each stage."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from billsniff.config import EXTRACTION_MODEL
from billsniff.ingest.budget import parse_budget
from billsniff.ingest.extract import extract_pdf
from billsniff.ingest.oracle import check as oracle_check
from billsniff.matching import match
from eval import report
from eval.datasets import Case, cases, corrupted_invoice
from eval.scorers.extraction import score_extraction, score_quarantine
from eval.scorers.matching import score_matching
from eval.scorers.reconciliation import score_reconciliation

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _select(names: tuple[str, ...]) -> list[Case]:
    available = {case.name: case for case in cases()}
    unknown = [name for name in names if name not in available]
    if unknown:
        raise click.UsageError(f"unknown case: {', '.join(unknown)}")
    return [available[name] for name in names or available]


def _score_reading(case: Case, model: str, resamples: int) -> dict[str, Any]:
    return score_extraction(
        model,
        case.invoice_pdfs(),
        case.canonical_invoices(),
        case=case.name,
        expected_quarantined=frozenset(
            case.expected_findings().get("quarantined_invoice_ids", [])
        ),
        resamples=resamples,
    )


def _score_case(case: Case, model: str) -> dict[str, Any]:
    budget = parse_budget(case.budget())
    expected = case.expected_findings()
    outcomes = [extract_pdf(pdf, model=model) for pdf in case.invoice_pdfs()]
    invoices = [o.invoice for o in outcomes if o.invoice is not None]
    admitted = [i for i in invoices if oracle_check(i).passed]
    return {
        "case": case.name,
        "model": model,
        "matching": score_matching(
            match(budget, admitted), expected.get("known_pairings", {})
        ),
        "reconciliation": score_reconciliation(budget, invoices, expected),
    }


@click.command()
@click.option(
    "--model",
    "models",
    multiple=True,
    default=[EXTRACTION_MODEL],
    show_default=True,
    help="Ollama model to score. Repeat to compare several.",
)
@click.option(
    "--case", "names", multiple=True, help="Run only this case. Repeat for more."
)
@click.option(
    "--resamples",
    type=click.IntRange(min=1),
    default=1,
    show_default=True,
    help="Read each PDF this many times. More than 1 ignores the cache.",
)
def main(models: tuple[str, ...], names: tuple[str, ...], resamples: int) -> None:
    """Score PDF reading, matching and reconciliation. Needs Ollama."""
    selected = _select(names)
    extraction, results = [], []
    for model in models:
        for case in selected:
            click.echo(f"{model}: {case.name}", err=True)
            extraction.append(_score_reading(case, model, resamples))
            results.append(_score_case(case, model))
    scores = {
        "generated_at": report.now_iso(),
        "extraction": extraction,
        "quarantine": score_quarantine(corrupted_invoice()),
        "cases": results,
    }
    markdown, data = report.write_results(scores, RESULTS_DIR)
    click.echo(report.render_markdown(scores))
    click.echo(f"\nWritten to {markdown} and {data}")
