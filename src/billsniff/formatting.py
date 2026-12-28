"""Number formatting, shared by every layer that renders a figure for a human."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def money(value: Decimal, currency: str = "", sign: bool = False) -> str:
    """Format ``value`` as ``1 234 NOK`` with grouped thousands."""
    rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    is_whole = rounded == rounded.to_integral_value()
    digits = f"{abs(rounded):,.{0 if is_whole else 2}f}".replace(",", " ")
    prefix = "-" if value < 0 else ("+" if sign and value > 0 else "")
    suffix = f" {currency}" if currency else ""
    return f"{prefix}{digits}{suffix}"


def qty(value: Decimal) -> str:
    """Format a quantity, dropping a trailing ``.00``."""
    rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return str(
        rounded.to_integral_value()
        if rounded == rounded.to_integral_value()
        else rounded
    )
