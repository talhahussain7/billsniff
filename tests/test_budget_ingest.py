"""Reading the budget file."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from billsniff.ingest.budget import BudgetParseError, load_budget, parse_budget


def test_fixture_parses_into_budget(offer_json: Any) -> None:
    budget = parse_budget(offer_json)
    assert budget.offer_id == "1042"
    assert budget.currency == "NOK"
    assert budget.participant_count == 20
    assert len(budget.lines) == 9


def test_string_quantities_and_prices_become_exact_decimals(offer_json: Any) -> None:
    budget = parse_budget(offer_json)
    single_room = budget.lines[0]
    assert single_room.quantity == Decimal("40")
    assert single_room.unit_price_net == Decimal("1250.0000")
    assert single_room.unit_price_gross == Decimal("1375.0000")
    assert single_room.vat_rate == Decimal("10.00")
    assert single_room.net_amount == Decimal("50000")
    for line in budget.lines:
        assert isinstance(line.quantity, Decimal)
        assert isinstance(line.unit_price_net, Decimal)
        assert not isinstance(line.unit_price_net, float)


def test_missing_period_is_normal(offer_json: Any) -> None:
    budget = parse_budget(offer_json)
    by_name = {line.name: line for line in budget.lines}
    with_period = by_name["Hotel single room, 16-18 Jun"]
    assert with_period.period_start == date(2026, 6, 16)
    assert with_period.period_end == date(2026, 6, 18)
    without_period = by_name["Conference room, full day"]
    assert without_period.period_start is None
    assert without_period.period_end is None


def test_supplier_name_and_participant_count_carried_through(offer_json: Any) -> None:
    budget = parse_budget(offer_json)
    assert budget.participant_count == 20
    assert all(
        line.supplier_name == "Costa Bay Hotel & Convention Centre"
        for line in budget.lines
    )


def test_load_budget_reads_fixture_from_disk(sample_dir: Any) -> None:
    budget = load_budget(sample_dir / "budget.json")
    assert budget.offer_id == "1042"
    assert budget.net_total == Decimal("136500")


def test_missing_top_level_key_raises(offer_json: Any) -> None:
    broken = dict(offer_json)
    del broken["number_of_persons"]
    with pytest.raises(BudgetParseError, match="number_of_persons"):
        parse_budget(broken)


def test_non_decimal_quantity_raises(offer_json: Any) -> None:
    broken = dict(offer_json)
    broken["lines"] = [dict(offer_json["lines"][0], offer_quantity="forty")]
    with pytest.raises(BudgetParseError, match="offer_quantity"):
        parse_budget(broken)
