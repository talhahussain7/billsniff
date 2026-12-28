"""Describes a synthetic event and works out its correct findings."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from eval.generator.rendering import bl, build_budget, render_invoice_pdf


def _money(x: float) -> str:
    return f"{x:.2f}"


@dataclass(frozen=True, slots=True)
class BudgetLineDef:
    """One Budget Line."""

    id: str
    name: str
    qty: float
    price: float
    vat: float
    supplier: str


@dataclass(frozen=True, slots=True)
class InvoiceLineDef:
    """One Invoice line."""

    description: str
    qty: float
    unit_price: float
    vat: float
    budget_line_id: str | None = None
    needs_review: bool = False
    unit: str = "pcs"

    @property
    def net(self) -> float:
        """This line's net amount: quantity times unit price."""
        return round(self.qty * self.unit_price, 2)


@dataclass(frozen=True, slots=True)
class InvoiceDef:
    """One Invoice: a Supplier's own line items and stated totals."""

    number: str
    supplier: str
    layout: str
    date: str
    lines: tuple[InvoiceLineDef, ...]
    participants: int | None = None
    corrupt: bool = False


@dataclass(frozen=True, slots=True)
class Scenario:
    """One synthetic Event."""

    tuple_id: str
    name: str
    dims: dict[str, str]
    offer_id: str
    currency: str
    persons: int
    budget_lines: tuple[BudgetLineDef, ...]
    invoices: tuple[InvoiceDef, ...]


def _invoice_dict(
    scenario: Scenario, inv: InvoiceDef, budget_by_id: dict[str, BudgetLineDef]
) -> dict:
    lines = [
        {
            "description": ln.description,
            "quantity": f"{ln.qty:g}",
            "unit": ln.unit,
            "unit_price": _money(ln.unit_price),
            "vat_percentage": _money(ln.vat).rstrip("0").rstrip(".") or "0",
            "net_amount": _money(ln.net),
        }
        for ln in inv.lines
    ]
    subtotal = round(sum(ln.net for ln in inv.lines), 2)
    vat_by_rate: dict[float, tuple[float, float]] = {}
    for ln in inv.lines:
        base, amt = vat_by_rate.get(ln.vat, (0.0, 0.0))
        vat_by_rate[ln.vat] = (
            round(base + ln.net, 2),
            round(amt + ln.net * ln.vat / 100, 2),
        )
    total = round(subtotal + sum(amt for _, amt in vat_by_rate.values()), 2)
    if inv.corrupt:
        total += 1.0
    return {
        "invoice_number": inv.number,
        "supplier_name": inv.supplier,
        "layout": inv.layout,
        "invoice_date": inv.date,
        "currency": scenario.currency,
        "offer_reference": scenario.offer_id,
        "stated_participants": inv.participants
        if inv.participants is not None
        else scenario.persons,
        "lines": lines,
        "stated_subtotal_net": _money(subtotal),
        "stated_vat_breakdown": [
            {
                "vat_percentage": _money(rate).rstrip("0").rstrip(".") or "0",
                "base": _money(base),
                "vat_amount": _money(amt),
            }
            for rate, (base, amt) in sorted(vat_by_rate.items())
        ],
        "stated_total": _money(total),
    }


@dataclass
class _Finding:
    finding_class: str
    kind: str
    budget_line_id: str | None
    invoice_line_ids: list[str]
    amount_field: str
    amount: float | None
    note: str

    def to_dict(self) -> dict:
        d: dict = {
            "finding_class": self.finding_class,
            "kind": self.kind,
            "budget_line_id": self.budget_line_id,
            "invoice_line_ids": self.invoice_line_ids,
            "note": self.note,
        }
        if self.amount is not None:
            d[self.amount_field] = _money(self.amount)
        return d


def derive_findings(scenario: Scenario) -> dict:
    """The correct findings, computed without using billsniff."""
    budget_by_id = {b.id: b for b in scenario.budget_lines}
    findings: list[_Finding] = []
    known_pairings: dict[str, str | None] = {}

    live_invoices = [inv for inv in scenario.invoices if not inv.corrupt]
    for inv in [i for i in scenario.invoices if i.corrupt]:
        findings.append(
            _Finding(
                "EXTRACTION_QUARANTINED",
                "integrity",
                None,
                [],
                "exposure",
                None,
                f"{inv.number}: stated total does not agree with its own line items.",
            )
        )

    bound: dict[str, list[tuple[InvoiceDef, InvoiceLineDef, int]]] = {}
    for inv in live_invoices:
        for idx, ln in enumerate(inv.lines, start=1):
            line_id = f"{inv.number}:{idx}"
            known_pairings[line_id] = ln.budget_line_id if not ln.needs_review else None
            if ln.needs_review:
                findings.append(
                    _Finding(
                        "UNMATCHED_NEEDS_REVIEW",
                        "integrity",
                        None,
                        [line_id],
                        "exposure",
                        ln.net,
                        f'"{ln.description}": no Budget Line bound with confidence.',
                    )
                )
            elif ln.budget_line_id is None:
                findings.append(
                    _Finding(
                        "UNBUDGETED_LINE",
                        "money",
                        None,
                        [line_id],
                        "impact",
                        ln.net,
                        f'"{ln.description}": no corresponding Budget Line.',
                    )
                )
            else:
                bound.setdefault(ln.budget_line_id, []).append((inv, ln, idx))

    any_rate_mismatch = False
    for bid, budget_line in budget_by_id.items():
        billed = bound.get(bid, [])
        if not billed:
            findings.append(
                _Finding(
                    "NOT_INVOICED",
                    "integrity",
                    bid,
                    [],
                    "exposure",
                    round(budget_line.qty * budget_line.price, 2),
                    f"{budget_line.name}: budgeted, no Supplier has billed.",
                )
            )
            continue

        suppliers = {inv.supplier for inv, _, _ in billed}
        line_ids = [f"{inv.number}:{idx}" for inv, _, idx in billed]
        billing_suppliers = ", ".join(sorted(suppliers))

        for supplier in sorted(suppliers - {budget_line.supplier}):
            offending_lines = [
                f"{inv.number}:{idx}"
                for inv, _, idx in billed
                if inv.supplier == supplier
            ]
            findings.append(
                _Finding(
                    "SUPPLIER_MISMATCH",
                    "integrity",
                    bid,
                    offending_lines,
                    "exposure",
                    None,
                    f"{budget_line.name}: Budget expected "
                    f"{budget_line.supplier}, also billed by {supplier}.",
                )
            )

        if any(ln.vat != budget_line.vat for _, ln, _ in billed):
            any_rate_mismatch = True

        if len(suppliers) > 1:
            billed_net = round(sum(ln.net for _, ln, _ in billed), 2)
            budgeted_net = round(budget_line.qty * budget_line.price, 2)
            findings.append(
                _Finding(
                    "CROSS_SUPPLIER_DUPLICATE",
                    "money",
                    bid,
                    line_ids,
                    "impact",
                    round(billed_net - budgeted_net, 2),
                    f"{budget_line.name}: billed by {len(suppliers)} "
                    f"Suppliers ({billing_suppliers}).",
                )
            )
        else:
            billed_qty = round(sum(ln.qty for _, ln, _ in billed), 2)
            prices = {ln.unit_price for _, ln, _ in billed}
            if (
                billed_qty != budget_line.qty
                and len(prices) == 1
                and prices == {budget_line.price}
            ):
                findings.append(
                    _Finding(
                        "QUANTITY_VARIANCE",
                        "money",
                        bid,
                        line_ids,
                        "impact",
                        round((billed_qty - budget_line.qty) * budget_line.price, 2),
                        f"{budget_line.name}: {billed_qty:g} billed vs "
                        f"{budget_line.qty:g} budgeted at {budget_line.price:g}.",
                    )
                )
            elif billed_qty == budget_line.qty and prices != {budget_line.price}:
                (billed_price,) = prices
                findings.append(
                    _Finding(
                        "PRICE_VARIANCE",
                        "money",
                        bid,
                        line_ids,
                        "impact",
                        round(budget_line.qty * (billed_price - budget_line.price), 2),
                        f"{budget_line.name}: {budget_line.qty:g} x "
                        f"({billed_price:g} - {budget_line.price:g}).",
                    )
                )
            elif billed_qty != budget_line.qty or prices != {budget_line.price}:
                raise ValueError(
                    f"{scenario.tuple_id}/{bid}: quantity and price both deviate on "
                    "one Budget Line — split into two tuples instead of one "
                    "ambiguous scenario."
                )

    if any_rate_mismatch:
        findings.append(
            _Finding(
                "VAT_RATE_MISMATCH",
                "integrity",
                None,
                [],
                "exposure",
                None,
                "One or more Suppliers billed at a different VAT rate than "
                "the Budget assumed.",
            )
        )

    mismatched = sorted(
        {
            (
                inv.number,
                inv.participants if inv.participants is not None else scenario.persons,
            )
            for inv in live_invoices
            if (inv.participants if inv.participants is not None else scenario.persons)
            != scenario.persons
        }
    )
    if mismatched:
        detail = ", ".join(f"{num} states {count}" for num, count in mismatched)
        findings.append(
            _Finding(
                "HEADCOUNT_MISMATCH",
                "integrity",
                None,
                [],
                "exposure",
                None,
                f"Budget assumes {scenario.persons} participants; {detail}.",
            )
        )

    quarantined_invoice_ids = sorted(
        inv.number for inv in scenario.invoices if inv.corrupt
    )
    quarantined_from_findings = sorted(
        f.note.split(":", 1)[0]
        for f in findings
        if f.finding_class == "EXTRACTION_QUARANTINED"
    )
    if quarantined_invoice_ids != quarantined_from_findings:
        raise ValueError(
            f"{scenario.tuple_id}: quarantined_invoice_ids {quarantined_invoice_ids} "
            f"disagrees with Extraction Quarantined Findings "
            f"{quarantined_from_findings}"
        )

    net_invoiced = round(sum(ln.net for inv in live_invoices for ln in inv.lines), 2)
    net_budgeted = round(sum(b.qty * b.price for b in scenario.budget_lines), 2)
    sum_money = round(sum(f.amount or 0.0 for f in findings if f.kind == "money"), 2)
    sum_review = round(
        sum(
            f.amount or 0.0
            for f in findings
            if f.finding_class == "UNMATCHED_NEEDS_REVIEW"
        ),
        2,
    )
    sum_not_invoiced = round(
        sum(f.amount or 0.0 for f in findings if f.finding_class == "NOT_INVOICED"), 2
    )
    variance = round(net_invoiced - net_budgeted, 2)
    identity_lhs = round(sum_money + sum_review - sum_not_invoiced, 2)
    if abs(identity_lhs - variance) > 0.01:
        raise ValueError(
            f"{scenario.tuple_id}: Attribution Invariant violated — "
            f"{sum_money} + {sum_review} - {sum_not_invoiced} "
            f"= {identity_lhs} != {variance}"
        )

    return {
        "event_reference": scenario.offer_id,
        "currency": scenario.currency,
        "findings": [f.to_dict() for f in findings],
        "known_pairings": known_pairings,
        "quarantined_invoice_ids": quarantined_invoice_ids,
        "attribution_invariant": {
            "net_invoiced": _money(net_invoiced),
            "net_budgeted": _money(net_budgeted),
            "sum_money_findings": _money(sum_money),
            "sum_needs_review_net": _money(sum_review),
            "sum_not_invoiced": _money(sum_not_invoiced),
            "variance": _money(variance),
            "identity": (
                f"{_money(sum_money)} + {_money(sum_review)} "
                f"- {_money(sum_not_invoiced)} = {_money(identity_lhs)} "
                f"= {_money(net_invoiced)} - {_money(net_budgeted)}"
            ),
        },
        "tuple_id": scenario.tuple_id,
        "dims": scenario.dims,
    }


def write_case(scenario: Scenario, case_dir: Path) -> dict:
    """Render `scenario` to disk and return its derived findings."""
    budget_by_id = {b.id: b for b in scenario.budget_lines}
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "invoices").mkdir(exist_ok=True)

    budget = build_budget(
        scenario.offer_id,
        scenario.currency,
        scenario.persons,
        [
            bl(
                b.id,
                b.name,
                f"{b.qty:g}",
                _money(b.price),
                _money(b.vat).rstrip("0").rstrip(".") or "0",
                b.supplier,
            )
            for b in scenario.budget_lines
        ],
    )
    (case_dir / "budget.json").write_text(
        json.dumps(budget, indent=2) + "\n", encoding="utf-8"
    )

    (case_dir / "canonical").mkdir(exist_ok=True)
    for inv in scenario.invoices:
        invoice_dict = _invoice_dict(scenario, inv, budget_by_id)
        render_invoice_pdf(
            invoice_dict, case_dir / "invoices" / f"Invoice_{inv.number}.pdf"
        )
        (case_dir / "canonical" / f"{inv.number}.json").write_text(
            json.dumps(invoice_dict, indent=2) + "\n", encoding="utf-8"
        )

    findings = derive_findings(scenario)
    (case_dir / "expected_findings.json").write_text(
        json.dumps(findings, indent=2) + "\n", encoding="utf-8"
    )
    return findings
