"""The Totals Oracle: does an Invoice agree with its own stated totals?"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from billsniff.domain import Invoice

TOLERANCE = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class OracleOutcome:
    """The Oracle's verdict on one Invoice: passed, or the checks it failed."""

    invoice_id: str
    passed: bool
    failures: tuple[str, ...]


def _off(actual: Decimal, stated: Decimal) -> bool:
    return abs(actual - stated) > TOLERANCE


def check(invoice: Invoice) -> OracleOutcome:
    """Verify the Invoice's own stated totals against its extracted lines."""
    failures: list[str] = []

    computed_subtotal = sum((ln.net_amount for ln in invoice.lines), Decimal(0))
    if _off(computed_subtotal, invoice.stated_subtotal_net):
        failures.append(
            f"lines sum to {computed_subtotal}, which does not match "
            f"stated subtotal {invoice.stated_subtotal_net}"
        )

    for line in invoice.lines:
        if _off(line.quantity * line.unit_price, line.net_amount):
            failures.append(
                f"line {line.description!r}: {line.quantity} * {line.unit_price} "
                f"does not match its net amount {line.net_amount}"
            )

    stated_bases: dict[Decimal, Decimal] = {}
    stated_amounts: dict[Decimal, Decimal] = {}
    for rate, base, amount in invoice.stated_vat_by_rate:
        stated_bases[rate] = stated_bases.get(rate, Decimal(0)) + base
        stated_amounts[rate] = stated_amounts.get(rate, Decimal(0)) + amount
    computed_bases: dict[Decimal, Decimal] = {}
    for line in invoice.lines:
        computed_bases[line.vat_rate] = (
            computed_bases.get(line.vat_rate, Decimal(0)) + line.net_amount
        )
    for rate in sorted(set(stated_bases) | set(computed_bases)):
        if rate == 0 and rate not in stated_bases:
            continue
        if _off(
            computed_bases.get(rate, Decimal(0)), stated_bases.get(rate, Decimal(0))
        ):
            failures.append(
                f"VAT base at {rate}%: lines sum to "
                f"{computed_bases.get(rate, Decimal(0))}, "
                f"Invoice states {stated_bases.get(rate, Decimal(0))}"
            )
        expected_amount = stated_bases.get(rate, Decimal(0)) * rate / 100
        if _off(stated_amounts.get(rate, Decimal(0)), expected_amount):
            failures.append(
                f"VAT amount at {rate}%: Invoice states "
                f"{stated_amounts.get(rate, Decimal(0))}, its own base implies "
                f"{expected_amount}"
            )

    vat_total = sum(stated_amounts.values(), Decimal(0))
    if _off(invoice.stated_subtotal_net + vat_total, invoice.stated_total_gross):
        failures.append(
            f"net {invoice.stated_subtotal_net} + stated VAT {vat_total} does not "
            f"match stated total {invoice.stated_total_gross}"
        )

    return OracleOutcome(
        invoice_id=invoice.invoice_id, passed=not failures, failures=tuple(failures)
    )
