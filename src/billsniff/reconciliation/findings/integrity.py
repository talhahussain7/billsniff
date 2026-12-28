"""Integrity Findings — the Budget and reality disagree about a fact, not an amount."""

from __future__ import annotations

from decimal import Decimal

from billsniff.domain import (
    BoundLine,
    Budget,
    ExcludedInvoice,
    IntegrityFinding,
    IntegrityFindingClass,
    Invoice,
    RateMismatch,
    ReconciledBudgetLine,
)
from billsniff.formatting import money, qty


def integrity_findings(
    budget: Budget,
    invoices: list[Invoice],
    lines: tuple[ReconciledBudgetLine, ...],
    needs_review: tuple[BoundLine, ...],
    quarantined_invoice_ids: tuple[str, ...],
    excluded: tuple[ExcludedInvoice, ...] = (),
) -> list[IntegrityFinding]:
    """Every Integrity Finding. `invoices` are the ones that passed the Oracle."""
    findings: list[IntegrityFinding] = []

    for reconciled in lines:
        budget_line = reconciled.budget_line
        credit = budget_line.net_amount < 0
        if not reconciled.is_billed:
            findings.append(
                IntegrityFinding(
                    finding_class=IntegrityFindingClass.NOT_INVOICED,
                    summary=(
                        f"{budget_line.name}: {qty(budget_line.quantity)} x "
                        f"{money(budget_line.unit_price_net)} budgeted, no Supplier "
                        f"has {'credited it' if credit else 'billed'}."
                    ),
                    budget_line_id=budget_line.line_id,
                    context_amount=None if credit else budget_line.net_amount,
                )
            )

    rate_mismatches: list[RateMismatch] = []
    for reconciled in lines:
        budget_line = reconciled.budget_line
        billed_rates = sorted(
            {
                b.line.vat_rate
                for b in reconciled.billed
                if b.line.vat_rate != budget_line.vat_rate
            }
        )
        rate_mismatches.extend(
            RateMismatch(
                budget_line_id=budget_line.line_id,
                budget_line_name=budget_line.name,
                budget_rate=budget_line.vat_rate,
                billed_rate=rate,
            )
            for rate in billed_rates
        )
    if rate_mismatches:
        findings.append(
            IntegrityFinding(
                finding_class=IntegrityFindingClass.VAT_RATE_MISMATCH,
                summary=(
                    f"{len(rate_mismatches)} Budget Lines billed at a different "
                    "VAT rate than the Budget assumed. Reported once for the "
                    "Event; VAT is outside the money column."
                ),
                rate_mismatches=tuple(rate_mismatches),
            )
        )

    stated = sorted(
        {
            (inv.invoice_id, inv.participant_count)
            for inv in invoices
            if inv.participant_count is not None
            and inv.participant_count != budget.participant_count
        }
    )
    if stated:
        detail = ", ".join(f"{inv} states {count}" for inv, count in stated)
        over = [
            line for line in budget.lines if line.quantity > budget.participant_count
        ]
        internal = (
            f" {len(over)} Budget Lines are priced for quantities above "
            f"{budget.participant_count}, so the Budget may disagree with itself: "
            "Participant Count is a single header field, while each Budget Line is "
            "priced independently."
            if over
            else ""
        )
        findings.append(
            IntegrityFinding(
                finding_class=IntegrityFindingClass.HEADCOUNT_MISMATCH,
                summary=(
                    f"Budget Participant Count is {budget.participant_count}; "
                    f"{detail}.{internal} Confirm which is right before approving; "
                    "the Invoices are not necessarily the party that is wrong."
                ),
            )
        )

    for reconciled in lines:
        budget_line = reconciled.budget_line
        if budget_line.supplier_name is None:
            continue
        offending = [
            b for b in reconciled.billed if b.supplier_name != budget_line.supplier_name
        ]
        expected_billed = budget_line.supplier_name in reconciled.suppliers
        joiner = "also invoiced by" if expected_billed else "invoiced instead by"
        for supplier in sorted({b.supplier_name for b in offending}):
            findings.append(
                IntegrityFinding(
                    finding_class=IntegrityFindingClass.SUPPLIER_MISMATCH,
                    summary=(
                        f"{budget_line.name}: budgeted against "
                        f"{budget_line.supplier_name}, {joiner} {supplier}"
                    ),
                    budget_line_id=budget_line.line_id,
                    invoice_lines=tuple(
                        b.ref for b in offending if b.supplier_name == supplier
                    ),
                )
            )

    for entry in needs_review:
        findings.append(
            IntegrityFinding(
                finding_class=IntegrityFindingClass.UNMATCHED_NEEDS_REVIEW,
                summary=(
                    f"{entry.line.description} ({entry.supplier_name}): could not "
                    "be bound to a Budget Line with confidence. Net amount is "
                    "unattributed billing, not an impact."
                ),
                invoice_lines=(entry.ref,),
                context_amount=max(entry.line.net_amount, Decimal(0)),
            )
        )

    for invoice_id in quarantined_invoice_ids:
        findings.append(
            IntegrityFinding(
                finding_class=IntegrityFindingClass.EXTRACTION_QUARANTINED,
                summary=(
                    f"Invoice {invoice_id} disagrees with its own stated totals "
                    "and is excluded from this reconciliation."
                ),
            )
        )

    for entry_out in excluded:
        findings.append(
            IntegrityFinding(
                finding_class=entry_out.finding_class,
                summary=f"Invoice {entry_out.invoice_id}: {entry_out.reason}",
            )
        )

    return findings
