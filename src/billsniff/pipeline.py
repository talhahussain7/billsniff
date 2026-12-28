"""Read the documents, then reconcile them."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from billsniff.config import EXTRACTION_MODEL
from billsniff.domain import Budget, Invoice, ReconciliationResult
from billsniff.ingest import extract
from billsniff.reconciliation import prepare, reconcile


@dataclass(frozen=True, slots=True)
class PipelineResult:
    """The Invoices, the documents that could not be read, and the result."""

    invoices: list[Invoice]
    failed: list[extract.ExtractionOutcome]
    result: ReconciliationResult


def _ignore(position: int, path: Path) -> None:
    pass


def run_pipeline(
    budget: Budget,
    documents: Sequence[Path],
    *,
    offline: bool = False,
    on_document: Callable[[int, Path], None] = _ignore,
) -> PipelineResult:
    """Read each document and reconcile the Invoices against `budget`.

    `offline` reads canonical JSON instead of asking a model to read PDFs.
    `on_document` is called with the position and path before each one is read.
    """
    outcomes = []
    for position, path in enumerate(documents, start=1):
        on_document(position, path)
        outcomes.append(
            extract.load_canonical(path)
            if offline
            else extract.extract_pdf(path, model=EXTRACTION_MODEL)
        )
    invoices = prepare(budget, [o.invoice for o in outcomes if o.invoice is not None])
    return PipelineResult(
        invoices=invoices,
        failed=[o for o in outcomes if o.invoice is None],
        result=reconcile(budget, invoices),
    )
