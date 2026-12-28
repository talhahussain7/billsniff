"""Extraction pipeline tests."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from billsniff import observability
from billsniff.config import EXTRACTION_MODEL
from billsniff.ingest import cache, extract, oracle


@pytest.fixture()
def isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    return tmp_path / "cache"


@pytest.fixture()
def trace_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "trace.jsonl"
    monkeypatch.setattr(observability, "TRACE_PATH", path)
    return path


def test_oracle_passes_every_canonical_invoice(canonical_invoices: list[Any]) -> None:
    for payload in canonical_invoices:
        outcome = oracle.check(extract.parse_invoice(payload))
        assert outcome.passed, outcome.failures


def test_oracle_rejects_transposed_digit(canonical_invoices: list[Any]) -> None:
    corrupted = copy.deepcopy(canonical_invoices[0])
    corrupted["lines"][0]["unit_price"] = "2050.00"
    outcome = oracle.check(extract.parse_invoice(corrupted))
    assert not outcome.passed
    assert outcome.failures


def test_oracle_rejects_dropped_line(canonical_invoices: list[Any]) -> None:
    corrupted = copy.deepcopy(canonical_invoices[0])
    del corrupted["lines"][-1]
    outcome = oracle.check(extract.parse_invoice(corrupted))
    assert not outcome.passed


@pytest.fixture()
def fake_model(
    canonical_invoices: list[Any], monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """Replace the model call; returns the log of models actually invoked."""
    calls: list[str] = []
    by_id = {p["invoice_number"]: p for p in canonical_invoices}

    def fake_extract(text: str, *, model: str, **_) -> dict[str, Any]:
        calls.append(model)
        payload = next(p for i, p in by_id.items() if i.split("-")[0] in text)
        return copy.deepcopy(payload)

    monkeypatch.setattr(extract, "extract", fake_extract)
    return calls


def test_extract_pdf_caches_by_content_and_model(
    invoice_pdfs: list[Path],
    fake_model: list[str],
    isolated_cache: Path,
    trace_path: Path,
) -> None:
    pdf = invoice_pdfs[0]

    first = extract.extract_pdf(pdf, model="model-a")
    assert not first.quarantined
    assert not first.cached
    assert fake_model == ["model-a"]

    second = extract.extract_pdf(pdf, model="model-a")
    assert second.cached
    assert fake_model == ["model-a"], "cache hit must not call the model"
    assert second.invoice == first.invoice

    third = extract.extract_pdf(pdf, model="model-b")
    assert not third.cached
    assert fake_model == ["model-a", "model-b"], "changing model must miss"

    events = [
        e for e in observability.read_trace(trace_path) if e["event"] == "extract_pdf"
    ]
    assert len(events) == 3
    assert all(e["oracle_passed"] for e in events)
    assert all(e["model"] for e in events)


def test_extract_pdf_use_cache_false_bypasses_read_but_still_writes(
    invoice_pdfs: list[Path],
    fake_model: list[str],
    isolated_cache: Path,
    trace_path: Path,
) -> None:
    pdf = invoice_pdfs[0]

    first = extract.extract_pdf(pdf, model="model-a", use_cache=False)
    assert not first.cached
    assert fake_model == ["model-a"]

    second = extract.extract_pdf(pdf, model="model-a", use_cache=False)
    assert not second.cached, "use_cache=False must call the model even on repeat"
    assert fake_model == ["model-a", "model-a"]

    third = extract.extract_pdf(pdf, model="model-a")
    assert third.cached, "the fresh result from a bypassed call is still written"
    assert fake_model == ["model-a", "model-a"], "cache hit must not call the model"


def test_corrupted_extraction_is_quarantined_not_dropped(
    invoice_pdfs: list[Path],
    canonical_invoices: list[Any],
    isolated_cache: Path,
    trace_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corrupted = copy.deepcopy(canonical_invoices[0])
    corrupted["lines"][0]["net_amount"] = "9999.99"
    monkeypatch.setattr(extract, "extract", lambda text, *, model, **_: corrupted)

    outcome = extract.extract_pdf(invoice_pdfs[0], model="model-a")
    assert outcome.quarantined
    assert outcome.invoice is not None, "a quarantined Invoice is surfaced, not dropped"
    assert outcome.oracle is not None and not outcome.oracle.passed

    (event,) = [
        e for e in observability.read_trace(trace_path) if e["event"] == "extract_pdf"
    ]
    assert event["oracle_passed"] is False


def test_unparseable_payload_is_quarantined(
    invoice_pdfs: list[Path],
    isolated_cache: Path,
    trace_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        extract, "extract", lambda text, *, model, **_: {"garbage": True}
    )
    outcome = extract.extract_pdf(invoice_pdfs[0], model="model-a")
    assert outcome.quarantined
    assert outcome.invoice is None
    assert outcome.failure


@pytest.mark.requires_model
def test_live_extraction_passes_oracle(
    invoice_pdfs: list[Path], isolated_cache: Path, trace_path: Path
) -> None:
    for pdf in invoice_pdfs:
        outcome = extract.extract_pdf(pdf, model=EXTRACTION_MODEL)
        assert outcome.oracle is not None, outcome.failure
        assert outcome.oracle.passed, outcome.oracle.failures
