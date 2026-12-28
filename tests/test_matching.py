"""Matching: hybrid recall, deterministic confirmation, escalation."""

from __future__ import annotations

from decimal import Decimal

from billsniff.domain import Budget, BudgetLine, Invoice, InvoiceLine
from billsniff.ingest.budget import parse_budget
from billsniff.ingest.extract import parse_invoice
from billsniff.matching import match
from eval.scorers.matching import score_matching


def _budget_line(line_id, name, price, qty=1):
    return BudgetLine(
        line_id=line_id,
        name=name,
        quantity=Decimal(qty),
        unit_price_net=Decimal(price),
        unit_price_gross=Decimal(price),
        vat_rate=Decimal(10),
    )


def _invoice(descriptions_prices, invoice_id="INV-1", supplier="S"):
    lines = tuple(
        InvoiceLine(
            description=d,
            quantity=Decimal(1),
            unit_price=Decimal(p),
            vat_rate=Decimal(10),
            net_amount=Decimal(p),
        )
        for d, p in descriptions_prices
    )
    return Invoice(
        invoice_id=invoice_id,
        supplier_name=supplier,
        lines=lines,
        stated_subtotal_net=sum(ln.net_amount for ln in lines),
        stated_vat_by_rate=(),
        stated_total_gross=sum(ln.net_amount for ln in lines),
    )


def test_discriminative_token_escalates_never_binds():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-double", "Hotel double room, 16-18 Jun", 1600),),
    )
    result = match(budget, [_invoice([("Hotel single room, 16-18 Jun", 1250)])])
    assert result.matches == ()
    assert len(result.needs_review) == 1


def test_unlisted_discriminative_word_still_escalates():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-king", "King room, 16-18 Jun", 1600),),
    )
    result = match(budget, [_invoice([("Queen room, 16-18 Jun", 1250)])])
    assert result.matches == ()
    assert len(result.needs_review) == 1


def test_same_price_rivals_escalate():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(
            _budget_line("bl-single", "Hotel single room, 16-18 Jun", 1400),
            _budget_line("bl-double", "Hotel double room, 16-18 Jun", 1400),
        ),
    )
    result = match(budget, [_invoice([("Hotel single room, 16-18 Jun", 1400)])])
    assert result.matches == ()
    assert len(result.needs_review) == 1


def test_differently_worded_description_binds():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-transfer", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(
        budget, [_invoice([("Airport transfer, coach - arrival 16 Jun", 2500)])]
    )
    assert [m.budget_line_id for m in result.matches] == ["bl-transfer"]


def test_under_specified_reference_escalates_instead_of_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(
            _budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),
            _budget_line("bl-minibus", "Airport transfer, minibus", 3000, qty=2),
        ),
    )
    result = match(budget, [_invoice([("Transfer", 3000)])])
    assert result.matches == ()
    assert result.unbudgeted == ()
    assert len(result.needs_review) == 1


def test_novel_line_below_floor_stays_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(budget, [_invoice([("Waiting time at airport, coach", 500)])])
    assert result.matches == ()
    assert result.needs_review == ()
    assert len(result.unbudgeted) == 1


def test_bare_room_reference_escalates():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-room", "Hotel single room, 16-18 Jun", 1250, qty=10),),
    )
    result = match(budget, [_invoice([("Room", 1250)])])
    assert result.matches == ()
    assert result.unbudgeted == ()
    assert len(result.needs_review) == 1


def test_partial_room_reference_escalates():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-room", "Hotel single room, 16-18 Jun", 1250, qty=10),),
    )
    result = match(budget, [_invoice([("Single room", 1250)])])
    assert result.matches == ()
    assert result.unbudgeted == ()
    assert len(result.needs_review) == 1


def test_bare_coach_reference_escalates():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(budget, [_invoice([("Coach", 2500)])])
    assert result.matches == ()
    assert result.unbudgeted == ()
    assert len(result.needs_review) == 1


def test_dinner_reference_escalates():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-dinner", "Welcome dinner", 600, qty=10),),
    )
    result = match(budget, [_invoice([("Dinner", 600)])])
    assert result.matches == ()
    assert result.unbudgeted == ()
    assert len(result.needs_review) == 1


def test_late_checkout_with_date_stays_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(budget, [_invoice([("Late checkout, 18 Jun", 150)])])
    assert result.matches == ()
    assert result.needs_review == ()
    assert len(result.unbudgeted) == 1


def test_service_charge_stays_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(budget, [_invoice([("Service charge", 80)])])
    assert result.matches == ()
    assert result.needs_review == ()
    assert len(result.unbudgeted) == 1


def test_fuel_surcharge_stays_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    result = match(budget, [_invoice([("Fuel surcharge", 60)])])
    assert result.matches == ()
    assert result.needs_review == ()
    assert len(result.unbudgeted) == 1


def test_genuinely_novel_ancillary_fees_stay_unbudgeted():
    budget = Budget(
        offer_id="1",
        currency="NOK",
        participant_count=10,
        lines=(_budget_line("bl-coach", "Airport transfer, coach", 2500, qty=4),),
    )
    for description, price in [("Parking permit", 45), ("Excess baggage fee", 80)]:
        result = match(budget, [_invoice([(description, price)])])
        assert result.matches == (), description
        assert result.needs_review == (), description
        assert len(result.unbudgeted) == 1, description


def test_golden_pairings_recovered_with_zero_false_auto_matches(
    offer_json, canonical_invoices, expected_findings
):
    budget = parse_budget(offer_json)
    invoices = [parse_invoice(raw) for raw in canonical_invoices]
    result = match(budget, invoices)
    metrics = score_matching(result, expected_findings["known_pairings"])
    assert metrics["false_auto_matches"] == 0
    assert metrics["recall"] == 1.0
    assert metrics["precision"] == 1.0
    assert result.needs_review == ()
