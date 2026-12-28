"""Prints a finished reconciliation to the terminal."""

from __future__ import annotations

from decimal import Decimal

import click

from billsniff.cli.formatting import label, section, signed, table, truncate
from billsniff.domain import (
    FINDING_LABELS,
    Budget,
    IntegrityFinding,
    MoneyFinding,
    ReconciliationResult,
)
from billsniff.formatting import money, qty
from billsniff.pipeline import PipelineResult


def _operand(key: str, value: Decimal) -> str:
    return f"{key}={qty(value) if key.endswith('quantity') else money(value)}"


def _print_totals(budget: Budget, result: ReconciliationResult) -> None:
    click.echo(f"\nOffer {click.style(budget.offer_id, bold=True)}")
    click.echo(f"Currency {budget.currency}, net of VAT")
    click.echo(f"Budgeted: {money(budget.net_total)}")
    click.echo(f"Invoiced: {money(budget.net_total + result.variance)}")
    click.echo(f"Variance: {signed(money(result.variance, sign=True))}")


def _print_money_findings(findings: tuple[MoneyFinding, ...]) -> None:
    section("Findings, largest first")
    if not findings:
        click.echo("  none")
        return
    width = max(len(FINDING_LABELS[f.finding_class]) for f in findings)
    for finding in findings:
        impact = signed(f"{money(finding.impact, sign=True):>12}")
        name = label(FINDING_LABELS[finding.finding_class].ljust(width))
        click.echo(f"  {impact}  {name}  {finding.summary}")
        arithmetic = "  ".join(_operand(k, v) for k, v in finding.operands)
        if arithmetic:
            click.echo(" " * (18 + width) + arithmetic)


def _print_integrity_findings(findings: tuple[IntegrityFinding, ...]) -> None:
    if not findings:
        return
    section("Also worth checking")
    for finding in findings:
        name = label(FINDING_LABELS[finding.finding_class])
        click.echo(f"  {name}: {finding.summary}")


def _print_needs_review(outcome: PipelineResult) -> None:
    by_id = {invoice.invoice_id: invoice for invoice in outcome.invoices}
    rows = []
    for ref in outcome.result.needs_review:
        line = by_id[ref.invoice_id].lines[ref.line_index - 1]
        rows.append(
            (ref.invoice_id, truncate(line.description), money(line.net_amount))
        )
    section("Needs review")
    table(("Invoice", "Line", "Net"), rows)


def _print_left_out(outcome: PipelineResult) -> None:
    result = outcome.result
    rows = [
        (invoice_id, "Its own totals do not add up")
        for invoice_id in result.quarantined_invoice_ids
    ]
    rows += [
        (e.invoice_id, f"{FINDING_LABELS[e.finding_class]}: {e.reason}")
        for e in result.excluded
    ]
    rows += [(o.source.name, truncate(o.failure or "")) for o in outcome.failed]
    section("Left out of every figure above")
    table(("Invoice", "Reason"), rows)


def print_result(budget: Budget, outcome: PipelineResult) -> None:
    """Print the totals, the findings and everything that was set aside."""
    _print_totals(budget, outcome.result)
    _print_money_findings(outcome.result.money_findings)
    _print_integrity_findings(outcome.result.integrity_findings)
    _print_needs_review(outcome)
    _print_left_out(outcome)
