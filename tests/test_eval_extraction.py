"""score_extraction: resampling reports a fraction over attempts, not one verdict."""

from __future__ import annotations

from pathlib import Path

import pytest

from billsniff.ingest.extract import ExtractionOutcome
from billsniff.ingest.oracle import OracleOutcome
from eval.scorers import extraction


def _outcome(pdf: Path, model: str, *, passed: bool, cached: bool) -> ExtractionOutcome:
    return ExtractionOutcome(
        source=pdf,
        invoice=None,
        oracle=OracleOutcome(
            invoice_id="INV-1", passed=passed, failures=() if passed else ("boom",)
        ),
        cached=cached,
    )


def test_resamples_extracts_each_document_that_many_times_and_bypasses_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    verdicts = iter([True, False, True, False, True])
    calls: list[bool] = []

    def fake_extract_pdf(
        path: Path, *, model: str, use_cache: bool = True
    ) -> ExtractionOutcome:
        calls.append(use_cache)
        return _outcome(path, model, passed=next(verdicts), cached=False)

    monkeypatch.setattr(extraction, "extract_pdf", fake_extract_pdf)

    row = extraction.score_extraction(
        "model-a", [pdf], canonical={}, case="t", resamples=5
    )

    assert row["documents"] == 5
    assert row["resamples"] == 5
    assert row["oracle_pass_rate"] == pytest.approx(3 / 5)
    assert calls == [False] * 5, "resampling must bypass the cache on every attempt"


def test_used_cache_records_a_replay_so_no_number_is_silently_cached(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    def fake_extract_pdf(
        path: Path, *, model: str, use_cache: bool = True
    ) -> ExtractionOutcome:
        return _outcome(path, model, passed=True, cached=True)

    monkeypatch.setattr(extraction, "extract_pdf", fake_extract_pdf)

    row = extraction.score_extraction("model-a", [pdf], canonical={}, case="t")

    assert row["used_cache"] is True
