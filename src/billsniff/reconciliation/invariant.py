"""The Attribution Invariant: every unit of Variance belongs to a named Finding."""

from __future__ import annotations

from decimal import Decimal

TOLERANCE = Decimal("0.01")
ROUNDING_PER_FINDING = Decimal("0.005")


class AttributionInvariantError(RuntimeError):
    """A Finding was missed or double-counted. The reconciliation is wrong."""


def check_invariant(
    *,
    money_findings_total: Decimal,
    needs_review_net: Decimal,
    not_invoiced_total: Decimal,
    net_invoiced: Decimal,
    net_budgeted: Decimal,
    rounded_findings: int = 0,
) -> None:
    """Raise unless every unit of Variance is attributed to a named Finding."""
    attributed = money_findings_total + needs_review_net - not_invoiced_total
    variance = net_invoiced - net_budgeted
    if abs(attributed - variance) > TOLERANCE + ROUNDING_PER_FINDING * rounded_findings:
        raise AttributionInvariantError(
            f"sum(Money Findings) {money_findings_total} + sum(Needs Review net) "
            f"{needs_review_net} - sum(NOT_INVOICED) {not_invoiced_total} = "
            f"{attributed}, but net_invoiced - net_budgeted = {variance}. "
            "A Finding was missed or double-counted."
        )
