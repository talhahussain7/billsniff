"""The sample event's own answers must be internally consistent."""

import json
from decimal import Decimal

import pytest

from billsniff.config import SAMPLE_DIR


def load(name: str) -> dict:
    return json.loads((SAMPLE_DIR / name).read_text())


@pytest.mark.parametrize(
    "name", ["canonical/CBH-2026-0148.json", "canonical/ATS-2026-0311.json"]
)
def test_canonical_invoice_foots_to_stated_totals(name: str) -> None:
    inv = load(name)
    lines = inv["lines"]
    for line in lines:
        assert Decimal(line["quantity"]) * Decimal(line["unit_price"]) == Decimal(
            line["net_amount"]
        )
    assert sum(Decimal(line["net_amount"]) for line in lines) == Decimal(
        inv["stated_subtotal_net"]
    )
    total_vat = Decimal("0")
    for bucket in inv["stated_vat_breakdown"]:
        base = sum(
            Decimal(line["net_amount"])
            for line in lines
            if line["vat_percentage"] == bucket["vat_percentage"]
        )
        assert base == Decimal(bucket["base"])
        assert base * Decimal(bucket["vat_percentage"]) / 100 == Decimal(
            bucket["vat_amount"]
        )
        total_vat += Decimal(bucket["vat_amount"])
    assert Decimal(inv["stated_subtotal_net"]) + total_vat == Decimal(
        inv["stated_total"]
    )


def test_attribution_invariant_arithmetic() -> None:
    golden = load("expected_findings.json")
    inv = golden["attribution_invariant"]
    money = sum(
        Decimal(f["impact"]) for f in golden["findings"] if f["kind"] == "money"
    )
    not_invoiced = sum(
        Decimal(f["exposure"])
        for f in golden["findings"]
        if f["finding_class"] == "NOT_INVOICED"
    )
    assert money == Decimal(inv["sum_money_findings"]) == Decimal("27550.00")
    assert not_invoiced == Decimal(inv["sum_not_invoiced"]) == Decimal("4500.00")
    assert (
        money + Decimal(inv["sum_needs_review_net"]) - not_invoiced
        == Decimal(inv["variance"])
        == Decimal("23050.00")
    )

    budget = load("budget.json")
    net_budgeted = sum(
        Decimal(line["offer_quantity"]) * Decimal(line["in_price_excl_vat"])
        for line in budget["lines"]
    )
    net_invoiced = Decimal(
        load("canonical/CBH-2026-0148.json")["stated_subtotal_net"]
    ) + Decimal(load("canonical/ATS-2026-0311.json")["stated_subtotal_net"])
    assert net_budgeted == Decimal(inv["net_budgeted"])
    assert net_invoiced == Decimal(inv["net_invoiced"])
    assert net_invoiced - net_budgeted == Decimal(inv["variance"])


def test_known_pairings_cover_every_invoice_line() -> None:
    golden = load("expected_findings.json")
    pairings = golden["known_pairings"]
    budget_ids = {line["consumer_line_id"] for line in load("budget.json")["lines"]}
    invoice_line_ids = {
        line["line_id"]
        for name in ("canonical/CBH-2026-0148.json", "canonical/ATS-2026-0311.json")
        for line in load(name)["lines"]
    }
    assert set(pairings) == invoice_line_ids
    assert {v for v in pairings.values() if v is not None} <= budget_ids
