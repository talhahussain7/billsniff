"""Reporting floor and ranking."""

from __future__ import annotations

from billsniff.config import REPORTING_FLOOR
from billsniff.domain import Finding, IntegrityFinding, MoneyFinding


def rank_and_floor(
    money: list[MoneyFinding], integrity: list[IntegrityFinding]
) -> tuple[Finding, ...]:
    """Money Findings by absolute impact, floored; Integrity Findings after."""
    kept = [f for f in money if abs(f.impact) >= REPORTING_FLOOR]
    kept.sort(key=lambda f: abs(f.impact), reverse=True)
    return (*kept, *integrity)
