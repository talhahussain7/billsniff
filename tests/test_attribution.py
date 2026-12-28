"""Implicated excess: who carries a Cross-Supplier Duplicate, and who does not."""

from __future__ import annotations

from decimal import Decimal

import pytest

from billsniff.domain import (
    UNATTRIBUTED,
    BoundLine,
    BudgetLine,
    InvoiceLine,
    InvoiceLineRef,
    MoneyFinding,
    ReconciledBudgetLine,
)
from billsniff.reconciliation.aggregate import supplier_excesses
from billsniff.reconciliation.findings.money import money_findings

BUDGETED = "Costa Bay Hotel & Convention Centre"
OTHER = "Aurora Transfer Services S.L."


def _line(net: str) -> InvoiceLine:
    return InvoiceLine(
        description="City tour, guided",
        quantity=Decimal(25),
        unit_price=Decimal(1),
        vat_rate=Decimal(21),
        net_amount=Decimal(net),
    )


def _budget_line(supplier: str | None = BUDGETED) -> BudgetLine:
    return BudgetLine(
        line_id="bl",
        name="City tour, guided",
        quantity=Decimal(25),
        unit_price_net=Decimal(400),
        unit_price_gross=Decimal(460),
        vat_rate=Decimal(15),
        supplier_name=supplier,
    )


def _bound(*pairs: tuple[str, str]) -> tuple[BoundLine, ...]:
    return tuple(
        BoundLine(
            ref=InvoiceLineRef(invoice_id=f"INV-{i}", line_index=1),
            supplier_name=supplier,
            line=_line(net),
        )
        for i, (supplier, net) in enumerate(pairs, start=1)
    )


def _reconciled(
    bound: tuple[BoundLine, ...], supplier: str | None = BUDGETED
) -> ReconciledBudgetLine:
    budget_line = _budget_line(supplier)
    return ReconciledBudgetLine(
        budget_line=budget_line,
        billed=bound,
        supplier_excesses=supplier_excesses(budget_line, bound),
    )


def _only_finding(*pairs: tuple[str, str], supplier: str | None = BUDGETED):
    """The single Money Finding one Budget Line billed like this produces."""
    findings = money_findings((_reconciled(_bound(*pairs), supplier),), ())
    assert len(findings) == 1, findings
    return findings[0]


def test_supplier_that_billed_to_budget_is_involved_but_not_implicated() -> None:
    """The whole point: Costa Bay billed 25 x 400 exactly, Aurora billed again."""
    finding = _only_finding((BUDGETED, "10000"), (OTHER, "11000"))
    assert finding.involved_suppliers == (OTHER, BUDGETED)
    assert finding.implicated_suppliers == (OTHER,)


def test_excesses_sum_to_the_lines_own_difference() -> None:
    """What makes the memo column exact rather than indicative."""
    bound = _bound((BUDGETED, "10000"), (OTHER, "11000"))
    excesses = supplier_excesses(_budget_line(), bound)
    billed = sum(e.billed_net for e in excesses)
    assert sum(e.excess for e in excesses) == billed - _budget_line().net_amount


def test_excesses_close_when_a_supplier_under_billed() -> None:
    """Signed, so the identity holds downwards too — see CONTEXT, Supplier Excess."""
    bound = _bound((BUDGETED, "9000"), (OTHER, "11000"))
    excesses = supplier_excesses(_budget_line(), bound)
    assert [e.excess for e in excesses] == [Decimal("11000"), Decimal("-1000")]
    assert sum(e.excess for e in excesses) == Decimal("20000") - Decimal("10000")


def test_every_supplier_that_overbilled_is_implicated() -> None:
    """Implication is evidence, not a presumption of innocence for the budgeted one."""
    finding = _only_finding((BUDGETED, "12000"), (OTHER, "11000"))
    assert finding.implicated_suppliers == (OTHER, BUDGETED)


def test_a_line_naming_no_supplier_is_unattributed() -> None:
    """The Offer recorded no expectation, so no departure from one can be shown."""
    bound = _bound((BUDGETED, "10000"), (OTHER, "11000"))
    assert supplier_excesses(_budget_line(supplier=None), bound) == ()
    finding = _only_finding((BUDGETED, "10000"), (OTHER, "11000"), supplier=None)
    assert finding.implicated_suppliers is UNATTRIBUTED
    assert finding.involved_suppliers == (OTHER, BUDGETED)


def test_nobody_is_implicated_when_the_budgeted_supplier_under_bills() -> None:
    """The third state: the Budget named a Supplier, and it billed under."""
    finding = _only_finding((BUDGETED, "9000"))
    assert finding.involved_suppliers == (BUDGETED,)
    assert finding.implicated_suppliers == ()


def test_an_unbudgeted_line_implicates_the_supplier_that_billed_it() -> None:
    """No Budget Line to depart from, so everything billed is the excess."""
    (finding,) = money_findings((), _bound((OTHER, "11000")))
    assert finding.involved_suppliers == (OTHER,)
    assert finding.implicated_suppliers == (OTHER,)


def test_integrity_findings_carry_no_implication() -> None:
    """Implication is an arithmetic judgement; an Integrity Finding names no culprit."""
    from billsniff.domain import IntegrityFinding

    assert not hasattr(IntegrityFinding, "implicated_suppliers")
    assert hasattr(MoneyFinding, "implicated_suppliers")


@pytest.mark.parametrize(
    ("bound", "expected"),
    [
        (((BUDGETED, "10000"), (OTHER, "11000")), "billed to Budget"),
        (((BUDGETED, "12000"), (OTHER, "11000")), "billed by 2 Suppliers ("),
    ],
)
def test_cross_supplier_summary_only_apportions_when_the_data_does(
    bound: tuple[tuple[str, str], ...], expected: str
) -> None:
    """Neutral wording when every Supplier overbilled; named when one is clear."""
    from billsniff.reconciliation.findings.money import _attribution

    b = _bound(*bound)
    budget_line = _budget_line()
    text = _attribution(
        ReconciledBudgetLine(
            budget_line=budget_line,
            billed=b,
            supplier_excesses=supplier_excesses(budget_line, b),
        )
    )
    assert expected in text
