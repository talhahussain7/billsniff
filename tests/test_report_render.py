"""The report template renders against a strict environment."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from jinja2 import UndefinedError

from billsniff.formatting import money, qty
from billsniff.ingest.budget import parse_budget
from billsniff.ingest.extract import parse_invoice
from billsniff.reconciliation import reconcile
from billsniff.reporting.pdf import render_report_html
from billsniff.reporting.viewmodel import NeedsReviewRow, build_view

FAILURES = [
    {"source": "/invoices/INV-2024-9999.pdf", "failure": "no text layer"},
]


@pytest.fixture(scope="module")
def golden(offer_json, canonical_invoices):
    budget = parse_budget(offer_json)
    invoices = [parse_invoice(raw) for raw in canonical_invoices]
    return budget, invoices, reconcile(budget, invoices)


@pytest.fixture(scope="module")
def view(golden):
    budget, invoices, result = golden
    return build_view(budget, invoices, result, [])


def test_golden_event_renders_end_to_end(golden, view):
    """The whole report renders, and its headline figures are the result's."""
    budget, _, result = golden
    html = render_report_html(view)

    budgeted = budget.net_total
    invoiced = budgeted + result.variance
    assert html.lstrip().startswith("<!doctype html>")
    for figure in (
        money(budgeted, budget.currency),
        money(invoiced, budget.currency),
        money(result.variance, budget.currency, sign=True),
        money(result.variance, sign=True),
    ):
        assert figure in html


class _Missing:
    """A section that has lost one field, standing in for a renamed one."""

    def __init__(self, section: object, missing: str) -> None:
        self._section = section
        self._missing = missing

    def __getattr__(self, name: str) -> object:
        if name == self._missing:
            raise AttributeError(name)
        return getattr(self._section, name)


def test_a_missing_field_fails_the_render(view):
    """A name the template reads is not optional — dropping it raises."""
    without_variance = replace(view, header=_Missing(view.header, "variance_text"))

    with pytest.raises(UndefinedError, match="variance_text"):
        render_report_html(without_variance)


def test_extraction_failures_are_shown_with_their_reason(golden):
    """A document that never became an Invoice is evidenced, not just counted."""
    budget, invoices, result = golden
    html = render_report_html(build_view(budget, invoices, result, FAILURES))

    assert "INV-2024-9999.pdf" in html
    assert "no text layer" in html


def test_quarantine_count_equals_the_evidenced_items(golden):
    """Every item the count claims is shown, and nothing is shown twice."""
    budget, invoices, result = golden
    view = build_view(budget, invoices, result, FAILURES)

    assert view.evidence.quarantined_count == len(view.evidence.quarantine_rows)
    assert view.evidence.quarantined_count == len(result.quarantined_invoice_ids) + len(
        FAILURES
    )


def test_branches_the_golden_event_does_not_reach_still_render(view):
    """Strictness only protects a branch that runs, so run the quiet ones too."""
    narration = "One Supplier billed above what was agreed with them."
    stressed = replace(
        view,
        header=replace(view.header, narration=narration),
        rollup=replace(view.rollup, has_unattributed_shared=True),
        evidence=replace(
            view.evidence,
            needs_review_rows=(
                NeedsReviewRow(
                    ref="INV-0148 #9",
                    supplier="Pluss Bar & Hotell",
                    description="Late-night bar tab",
                    net_text="1 200,00",
                ),
            ),
            needs_review_count=1,
        ),
    )

    html = render_report_html(stressed)

    assert "Late-night bar tab" in html
    assert narration in html


def test_a_failure_without_a_reason_is_not_given_one(golden):
    """No invented evidence: a reasonless failure is a bug, not a blank row."""
    budget, invoices, result = golden

    with pytest.raises(ValueError, match="carries no reason"):
        build_view(
            budget, invoices, result, [{"source": "/x/INV.pdf", "failure": None}]
        )


def test_the_supplier_to_call_column_names_only_implicated_suppliers(view):
    """Never open a dispute with a Supplier who invoiced to the penny."""
    duplicate = next(
        f for f in view.money.findings if f.label == "Cross-Supplier Duplicate"
    )
    assert duplicate.supplier_text == "Aurora Transfer Services S.L."
    assert duplicate.call_text == "Call Aurora Transfer Services S.L."


def test_an_unattributed_finding_says_so_rather_than_naming_everyone(view):
    """The Offer recorded no expectation, and the report states that."""
    from billsniff.domain import UNATTRIBUTED
    from billsniff.reporting.viewmodel import _who_to_call

    assert _who_to_call(UNATTRIBUTED) == (
        "Unattributed",
        "The Budget named no Supplier.",
        False,
    )
    assert _who_to_call(()) == ("—", "Nobody billed over what was agreed.", False)
    assert _who_to_call(("A", "B")) == ("A and B", "Call A and B", True)


def test_the_rollup_reads_not_invoiced_from_the_core(golden, view):
    """The view model formats the core's exposure, it does not re-derive."""
    budget, _, result = golden
    supplier_of_line = {line.line_id: line.supplier_name for line in budget.lines}
    expected: dict[str, Decimal] = {}
    for finding in result.integrity_findings:
        if str(finding.finding_class) != "NOT_INVOICED":
            continue
        supplier = supplier_of_line[finding.budget_line_id]
        assert finding.context_amount is not None
        expected[supplier] = expected.get(supplier, Decimal(0)) + finding.context_amount

    for row in view.rollup.suppliers:
        want = expected.get(row.name, Decimal(0))
        assert row.not_invoiced_text == (
            money(want, budget.currency) if want else "—"
        ), row.name


def test_an_unbilled_line_reads_as_exposure_in_the_bridge(golden, view):
    """Nothing billed shows as zero billed and no Diff, never a saving."""
    _, _, result = golden
    (unbilled,) = [r for r in result.reconciled_lines if not r.is_billed]
    row = next(
        r for r in view.bridge.budget_rows if r.name == unbilled.budget_line.name
    )

    assert row.qty_text == f"{qty(unbilled.budget_line.quantity)} / 0"
    assert row.billed_text == "0"
    assert row.diff_text == "—"
    assert row.billed_by == ""
