"""Money Findings — the four classes carrying a signed net impact."""

from __future__ import annotations

from decimal import Decimal

from billsniff.domain import (
    UNATTRIBUTED,
    BoundLine,
    BudgetLine,
    ImplicatedSuppliers,
    MoneyFinding,
    MoneyFindingClass,
    ReconciledBudgetLine,
    SupplierExcess,
)
from billsniff.formatting import money, qty

_CENT = Decimal("0.01")


def _period(budget_line: BudgetLine) -> str:
    """The agreed period as a parenthetical, when the Offer recorded one."""
    if budget_line.period_start is None or budget_line.period_end is None:
        return ""
    nights = (budget_line.period_end - budget_line.period_start).days
    if nights <= 0:
        return ""
    return (
        f" Agreed for {budget_line.period_start.isoformat()} to "
        f"{budget_line.period_end.isoformat()} ({nights} nights)."
    )


def _attribution(reconciled: ReconciledBudgetLine) -> str:
    """Who carries the excess on a Cross-Supplier Duplicate, when the data says."""
    suppliers = reconciled.suppliers
    excesses = reconciled.supplier_excesses
    implicated = [e for e in excesses if e.implicated]
    clear = [e for e in excesses if not e.implicated]
    if not excesses or not implicated or len(implicated) == len(excesses):
        return f"billed by {len(suppliers)} Suppliers ({', '.join(suppliers)})."
    carried = ", ".join(
        f"{e.supplier_name} ({money(e.excess, sign=True)})" for e in implicated
    )
    others = "; ".join(
        f"{e.supplier_name} billed "
        + ("to Budget" if e.excess == 0 else f"{money(-e.excess)} under")
        for e in clear
    )
    return f"billed by {len(suppliers)} Suppliers. {others}; the excess is {carried}."


def _implicated(reconciled: ReconciledBudgetLine) -> ImplicatedSuppliers:
    """Who billed over what was agreed with them on this Budget Line."""
    if reconciled.budget_line.supplier_name is None:
        return UNATTRIBUTED
    return tuple(e.supplier_name for e in reconciled.supplier_excesses if e.implicated)


def money_findings(
    lines: tuple[ReconciledBudgetLine, ...],
    unbudgeted: tuple[BoundLine, ...],
) -> list[MoneyFinding]:
    """Every Money Finding, one class per unit of excess."""
    findings: list[MoneyFinding] = []

    for reconciled in lines:
        if not reconciled.is_billed:
            continue
        budget_line = reconciled.budget_line
        involved = reconciled.suppliers
        implicated = _implicated(reconciled)
        billed_net = reconciled.billed_net
        billed_qty = reconciled.billed_quantity
        refs = reconciled.invoice_lines

        if len(reconciled.suppliers) > 1 and reconciled.net_difference != 0:
            findings.append(
                MoneyFinding(
                    finding_class=MoneyFindingClass.CROSS_SUPPLIER_DUPLICATE,
                    impact=reconciled.net_difference.quantize(_CENT),
                    summary=(
                        f"{budget_line.name}: "
                        f"{_attribution(reconciled)}"
                        " Entire net excess attributed here, subsuming quantity "
                        "and price variance."
                    ),
                    budget_line_id=budget_line.line_id,
                    invoice_lines=refs,
                    operands=(
                        ("billed_net", billed_net),
                        ("budgeted_net", budget_line.net_amount),
                    ),
                    involved_suppliers=involved,
                    implicated_suppliers=implicated,
                    supplier_excesses=reconciled.supplier_excesses,
                )
            )
            continue

        quantity_variance = (
            billed_qty - budget_line.quantity
        ) * budget_line.unit_price_net
        price_variance = billed_net - billed_qty * budget_line.unit_price_net
        if quantity_variance != 0:
            findings.append(
                MoneyFinding(
                    finding_class=MoneyFindingClass.QUANTITY_VARIANCE,
                    impact=quantity_variance.quantize(_CENT),
                    summary=(
                        f"{budget_line.name}: {qty(billed_qty)} billed vs "
                        f"{qty(budget_line.quantity)} budgeted at "
                        f"{money(budget_line.unit_price_net)}."
                        f"{_period(budget_line)}"
                    ),
                    budget_line_id=budget_line.line_id,
                    invoice_lines=refs,
                    operands=(
                        ("billed_quantity", billed_qty),
                        ("budgeted_quantity", budget_line.quantity),
                        ("budgeted_unit_price", budget_line.unit_price_net),
                    ),
                    involved_suppliers=involved,
                    implicated_suppliers=implicated,
                    supplier_excesses=reconciled.supplier_excesses,
                )
            )
        if price_variance != 0:
            findings.append(
                MoneyFinding(
                    finding_class=MoneyFindingClass.PRICE_VARIANCE,
                    impact=price_variance.quantize(_CENT),
                    summary=(
                        f"{budget_line.name}: billed net {money(billed_net)} vs "
                        f"{qty(billed_qty)} x agreed "
                        f"{money(budget_line.unit_price_net)}"
                    ),
                    budget_line_id=budget_line.line_id,
                    invoice_lines=refs,
                    operands=(
                        ("billed_net", billed_net),
                        ("billed_quantity", billed_qty),
                        ("budgeted_unit_price", budget_line.unit_price_net),
                    ),
                    involved_suppliers=involved,
                    implicated_suppliers=implicated,
                    supplier_excesses=reconciled.supplier_excesses,
                )
            )

    for entry in unbudgeted:
        findings.append(
            MoneyFinding(
                finding_class=MoneyFindingClass.UNBUDGETED_LINE,
                impact=entry.line.net_amount.quantize(_CENT),
                summary=(
                    f"{entry.line.description}: no corresponding Budget Line "
                    f"(billed by {entry.supplier_name})"
                ),
                invoice_lines=(entry.ref,),
                operands=(("billed_net", entry.line.net_amount),),
                involved_suppliers=(entry.supplier_name,),
                implicated_suppliers=(entry.supplier_name,),
                supplier_excesses=(
                    SupplierExcess(
                        supplier_name=entry.supplier_name,
                        billed_net=entry.line.net_amount,
                        budgeted_net=Decimal(0),
                    ),
                ),
            )
        )

    return findings
