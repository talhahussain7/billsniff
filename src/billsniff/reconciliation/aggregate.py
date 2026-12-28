"""Event-level aggregation: the Reconciled Budget Line for every Budget Line."""

from __future__ import annotations

from decimal import Decimal

from billsniff.domain import (
    BoundLine,
    Budget,
    BudgetLine,
    Invoice,
    InvoiceLineRef,
    ReconciledBudgetLine,
    SupplierExcess,
)
from billsniff.matching import Match


def resolve(invoices: list[Invoice], ref: InvoiceLineRef) -> BoundLine:
    """Look one InvoiceLineRef (1-based line index) back up on its Invoice."""
    for invoice in invoices:
        if invoice.invoice_id == ref.invoice_id:
            return BoundLine(
                ref=ref,
                supplier_name=invoice.supplier_name,
                line=invoice.lines[ref.line_index - 1],
            )
    raise KeyError(f"no Invoice {ref.invoice_id!r} among the reconciled Invoices")


def supplier_excesses(
    budget_line: BudgetLine, billed: tuple[BoundLine, ...]
) -> tuple[SupplierExcess, ...]:
    """Per Supplier billing this BudgetLine, what it billed against what was agreed."""
    if budget_line.supplier_name is None:
        return ()
    per_supplier: dict[str, Decimal] = {}
    for b in billed:
        per_supplier[b.supplier_name] = (
            per_supplier.get(b.supplier_name, Decimal(0)) + b.line.net_amount
        )
    return tuple(
        SupplierExcess(
            supplier_name=name,
            billed_net=net,
            budgeted_net=(
                budget_line.net_amount
                if name == budget_line.supplier_name
                else Decimal(0)
            ),
        )
        for name, net in sorted(per_supplier.items())
    )


def reconcile_budget_lines(
    budget: Budget, invoices: list[Invoice], matches: tuple[Match, ...]
) -> tuple[ReconciledBudgetLine, ...]:
    """One ReconciledBudgetLine per BudgetLine, in Budget order."""
    bound_refs: dict[str, tuple[InvoiceLineRef, ...]] = {
        line.line_id: () for line in budget.lines
    }
    bound_refs.update({m.budget_line_id: m.invoice_lines for m in matches})
    reconciled: list[ReconciledBudgetLine] = []
    for budget_line in budget.lines:
        billed = tuple(
            resolve(invoices, ref) for ref in bound_refs[budget_line.line_id]
        )
        reconciled.append(
            ReconciledBudgetLine(
                budget_line=budget_line,
                billed=billed,
                supplier_excesses=supplier_excesses(budget_line, billed),
            )
        )
    return tuple(reconciled)
