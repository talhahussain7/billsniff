"""Ingest boundary tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from billsniff.gateways.pdf_text import PdfTextError, pdf_to_text


def test_renders_every_sample_invoice(invoice_pdfs: list[Path]) -> None:
    assert invoice_pdfs, "sample invoices are missing"
    for path in invoice_pdfs:
        assert pdf_to_text(path).strip()


def test_line_item_rows_survive_intact(sample_dir: Path) -> None:
    """A line item and all of its fields stay on one line."""
    text = pdf_to_text(sample_dir / "invoices" / "Invoice_CBH-2026-0148_CostaBay.pdf")

    row = next(line for line in text.splitlines() if "Hotel single room" in line)
    for field in ("40.00", "room-night", "1 250.00", "10", "50 000.00"):
        assert field in row, f"{field!r} was separated from its line item"


def test_stated_totals_are_present(sample_dir: Path) -> None:
    """The Totals Oracle needs the invoice's own stated totals."""
    text = pdf_to_text(
        sample_dir / "invoices" / "Invoice_ATS-2026-0311_AuroraTransfer.pdf"
    )
    assert "18 000.00" in text
    assert "3 780.00" in text
    assert "21 780.00" in text


def test_missing_file_is_reported_not_swallowed(tmp_path: Path) -> None:
    with pytest.raises(PdfTextError):
        pdf_to_text(tmp_path / "nope.pdf")
