"""Score the deterministic core against the golden reconciliation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import patch

import billsniff.reconciliation as core
from billsniff.domain import Budget, Invoice
from billsniff.reconciliation import AttributionInvariantError, reconcile


def _ref_id(ref: Any) -> str:
    return f"{ref.invoice_id}:{ref.line_index}"


def score_reconciliation(
    budget: Budget, invoices: list[Invoice], expected: dict[str, Any]
) -> dict[str, Any]:
    """Exact-match the golden findings, the quarantine set and the variance."""
    try:
        result = reconcile(budget, invoices)
        invariant_holds = True
    except AttributionInvariantError:
        return {
            "exact_match": False,
            "money_findings_match": False,
            "integrity_findings_match": False,
            "quarantined_match": False,
            "variance_match": False,
            "invariant_holds_on_golden": False,
            "invariant_detects_removed_finding": None,
            "findings_count": 0,
            "variance": None,
            "variance_expected": Decimal(expected["attribution_invariant"]["variance"]),
            "quarantined_ids": [],
            "quarantined_ids_expected": sorted(
                expected.get("quarantined_invoice_ids", [])
            ),
        }
    expected_findings = expected["findings"]

    exp_money = {
        (
            e["finding_class"],
            Decimal(e["impact"]),
            e["budget_line_id"],
            frozenset(e["invoice_line_ids"]),
        )
        for e in expected_findings
        if e["kind"] == "money"
    }
    got_money = {
        (
            str(f.finding_class),
            f.impact,
            f.budget_line_id,
            frozenset(_ref_id(r) for r in f.invoice_lines),
        )
        for f in result.money_findings
    }
    exp_integrity = {
        (e["finding_class"], e["budget_line_id"], frozenset(e["invoice_line_ids"]))
        for e in expected_findings
        if e["kind"] == "integrity"
    }
    got_integrity = {
        (
            str(f.finding_class),
            f.budget_line_id,
            frozenset(_ref_id(r) for r in f.invoice_lines),
        )
        for f in result.integrity_findings
    }

    invariant_detects_removal: bool | None = None
    if result.money_findings:
        original = core.money_findings

        def drop_one(*args: Any, **kwargs: Any) -> Any:
            return original(*args, **kwargs)[1:]

        invariant_detects_removal = False
        with patch.object(core, "money_findings", drop_one):
            try:
                core.reconcile(budget, invoices)
            except AttributionInvariantError:
                invariant_detects_removal = True

    quarantined_ids = sorted(result.quarantined_invoice_ids)
    quarantined_ids_expected = sorted(expected.get("quarantined_invoice_ids", []))
    quarantined_match = quarantined_ids == quarantined_ids_expected
    variance_expected = Decimal(expected["attribution_invariant"]["variance"])
    variance_match = result.variance == variance_expected

    findings_match = got_money == exp_money and got_integrity == exp_integrity
    return {
        "exact_match": findings_match and quarantined_match and variance_match,
        "money_findings_match": got_money == exp_money,
        "integrity_findings_match": got_integrity == exp_integrity,
        "quarantined_match": quarantined_match,
        "variance_match": variance_match,
        "invariant_holds_on_golden": invariant_holds,
        "invariant_detects_removed_finding": invariant_detects_removal,
        "findings_count": len(result.findings),
        "variance": result.variance,
        "variance_expected": variance_expected,
        "quarantined_ids": quarantined_ids,
        "quarantined_ids_expected": quarantined_ids_expected,
        "missing_findings": sorted(
            str(f) for f in (exp_money | exp_integrity) - (got_money | got_integrity)
        ),
        "unexpected_findings": sorted(
            str(f) for f in (got_money | got_integrity) - (exp_money | exp_integrity)
        ),
    }
