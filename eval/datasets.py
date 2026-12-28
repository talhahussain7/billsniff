"""The evaluation cases: the sample event plus every generated one."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from billsniff.config import SAMPLE_DIR
from billsniff.domain import Invoice
from billsniff.ingest.extract import parse_invoice

CASES_DIR = Path(__file__).resolve().parent / "cases"


def _read(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return result


@dataclass(frozen=True, slots=True)
class Case:
    """One event with known answers."""

    name: str
    directory: Path

    def budget(self) -> dict[str, Any]:
        """The budget, as `parse_budget` expects it."""
        return _read(self.directory / "budget.json")

    def invoice_pdfs(self) -> list[Path]:
        """The invoice PDFs, sorted."""
        return sorted((self.directory / "invoices").glob("*.pdf"))

    def expected_findings(self) -> dict[str, Any]:
        """The correct reconciliation."""
        return _read(self.directory / "expected_findings.json")

    def canonical_invoices(self) -> dict[str, Invoice]:
        """The correct reading of each PDF, by invoice id."""
        paths = sorted((self.directory / "canonical").glob("*.json"))
        invoices = (parse_invoice(_read(path)) for path in paths)
        return {invoice.invoice_id: invoice for invoice in invoices}


def cases() -> list[Case]:
    """The sample event, then `case-1` onwards in numeric order."""
    generated = sorted(
        CASES_DIR.glob("case-*"), key=lambda path: int(path.name.split("-")[1])
    )
    return [
        Case("sample", SAMPLE_DIR),
        *(Case(directory.name, directory) for directory in generated),
    ]


def corrupted_invoice() -> dict[str, Any]:
    """A sample Invoice with one amount changed, so its totals disagree."""
    corrupted = _read(sorted((SAMPLE_DIR / "canonical").glob("*.json"))[0])
    corrupted["lines"][0]["net_amount"] = "999999.99"
    return corrupted
