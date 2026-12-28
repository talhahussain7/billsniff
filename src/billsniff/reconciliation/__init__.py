"""The reconciliation core: plain arithmetic, with no model or network access."""

from __future__ import annotations

from decimal import Decimal

from billsniff.domain import Budget, Invoice, MoneyFinding, ReconciliationResult
from billsniff.ingest.oracle import check as oracle_check
from billsniff.matching import match
from billsniff.reconciliation.aggregate import (
    reconcile_budget_lines,
    resolve,
)
from billsniff.reconciliation.findings.integrity import integrity_findings
from billsniff.reconciliation.findings.money import money_findings
from billsniff.reconciliation.intake import (
    exclusions,
    offer_findings,
    prepare,
)
from billsniff.reconciliation.invariant import (
    AttributionInvariantError,
    check_invariant,
)
from billsniff.reconciliation.report import rank_and_floor

__all__ = ["AttributionInvariantError", "prepare", "reconcile"]


def reconcile(budget: Budget, invoices: list[Invoice]) -> ReconciliationResult:
    """Reconcile one Event: every Invoice against the Budget, at Event level."""
    invoices = prepare(budget, invoices)
    outcomes = [oracle_check(invoice) for invoice in invoices]
    quarantined = tuple(o.invoice_id for o in outcomes if not o.passed)
    passed = [i for i, o in zip(invoices, outcomes, strict=True) if o.passed]
    excluded = exclusions(budget, passed)
    left_out = {e.invoice_id for e in excluded}
    admitted = [i for i in passed if i.invoice_id not in left_out]

    matched = match(budget, admitted)
    reconciled = reconcile_budget_lines(budget, admitted, matched.matches)
    needs_review = tuple(resolve(admitted, ref) for ref in matched.needs_review)
    unbudgeted = tuple(resolve(admitted, ref) for ref in matched.unbudgeted)

    money = money_findings(reconciled, unbudgeted)
    integrity = integrity_findings(
        budget, admitted, reconciled, needs_review, quarantined, excluded
    ) + offer_findings(budget, admitted)

    net_invoiced = sum(
        (line.net_amount for invoice in admitted for line in invoice.lines),
        Decimal(0),
    )
    needs_review_net = sum((b.line.net_amount for b in needs_review), Decimal(0))
    not_invoiced_total = sum((r.not_invoiced_net for r in reconciled), Decimal(0))
    check_invariant(
        money_findings_total=sum((f.impact for f in money), Decimal(0)),
        needs_review_net=needs_review_net,
        not_invoiced_total=not_invoiced_total,
        net_invoiced=net_invoiced,
        net_budgeted=budget.net_total,
        rounded_findings=len(money),
    )

    variance = net_invoiced - budget.net_total
    findings = rank_and_floor(money, integrity)
    shown = sum((f.impact for f in findings if isinstance(f, MoneyFinding)), Decimal(0))
    return ReconciliationResult(
        findings=findings,
        reconciled_lines=reconciled,
        needs_review=matched.needs_review,
        quarantined_invoice_ids=quarantined,
        variance=variance,
        excluded=excluded,
        suppressed_net=(
            variance - (shown + needs_review_net - not_invoiced_total)
        ).quantize(Decimal("0.01")),
    )
