"""The shared ingest -> extract -> reconcile pipeline, faked extraction step."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from billsniff.ingest import extract, oracle
from billsniff.ingest.budget import load_budget
from billsniff.pipeline import PipelineResult, run_pipeline


@pytest.fixture()
def fake_extract_pdf(
    canonical_invoices: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stand in for the model: return the hand-verified canonical extraction."""
    by_stem = {p["invoice_number"]: p for p in canonical_invoices}

    def fake(path: Path, *, model: str) -> extract.ExtractionOutcome:
        payload = next(p for i, p in by_stem.items() if i in path.name)
        invoice = extract.parse_invoice(copy.deepcopy(payload))
        return extract.ExtractionOutcome(
            source=path, invoice=invoice, oracle=oracle.check(invoice), cached=False
        )

    monkeypatch.setattr(extract, "extract_pdf", fake)


def test_run_pipeline_extracts_and_reconciles(
    sample_dir: Path, invoice_pdfs: list[Path], fake_extract_pdf: None
) -> None:
    budget = load_budget(sample_dir / "budget.json")

    outcome = run_pipeline(budget, invoice_pdfs)

    assert isinstance(outcome, PipelineResult)
    assert outcome.invoices
    assert outcome.failed == []
    assert outcome.result.findings


def test_run_pipeline_reports_extraction_failures(
    sample_dir: Path, tmp_path: Path
) -> None:
    """One unreadable document is reported, and does not abort the Event."""
    budget = load_budget(sample_dir / "budget.json")
    bogus = tmp_path / "not-a-real.pdf"
    bogus.write_text("this is not a pdf")

    outcome = run_pipeline(budget, [bogus])

    assert outcome.invoices == []
    assert [o.source for o in outcome.failed] == [bogus]
    assert outcome.failed[0].quarantined


def test_run_pipeline_offline_reads_canonical_payloads_without_a_model(
    sample_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`offline=True` reconciles from disk — the model path is never entered."""

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("offline run must not call the extraction model")

    monkeypatch.setattr(extract, "extract_pdf", forbidden)
    budget = load_budget(sample_dir / "budget.json")
    payloads = sorted((sample_dir / "canonical").glob("*.json"))

    outcome = run_pipeline(budget, payloads, offline=True)

    assert len(outcome.invoices) == len(payloads)
    assert outcome.failed == []
    assert outcome.result.findings


def test_run_pipeline_offline_still_gates_on_the_totals_oracle(
    sample_dir: Path, canonical_invoices: list[Any], tmp_path: Path
) -> None:
    """A canonical payload earns no trust for sitting in a file."""
    payload = copy.deepcopy(canonical_invoices[0])
    payload["stated_total"] = str(Decimal(payload["stated_total"]) + 1000)
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(payload), encoding="utf-8")
    budget = load_budget(sample_dir / "budget.json")

    outcome = run_pipeline(budget, [tampered], offline=True)

    assert outcome.result.quarantined_invoice_ids == (payload["invoice_number"],)


def test_run_pipeline_offline_quarantines_an_unreadable_payload(
    sample_dir: Path, tmp_path: Path
) -> None:
    budget = load_budget(sample_dir / "budget.json")
    bogus = tmp_path / "not-json.json"
    bogus.write_text("{nope")

    outcome = run_pipeline(budget, [bogus], offline=True)

    assert outcome.invoices == []
    assert len(outcome.failed) == 1
    assert outcome.failed[0].quarantined
