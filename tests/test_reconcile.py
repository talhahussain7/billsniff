""": the golden reconciliation, the Attribution Invariant, and purity."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from decimal import Decimal

import pytest

from billsniff.domain import (
    Budget,
    BudgetLine,
    IntegrityFinding,
    Invoice,
    InvoiceLine,
    MoneyFinding,
)
from billsniff.ingest.budget import parse_budget
from billsniff.ingest.extract import parse_invoice
from billsniff.reconciliation import AttributionInvariantError, reconcile


@pytest.fixture(scope="module")
def golden(offer_json, canonical_invoices):
    budget = parse_budget(offer_json)
    invoices = [parse_invoice(raw) for raw in canonical_invoices]
    return budget, invoices, reconcile(budget, invoices)


def _ref_id(ref):
    return f"{ref.invoice_id}:{ref.line_index}"


def test_golden_exact_match(golden, expected_findings):
    _, _, result = golden
    expected = expected_findings["findings"]

    exp_money = {
        (
            e["finding_class"],
            Decimal(e["impact"]),
            e["budget_line_id"],
            frozenset(e["invoice_line_ids"]),
        )
        for e in expected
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
    assert got_money == exp_money

    exp_integrity = {
        (e["finding_class"], e["budget_line_id"], frozenset(e["invoice_line_ids"]))
        for e in expected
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
    assert got_integrity == exp_integrity


def test_golden_vat_mismatch_detail(golden, expected_findings):
    _, _, result = golden
    (vat,) = [
        f
        for f in result.integrity_findings
        if str(f.finding_class) == "VAT_RATE_MISMATCH"
    ]
    (expected_vat,) = [
        e
        for e in expected_findings["findings"]
        if e["finding_class"] == "VAT_RATE_MISMATCH"
    ]
    assert {
        (m.budget_line_id, m.budget_rate, m.billed_rate) for m in vat.rate_mismatches
    } == {
        (m["budget_line_id"], Decimal(m["budget_rate"]), Decimal(m["billed_rate"]))
        for m in expected_vat["rate_mismatches"]
    }


def test_golden_variance_and_invariant_figures(golden, expected_findings):
    _, _, result = golden
    identity = expected_findings["attribution_invariant"]
    assert result.variance == Decimal(identity["variance"])
    assert sum(f.impact for f in result.money_findings) == Decimal(
        identity["sum_money_findings"]
    )
    assert result.needs_review == ()
    assert result.quarantined_invoice_ids == ()


def test_not_invoiced_is_exposure_never_a_saving(golden):
    _, _, result = golden
    (finding,) = [
        f for f in result.integrity_findings if str(f.finding_class) == "NOT_INVOICED"
    ]
    assert isinstance(finding, IntegrityFinding)
    assert finding.context_amount == Decimal("4500.00")
    assert not hasattr(finding, "impact")
    with pytest.raises(ValueError):
        replace(finding, context_amount=Decimal("-1"))


def test_findings_ordered_by_absolute_impact(golden):
    _, _, result = golden
    impacts = [abs(f.impact) for f in result.findings if isinstance(f, MoneyFinding)]
    assert impacts == sorted(impacts, reverse=True)
    kinds = [isinstance(f, MoneyFinding) for f in result.findings]
    assert kinds == sorted(kinds, reverse=True)


def test_invariant_raises_when_a_finding_is_removed(golden, monkeypatch):
    budget, invoices, _ = golden
    import billsniff.reconciliation as core

    original = core.money_findings

    def drop_one(*args, **kwargs):
        return original(*args, **kwargs)[1:]

    monkeypatch.setattr(core, "money_findings", drop_one)
    with pytest.raises(AttributionInvariantError):
        core.reconcile(budget, invoices)


def _tiny_budget(**overrides):
    line = BudgetLine(
        line_id="bl-1",
        name="Conference room, full day",
        quantity=Decimal(2),
        unit_price_net=Decimal(8000),
        unit_price_gross=Decimal(8800),
        vat_rate=Decimal(10),
        supplier_name="Costa Bay Hotel & Convention Centre",
    )
    defaults = dict(offer_id="1", currency="NOK", participant_count=10, lines=(line,))
    return Budget(**{**defaults, **overrides})


def _invoice(lines, invoice_id="INV-1", supplier="Costa Bay Hotel & Convention Centre"):
    subtotal = sum(ln.net_amount for ln in lines)
    by_rate: dict[Decimal, Decimal] = {}
    for ln in lines:
        by_rate[ln.vat_rate] = by_rate.get(ln.vat_rate, Decimal(0)) + ln.net_amount
    vat = sum(base * rate / 100 for rate, base in by_rate.items())
    return Invoice(
        invoice_id=invoice_id,
        supplier_name=supplier,
        lines=tuple(lines),
        stated_subtotal_net=subtotal,
        stated_vat_by_rate=tuple(
            (rate, base, base * rate / 100) for rate, base in by_rate.items()
        ),
        stated_total_gross=subtotal + vat,
        participant_count=10,
    )


def test_decomposition_sums_to_net_difference():
    budget = _tiny_budget()
    line = InvoiceLine(
        description="Conference room, full day",
        quantity=Decimal(3),
        unit_price=Decimal(8100),
        vat_rate=Decimal(10),
        net_amount=Decimal(24300),
    )
    result = reconcile(budget, [_invoice([line])])
    by_class = {str(f.finding_class): f.impact for f in result.money_findings}
    assert by_class["QUANTITY_VARIANCE"] == Decimal("8000.00")
    assert by_class["PRICE_VARIANCE"] == Decimal("300.00")
    assert sum(by_class.values()) == line.net_amount - budget.lines[0].net_amount
    assert result.variance == Decimal("8300.00")


def test_sub_floor_delta_suppressed_after_invariant():
    budget = _tiny_budget()
    line = InvoiceLine(
        description="Conference room, full day",
        quantity=Decimal(2),
        unit_price=Decimal("8000.20"),
        vat_rate=Decimal(10),
        net_amount=Decimal("16000.40"),
    )
    result = reconcile(budget, [_invoice([line])])
    assert result.variance == Decimal("0.40")
    assert result.money_findings == ()


def test_quarantined_invoice_contributes_nothing():
    budget = _tiny_budget()
    line = InvoiceLine(
        description="Conference room, full day",
        quantity=Decimal(2),
        unit_price=Decimal(8000),
        vat_rate=Decimal(10),
        net_amount=Decimal(16000),
    )
    broken = replace(_invoice([line]), stated_subtotal_net=Decimal(99999))
    result = reconcile(budget, [broken])
    assert result.quarantined_invoice_ids == ("INV-1",)
    assert result.variance == Decimal(-16000)
    assert result.money_findings == ()
    classes = [str(f.finding_class) for f in result.findings]
    assert "EXTRACTION_QUARANTINED" in classes
    assert "NOT_INVOICED" in classes


def test_a_reconciled_budget_line_exists_for_every_budget_line(golden):
    """Including the one nothing was billed against. No lookup can miss."""
    budget, _, result = golden
    assert [r.line_id for r in result.reconciled_lines] == [
        line.line_id for line in budget.lines
    ]
    unbilled = [r for r in result.reconciled_lines if not r.is_billed]
    assert [r.budget_line.name for r in unbilled] == ["Welcome drinks, 16 Jun"]
    (exposure,) = unbilled
    assert exposure.billed_net == Decimal(0)
    assert exposure.billed_quantity == Decimal(0)
    assert exposure.net_difference == -exposure.budget_line.net_amount


def test_reconciled_lines_carry_the_comparison_the_findings_were_built_from(golden):
    """Derived money on the line reproduces each Money Finding's own operands."""
    _, _, result = golden
    by_line = {r.line_id: r for r in result.reconciled_lines}
    for finding in result.money_findings:
        if finding.budget_line_id is None:
            continue
        reconciled = by_line[finding.budget_line_id]
        operands = dict(finding.operands)
        if "billed_net" in operands:
            assert reconciled.billed_net == operands["billed_net"]
        if "billed_quantity" in operands:
            assert reconciled.billed_quantity == operands["billed_quantity"]


def test_supplier_excesses_close_over_every_reconciled_line(golden):
    """The identity the per-Supplier attribution rests on, over the golden Event."""
    _, _, result = golden
    for reconciled in result.reconciled_lines:
        if not reconciled.supplier_excesses:
            continue
        total = sum((e.excess for e in reconciled.supplier_excesses), Decimal(0))
        assert total == reconciled.net_difference, reconciled.budget_line.name


def test_no_import_path_from_reconciliation_to_gateways(golden):
    code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from billsniff.ingest.budget import load_budget\n"
        "from billsniff.ingest.extract import parse_invoice\n"
        "from billsniff.reconciliation import reconcile\n"
        "from billsniff.config import SAMPLE_DIR\n"
        "budget = load_budget(SAMPLE_DIR / 'budget.json')\n"
        "invoices = [parse_invoice(json.loads(p.read_text()))\n"
        "            for p in sorted((SAMPLE_DIR / 'canonical').glob('*.json'))]\n"
        "reconcile(budget, invoices)\n"
        "banned = [m for m in sys.modules if m.startswith('billsniff.gateways')]\n"
        "assert not banned, banned\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_money_finding_carries_the_excesses_of_its_budget_line(golden):
    """The rollup reads the excesses off the Finding, never re-joins."""
    _, _, result = golden
    by_line = {r.line_id: r for r in result.reconciled_lines}
    for finding in result.money_findings:
        if finding.budget_line_id is None:
            continue
        expected = by_line[finding.budget_line_id].supplier_excesses
        assert finding.supplier_excesses == expected, finding.summary


def test_an_unbudgeted_line_carries_its_whole_billing_as_excess(golden):
    """Nothing was agreed, so everything billed is the biller's excess."""
    _, _, result = golden
    unbudgeted = [
        f for f in result.money_findings if str(f.finding_class) == "UNBUDGETED_LINE"
    ]
    assert unbudgeted
    for finding in unbudgeted:
        (excess,) = finding.supplier_excesses
        assert excess.supplier_name == finding.involved_suppliers[0]
        assert excess.budgeted_net == Decimal(0)
        assert excess.excess == finding.impact


def test_a_rate_mismatch_names_its_budget_line(golden):
    """Self-sufficient: the report states the line's name without the Budget."""
    budget, _, result = golden
    names = {line.line_id: line.name for line in budget.lines}
    mismatches = [m for f in result.integrity_findings for m in f.rate_mismatches]
    assert mismatches
    for mismatch in mismatches:
        assert mismatch.budget_line_name == names[mismatch.budget_line_id]


def test_an_unbilled_line_carries_its_budgeted_net_as_outstanding_exposure(golden):
    """The unbilled predicate has one home: a Budget Line nobody billed is exposure."""
    _, _, result = golden
    exposure = {
        r.budget_line.name: r.not_invoiced_net
        for r in result.reconciled_lines
        if r.not_invoiced_net
    }
    assert exposure == {"Welcome drinks, 16 Jun": Decimal("4500.00")}
    billed = [r for r in result.reconciled_lines if r.is_billed]
    assert all(r.not_invoiced_net == Decimal(0) for r in billed)
