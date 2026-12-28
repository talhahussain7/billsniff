"""Score the extraction tier, per model and per case."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from billsniff.domain import Invoice
from billsniff.ingest.extract import extract_pdf, parse_invoice
from billsniff.ingest.oracle import check as oracle_check

_FIELDS_BY_LINE = ("description", "quantity", "unit_price", "vat_rate", "net_amount")


def _supplier_correct(actual: Invoice, expected: Invoice) -> bool:
    """Whether the extracted supplier is the one the document names."""
    return actual.supplier_name == expected.supplier_name


def _field_accuracy(actual: Invoice, expected: Invoice) -> float:
    """Fraction of checked scalar fields that match, header and lines together."""
    checks = [
        actual.supplier_name == expected.supplier_name,
        actual.stated_subtotal_net == expected.stated_subtotal_net,
        actual.stated_total_gross == expected.stated_total_gross,
        len(actual.lines) == len(expected.lines),
    ]
    for a, e in zip(actual.lines, expected.lines, strict=False):
        checks.extend(
            getattr(a, field) == getattr(e, field) for field in _FIELDS_BY_LINE
        )
    return sum(checks) / len(checks) if checks else 0.0


def score_extraction(
    model: str,
    pdf_paths: list[Path],
    canonical: dict[str, Invoice],
    *,
    case: str,
    expected_quarantined: frozenset[str] = frozenset(),
    resamples: int = 1,
) -> dict[str, Any]:
    """Oracle pass rate, field accuracy and latency for one model over `pdf_paths`."""
    accuracies: list[float] = []
    suppliers_correct: list[bool] = []
    latencies_ms: list[float] = []
    passed = 0
    total = 0
    quarantine_correct = 0
    quarantine_total = 0
    cached_attempts = 0
    use_cache = resamples <= 1
    for pdf in pdf_paths:
        for _ in range(resamples):
            started = time.perf_counter()
            outcome = extract_pdf(pdf, model=model, use_cache=use_cache)
            latencies_ms.append((time.perf_counter() - started) * 1000)
            if outcome.cached:
                cached_attempts += 1

            oracle_passed = outcome.oracle is not None and outcome.oracle.passed
            invoice_id = (
                outcome.invoice.invoice_id if outcome.invoice is not None else None
            )
            if invoice_id is not None and invoice_id in expected_quarantined:
                quarantine_total += 1
                if not oracle_passed:
                    quarantine_correct += 1
            else:
                total += 1
                if oracle_passed:
                    passed += 1
            if outcome.invoice is not None:
                expected = canonical.get(outcome.invoice.invoice_id)
                if expected is not None:
                    accuracies.append(_field_accuracy(outcome.invoice, expected))
                    suppliers_correct.append(
                        _supplier_correct(outcome.invoice, expected)
                    )

    return {
        "model": model,
        "case": case,
        "documents": total,
        "resamples": resamples,
        "used_cache": cached_attempts > 0,
        "oracle_pass_rate": passed / total if total else 1.0,
        "oracle_pass_rate_threshold": 1.0,
        "quarantine_correct_rate": (
            quarantine_correct / quarantine_total if quarantine_total else None
        ),
        "documents_expected_quarantined": quarantine_total,
        "field_accuracy": sum(accuracies) / len(accuracies) if accuracies else None,
        "supplier_accuracy": (
            sum(suppliers_correct) / len(suppliers_correct)
            if suppliers_correct
            else None
        ),
        "supplier_accuracy_threshold": 1.0,
        "latency_ms_mean": (
            sum(latencies_ms) / len(latencies_ms) if latencies_ms else None
        ),
    }


def score_quarantine(corrupted_raw: dict[str, Any]) -> dict[str, Any]:
    """Whether a document whose totals disagree is caught."""
    invoice = parse_invoice(corrupted_raw)
    outcome = oracle_check(invoice)
    return {"quarantined": not outcome.passed, "failures": outcome.failures}
