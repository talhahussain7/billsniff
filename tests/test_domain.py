"""The two structural constraints of the Finding taxonomy."""

from __future__ import annotations

import dataclasses
from decimal import Decimal

import pytest

from billsniff.domain import (
    IntegrityFinding,
    IntegrityFindingClass,
    MoneyFinding,
    MoneyFindingClass,
    ReconciliationResult,
    SupplierExcess,
)


def test_integrity_finding_has_no_impact_field() -> None:
    fields = {f.name for f in dataclasses.fields(IntegrityFinding)}
    assert "impact" not in fields
    with pytest.raises(TypeError):
        IntegrityFinding(  # type: ignore[call-arg]
            finding_class=IntegrityFindingClass.SUPPLIER_MISMATCH,
            summary="wrong supplier",
            impact=Decimal("100"),
        )


def test_not_invoiced_cannot_carry_negative_amount() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        IntegrityFinding(
            finding_class=IntegrityFindingClass.NOT_INVOICED,
            summary="never billed",
            context_amount=Decimal("-4500"),
        )
    ok = IntegrityFinding(
        finding_class=IntegrityFindingClass.NOT_INVOICED,
        summary="never billed",
        context_amount=Decimal("4500"),
    )
    assert ok.context_amount == Decimal("4500")


def test_result_partitions_findings_by_class() -> None:
    money = MoneyFinding(
        finding_class=MoneyFindingClass.PRICE_VARIANCE,
        impact=Decimal("-250"),
        summary="cheaper than agreed",
        involved_suppliers=("Costa Bay Hotel & Convention Centre",),
        implicated_suppliers=(),
        supplier_excesses=(
            SupplierExcess(
                supplier_name="Costa Bay Hotel & Convention Centre",
                billed_net=Decimal("15750"),
                budgeted_net=Decimal("16000"),
            ),
        ),
    )
    integrity = IntegrityFinding(
        finding_class=IntegrityFindingClass.HEADCOUNT_MISMATCH,
        summary="20 budgeted, 25 stated",
    )
    result = ReconciliationResult(
        findings=(money, integrity),
        reconciled_lines=(),
        needs_review=(),
        quarantined_invoice_ids=(),
    )
    assert result.money_findings == (money,)
    assert result.integrity_findings == (integrity,)
