"""Read the Offer JSON export into a Budget."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from billsniff.domain import Budget, BudgetLine


class BudgetParseError(ValueError):
    """The Offer export is malformed and no Budget can be built from it."""


def _decimal(raw: Any, field: str, line_id: str) -> Decimal:
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite():
        raise BudgetParseError(
            f"line {line_id!r}: {field} is not a decimal number: {raw!r}"
        )
    return value


def _optional_date(raw: Any, field: str, line_id: str) -> date | None:
    if raw is None:
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise BudgetParseError(
            f"line {line_id!r}: {field} is not an ISO date: {raw!r}"
        ) from exc


def parse_budget(raw: Any) -> Budget:
    """Build a Budget from a decoded Offer JSON export."""
    if not isinstance(raw, dict):
        raise BudgetParseError("Offer export must be a JSON object")
    try:
        offer_id = str(raw["offer_id"])
        currency = str(raw["currency"])
        participant_count = int(raw["number_of_persons"])
        raw_lines = raw["lines"]
    except KeyError as exc:
        raise BudgetParseError(f"Offer export missing key: {exc}") from exc
    except (TypeError, ValueError) as exc:
        raise BudgetParseError(
            f"number_of_persons is not a whole number: {raw['number_of_persons']!r}"
        ) from exc
    if not isinstance(raw_lines, list):
        raise BudgetParseError("Offer export: lines must be a list")

    lines: list[BudgetLine] = []
    seen: set[str] = set()
    for position, entry in enumerate(raw_lines, start=1):
        if not isinstance(entry, dict):
            raise BudgetParseError(f"Budget Line {position} is not a JSON object")
        line_id = str(entry.get("consumer_line_id") or "")
        if not line_id:
            raise BudgetParseError(f"Budget Line {position} has no consumer_line_id")
        if line_id in seen:
            raise BudgetParseError(f"consumer_line_id {line_id!r} is used twice")
        seen.add(line_id)
        try:
            lines.append(
                BudgetLine(
                    line_id=line_id,
                    name=str(entry["name"]),
                    quantity=_decimal(
                        entry["offer_quantity"], "offer_quantity", line_id
                    ),
                    unit_price_net=_decimal(
                        entry["in_price_excl_vat"], "in_price_excl_vat", line_id
                    ),
                    unit_price_gross=_decimal(
                        entry["in_price_incl_vat"], "in_price_incl_vat", line_id
                    ),
                    vat_rate=_decimal(
                        entry["vat_percentage"], "vat_percentage", line_id
                    ),
                    supplier_name=entry.get("supplier_name"),
                    period_start=_optional_date(
                        entry.get("period_start"), "period_start", line_id
                    ),
                    period_end=_optional_date(
                        entry.get("period_end"), "period_end", line_id
                    ),
                )
            )
        except KeyError as exc:
            raise BudgetParseError(f"line {line_id!r} missing key: {exc}") from exc

    return Budget(
        offer_id=offer_id,
        currency=currency,
        participant_count=participant_count,
        lines=tuple(lines),
        offer_reference=raw.get("offer_reference"),
    )


def load_budget(path: Path) -> Budget:
    """Read an Offer JSON export from disk and parse it into a Budget."""
    with path.open(encoding="utf-8") as handle:
        return parse_budget(json.load(handle))
