"""Builds the PDF report's view model directly from the domain result."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from itertools import chain
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, NamedTuple

from billsniff.domain import FINDING_LABELS as CLASS_LABEL
from billsniff.domain import FINDING_MEANINGS as CLASS_MEANING
from billsniff.domain import UNATTRIBUTED
from billsniff.formatting import money, qty

if TYPE_CHECKING:
    from billsniff.domain import (
        Budget,
        ImplicatedSuppliers,
        IntegrityFinding,
        Invoice,
        MoneyFinding,
        RateMismatch,
        ReconciliationResult,
    )

_SHORT_ID = re.compile(r"^([A-Z]+)-\d{4}-")
_SUPPLIER_PARENTHETICAL = re.compile(r"\s*\([^)]*\)")


def _short(invoice_id: str) -> str:
    return _SHORT_ID.sub(r"\1-", invoice_id)


def _split_summary(summary: str) -> tuple[str, str]:
    title, sep, detail = summary.partition(": ")
    return (title, detail) if sep else (summary, "")


def _arithmetic(f: MoneyFinding) -> str:
    o = dict(f.operands)

    def m(v: Decimal) -> str:
        return money(v, sign=False)

    if f.finding_class == "CROSS_SUPPLIER_DUPLICATE":
        billed, budgeted = m(o["billed_net"]), m(o["budgeted_net"])
        return f"billed {billed} - budgeted {budgeted} = {m(f.impact)}"
    if f.finding_class == "QUANTITY_VARIANCE":
        billed_qty, budgeted_qty = (
            qty(o["billed_quantity"]),
            qty(o["budgeted_quantity"]),
        )
        unit_price = m(o["budgeted_unit_price"])
        return (
            f"(billed {billed_qty} - agreed {budgeted_qty}) "
            f"x agreed unit {unit_price} = {m(f.impact)}"
        )
    if f.finding_class == "PRICE_VARIANCE":
        billed_net, billed_qty = m(o["billed_net"]), qty(o["billed_quantity"])
        unit_price = m(o["budgeted_unit_price"])
        return (
            f"billed {billed_net} - "
            f"({billed_qty} x agreed unit {unit_price}) = {m(f.impact)}"
        )
    if f.finding_class == "UNBUDGETED_LINE":
        return f"billed {m(o['billed_net'])}, nothing budgeted = {m(f.impact)}"
    return "  ·  ".join(f"{k} {m(v)}" for k, v in f.operands) + f" = {m(f.impact)}"


class WhoToCall(NamedTuple):
    """How one Finding's implication reads on the page."""

    column: str
    sentence: str
    callable_: bool


def _who_to_call(implicated: ImplicatedSuppliers) -> WhoToCall:
    """The Supplier-to-call column, and what the action card states."""
    if implicated is UNATTRIBUTED:
        return WhoToCall("Unattributed", "The Budget named no Supplier.", False)
    if not implicated:
        return WhoToCall("—", "Nobody billed over what was agreed.", False)
    names = " and ".join(implicated)
    return WhoToCall(names, f"Call {names}", True)


@dataclass(frozen=True, slots=True)
class AttributionPanel:
    """The closing panel: the Variance, decomposed into what accounts for it."""

    money_text: str
    review_text: str
    exposure_text: str
    suppressed_text: str
    variance_text: str
    invoiced_text: str
    budgeted_text: str


@dataclass(frozen=True, slots=True)
class EventHeader:
    """Who this report is about, and the Event's headline figures."""

    currency: str
    offer_id: str
    offer_ref: str
    event_name: str
    narration: str | None
    supplier_count: int
    invoice_count: int
    invoice_line_count: int
    budget_line_count: int
    budgeted_text: str
    invoiced_text: str
    variance_text: str
    pct_text: str
    exposure_text: str
    exposure_note: str
    attribution: AttributionPanel


@dataclass(frozen=True, slots=True)
class MoneyFindingRow:
    """One Money Finding as the table and the action cards read it."""

    label: str
    meaning: str
    impact: Decimal
    impact_text: str
    bare_impact: str
    title: str
    detail: str
    math: str
    supplier_text: str
    call_text: str
    has_supplier_to_call: bool
    ref_text: str


@dataclass(frozen=True, slots=True)
class MoneyFindingsSection:
    """Every Money Finding, ranked, with the few worth taking up first."""

    findings: tuple[MoneyFindingRow, ...]
    count: int
    total_bare: str
    biggest: MoneyFindingRow | None
    actions: tuple[MoneyFindingRow, ...]
    action_count: int
    action_share_text: str


@dataclass(frozen=True, slots=True)
class IntegrityRow:
    """One Integrity notice. Never carries an impact, and names no culprit."""

    label: str
    meaning: str
    title: str
    detail: str
    amount_text: str


@dataclass(frozen=True, slots=True)
class IntegritySection:
    """Every Integrity notice, and how many the header states."""

    notices: tuple[IntegrityRow, ...]
    count: int


class EventTotals(NamedTuple):
    """The Event-level figures more than one section states."""

    currency: str
    budgeted: Decimal
    invoiced: Decimal
    variance: Decimal
    money_total: Decimal
    exposure: Decimal
    suppressed: Decimal
    needs_review: Decimal


class _IntegrityWalk(NamedTuple):
    """What walking the Integrity Findings produces, for whoever needs it."""

    section: IntegritySection
    vat_by_line: dict[str, str]
    exposure_count: int


@dataclass(frozen=True, slots=True)
class SupplierRow:
    """One Supplier's row: invoiced less budgeted, plus what it has not billed."""

    name: str
    invoice_ids: str
    budgeted_text: str
    invoiced_text: str
    not_invoiced_text: str
    impact: Decimal
    impact_text: str
    shared_text: str
    other_text: str
    finding_count: int


@dataclass(frozen=True, slots=True)
class SupplierRollup:
    """Every Supplier that invoiced or was budgeted, plus the rows owned by neither."""

    suppliers: tuple[SupplierRow, ...]
    has_other: bool
    other_text: str
    has_shared: bool
    shared_count: int
    shared_total_text: str
    has_unattributed_shared: bool
    unattributed_shared_text: str
    budgeted_text: str
    invoiced_text: str
    not_invoiced_text: str
    impact_text: str


@dataclass(frozen=True, slots=True)
class BudgetRow:
    """One Budget Line against what was billed on it."""

    name: str
    billed_by: str
    qty_text: str
    budgeted_text: str
    billed_text: str
    diff_text: str
    status: str


@dataclass(frozen=True, slots=True)
class ExtraRow:
    """One Invoice Line that bound to no Budget Line."""

    name: str
    supplier: str
    ref: str
    qty_text: str
    billed_text: str
    diff_text: str
    status: str


@dataclass(frozen=True, slots=True)
class BudgetBridge:
    """Line by line, and the bridge from billed-vs-budgeted to the Variance."""

    budget_rows: tuple[BudgetRow, ...]
    extra_rows: tuple[ExtraRow, ...]
    has_extra_rows: bool
    budgeted_text: str
    invoiced_text: str
    billed_vs_budgeted_text: str
    not_yet_billed_text: str
    variance_text: str


@dataclass(frozen=True, slots=True)
class InvoiceRow:
    """One Invoice, and whether it passed the Totals Oracle."""

    id: str
    supplier: str
    line_count: int
    net_text: str
    total_text: str
    oracle: str


@dataclass(frozen=True, slots=True)
class NeedsReviewRow:
    """One Invoice Line that bound to no Budget Line with confidence."""

    ref: str
    supplier: str
    description: str
    net_text: str


@dataclass(frozen=True, slots=True)
class QuarantineRow:
    """One thing excluded from the reconciliation, and why."""

    item: str
    reason: str


@dataclass(frozen=True, slots=True)
class EvidenceAppendix:
    """What was reconciled, what was not, and why not."""

    invoice_rows: tuple[InvoiceRow, ...]
    needs_review_rows: tuple[NeedsReviewRow, ...]
    needs_review_count: int
    needs_review_net_text: str
    quarantine_rows: tuple[QuarantineRow, ...]
    quarantined_count: int


@dataclass(frozen=True, slots=True)
class ReportView:
    """Everything the report template renders, one section at a time."""

    header: EventHeader
    money: MoneyFindingsSection
    integrity: IntegritySection
    rollup: SupplierRollup
    bridge: BudgetBridge
    evidence: EvidenceAppendix


def _build_money(
    findings: list[MoneyFinding], currency: str
) -> tuple[MoneyFindingsSection, Decimal]:
    """The Money Findings section, and the total that the header also states."""
    rows: list[MoneyFindingRow] = []
    for mf in findings:
        title, detail = _split_summary(mf.summary)
        who = _who_to_call(mf.implicated_suppliers)
        if mf.finding_class in ("CROSS_SUPPLIER_DUPLICATE", "UNBUDGETED_LINE"):
            detail = _SUPPLIER_PARENTHETICAL.sub("", detail)
        rows.append(
            MoneyFindingRow(
                label=CLASS_LABEL.get(mf.finding_class, mf.finding_class),
                meaning=CLASS_MEANING.get(mf.finding_class, ""),
                impact=mf.impact,
                impact_text=money(mf.impact, currency, sign=True),
                bare_impact=money(mf.impact, sign=True),
                title=title,
                detail=detail,
                math=_arithmetic(mf),
                supplier_text=who.column,
                call_text=who.sentence,
                has_supplier_to_call=who.callable_,
                ref_text=", ".join(
                    f"{_short(r.invoice_id)} #{r.line_index}" for r in mf.invoice_lines
                ),
            )
        )
    total = sum((row.impact for row in rows), Decimal(0))

    positives = [row for row in rows if row.impact > 0]
    pos_total = sum((row.impact for row in positives), Decimal(0)) or Decimal(1)
    actions: list[MoneyFindingRow] = []
    running = Decimal(0)
    for row in positives:
        actions.append(row)
        running += row.impact
        if running / pos_total >= Decimal("0.8") or len(actions) >= 4:
            break

    return (
        MoneyFindingsSection(
            findings=tuple(rows),
            count=len(rows),
            total_bare=money(total, sign=True),
            biggest=rows[0] if rows else None,
            actions=tuple(actions),
            action_count=len(actions),
            action_share_text=f"{round(running / pos_total * 100)}%",
        ),
        total,
    )


def _build_integrity(findings: list[IntegrityFinding], currency: str) -> _IntegrityWalk:
    """The Integrity notices, plus what the rest of the report needs from them."""
    vat_by_line: dict[str, str] = {}
    notices: list[IntegrityRow] = []
    exposure_count = 0
    for intf in findings:
        title, detail = _split_summary(intf.summary)
        rates = intf.rate_mismatches
        for rm in rates:
            vat_by_line[rm.budget_line_id] = (
                f"VAT {qty(rm.budget_rate)}->{qty(rm.billed_rate)}%"
            )
        if rates:
            title = f"{len(rates)} Budget Lines billed at another VAT rate"

            def _rate_line(rm: RateMismatch) -> str:
                return (
                    f"{rm.budget_line_name}: "
                    f"{qty(rm.budget_rate)}% -> {qty(rm.billed_rate)}%"
                )

            detail = " · ".join(_rate_line(rm) for rm in rates)
        if intf.finding_class == "NOT_INVOICED":
            exposure_count += 1
        notices.append(
            IntegrityRow(
                label=CLASS_LABEL.get(intf.finding_class, intf.finding_class),
                meaning=CLASS_MEANING.get(intf.finding_class, ""),
                title=title,
                detail=detail or intf.summary,
                amount_text=money(intf.context_amount, currency)
                if intf.context_amount is not None
                else "",
            )
        )
    return _IntegrityWalk(
        section=IntegritySection(notices=tuple(notices), count=len(notices)),
        vat_by_line=vat_by_line,
        exposure_count=exposure_count,
    )


def _build_rollup(
    invoices: list[Invoice],
    result: ReconciliationResult,
    money_findings: list[MoneyFinding],
    totals: EventTotals,
) -> SupplierRollup:
    """Each Supplier's row, plus the rows that belong to no one Supplier."""
    shared = [f for f in money_findings if len(f.involved_suppliers) > 1]
    currency = totals.currency
    shared_total = sum((f.impact for f in shared), Decimal(0))
    shared_by_supplier: dict[str, Decimal] = {}
    unattributed_shared = Decimal(0)
    for mf in shared:
        if not mf.supplier_excesses:
            unattributed_shared += mf.impact
            continue
        for excess in mf.supplier_excesses:
            if excess.excess:
                shared_by_supplier[excess.supplier_name] = (
                    shared_by_supplier.get(excess.supplier_name, Decimal(0))
                    + excess.excess
                )

    rows: list[SupplierRow] = []
    has_other = False
    names = [i.supplier_name for i in invoices]
    names += [
        r.budget_line.supplier_name
        for r in result.reconciled_lines
        if r.budget_line.supplier_name
    ]
    for name in dict.fromkeys(names):
        own = [f for f in money_findings if tuple(f.involved_suppliers) == (name,)]
        inv = [i for i in invoices if i.supplier_name == name]
        impact = sum((f.impact for f in own), Decimal(0))
        agreed_with = [
            r for r in result.reconciled_lines if r.budget_line.supplier_name == name
        ]
        budgeted_with = sum((r.budget_line.net_amount for r in agreed_with), Decimal(0))
        not_invoiced = sum((r.not_invoiced_net for r in agreed_with), Decimal(0))
        shared_implicated = shared_by_supplier.get(name, Decimal(0))
        invoiced = sum((ln.net_amount for i in inv for ln in i.lines), Decimal(0))
        other = (invoiced - budgeted_with + not_invoiced) - (impact + shared_implicated)
        has_other = has_other or bool(other)
        rows.append(
            SupplierRow(
                name=name,
                invoice_ids=", ".join(i.invoice_id for i in inv) or "Not invoiced",
                budgeted_text=money(budgeted_with, currency),
                invoiced_text=money(invoiced, currency),
                not_invoiced_text=money(not_invoiced, currency)
                if not_invoiced
                else "—",
                impact=impact,
                impact_text=money(impact, currency, sign=True),
                shared_text=money(shared_implicated, currency, sign=True)
                if shared_implicated
                else "0",
                other_text=money(other, currency, sign=True) if other else "—",
                finding_count=len(own),
            )
        )
    rows.sort(key=lambda s: abs(s.impact), reverse=True)

    return SupplierRollup(
        suppliers=tuple(rows),
        has_other=has_other,
        other_text=money(
            totals.needs_review + totals.suppressed, totals.currency, sign=True
        ),
        has_shared=bool(shared),
        shared_count=len(shared),
        shared_total_text=money(shared_total, currency, sign=True),
        has_unattributed_shared=bool(unattributed_shared),
        unattributed_shared_text=money(unattributed_shared, currency, sign=True),
        budgeted_text=money(totals.budgeted, totals.currency),
        invoiced_text=money(totals.invoiced, totals.currency),
        not_invoiced_text=money(totals.exposure, totals.currency),
        impact_text=money(totals.money_total, totals.currency, sign=True),
    )


def _build_bridge(
    invoices: list[Invoice],
    result: ReconciliationResult,
    money_findings: list[MoneyFinding],
    integrity_findings: list[IntegrityFinding],
    vat_by_line: dict[str, str],
    totals: EventTotals,
) -> BudgetBridge:
    """Every Budget Line against what was billed on it, and the bridge below it."""
    labels_by_line: dict[str, list[str]] = {}
    tagged: Iterable[MoneyFinding | IntegrityFinding] = chain(
        money_findings, integrity_findings
    )
    for finding in tagged:
        line_id = finding.budget_line_id
        if line_id is None:
            continue
        finding_class = str(finding.finding_class)
        labels_by_line.setdefault(line_id, []).append(
            CLASS_LABEL.get(finding_class, finding_class)
        )

    budget_rows: list[BudgetRow] = []
    for reconciled in result.reconciled_lines:
        line = reconciled.budget_line
        tags = list(labels_by_line.get(line.line_id, ()))
        if line.line_id in vat_by_line:
            tags.append(vat_by_line[line.line_id])
        budget_rows.append(
            BudgetRow(
                name=line.name,
                billed_by=" + ".join(
                    dict.fromkeys(b.supplier_name for b in reconciled.billed)
                )
                if len(reconciled.billed) > 1
                else "",
                qty_text=f"{qty(line.quantity)} / {qty(reconciled.billed_quantity)}",
                budgeted_text=money(line.net_amount),
                billed_text=money(reconciled.billed_net),
                diff_text=money(reconciled.net_difference, sign=True)
                if reconciled.is_billed
                else "—",
                status=" · ".join(tags) if tags else "Matched",
            )
        )

    matched_keys = {
        (r.invoice_id, r.line_index)
        for rec in result.reconciled_lines
        for r in rec.invoice_lines
    }
    review_keys = {(r.invoice_id, r.line_index) for r in result.needs_review}
    extra_rows: list[ExtraRow] = []
    for invoice in invoices:
        for idx, inv_line in enumerate(invoice.lines, start=1):
            if (invoice.invoice_id, idx) in matched_keys:
                continue
            extra_rows.append(
                ExtraRow(
                    name=inv_line.description,
                    supplier=invoice.supplier_name,
                    ref=f"{_short(invoice.invoice_id)} #{idx}",
                    qty_text=f"— / {qty(inv_line.quantity)}",
                    billed_text=money(inv_line.net_amount),
                    diff_text=money(inv_line.net_amount, sign=True),
                    status="Needs Review"
                    if (invoice.invoice_id, idx) in review_keys
                    else "Unbudgeted Line",
                )
            )

    return BudgetBridge(
        budget_rows=tuple(budget_rows),
        extra_rows=tuple(extra_rows),
        has_extra_rows=bool(extra_rows),
        budgeted_text=money(totals.budgeted),
        invoiced_text=money(totals.invoiced),
        billed_vs_budgeted_text=money(totals.variance + totals.exposure, sign=True),
        not_yet_billed_text=money(-totals.exposure, sign=True),
        variance_text=money(totals.variance, sign=True),
    )


def _build_evidence(
    invoices: list[Invoice],
    result: ReconciliationResult,
    extraction_failures: list[dict[str, Any]],
    currency: str,
) -> tuple[EvidenceAppendix, Decimal]:
    """What was reconciled, what was excluded and why, and the Needs Review net."""
    by_id = {i.invoice_id: i for i in invoices}

    invoice_rows = tuple(
        InvoiceRow(
            id=i.invoice_id,
            supplier=i.supplier_name,
            line_count=len(i.lines),
            net_text=money(i.stated_subtotal_net),
            total_text=money(i.stated_total_gross),
            oracle="Failed"
            if i.invoice_id in result.quarantined_invoice_ids
            else ("Passed" if result.counts(i.invoice_id) else "Excluded"),
        )
        for i in invoices
    )

    needs_review_rows: list[NeedsReviewRow] = []
    needs_review_net = Decimal(0)
    for ref in result.needs_review:
        invoice = by_id[ref.invoice_id]
        review_line = invoice.lines[ref.line_index - 1]
        needs_review_rows.append(
            NeedsReviewRow(
                ref=f"{_short(ref.invoice_id)} #{ref.line_index}",
                supplier=invoice.supplier_name,
                description=review_line.description,
                net_text=money(review_line.net_amount),
            )
        )
        needs_review_net += review_line.net_amount

    quarantine_rows: list[QuarantineRow] = [
        QuarantineRow(item=invoice_id, reason="Failed the Totals Oracle")
        for invoice_id in result.quarantined_invoice_ids
    ]
    quarantine_rows += [
        QuarantineRow(
            item=e.invoice_id, reason=f"{CLASS_LABEL[e.finding_class]}. {e.reason}"
        )
        for e in result.excluded
    ]
    for failure in extraction_failures:
        reason = failure["failure"]
        if not reason:
            raise ValueError(
                f"extraction failure for {failure['source']} carries no reason"
            )
        quarantine_rows.append(
            QuarantineRow(item=PurePath(failure["source"]).name, reason=reason)
        )

    return (
        EvidenceAppendix(
            invoice_rows=invoice_rows,
            needs_review_rows=tuple(needs_review_rows),
            needs_review_count=len(needs_review_rows),
            needs_review_net_text=money(needs_review_net, currency),
            quarantine_rows=tuple(quarantine_rows),
            quarantined_count=len(quarantine_rows),
        ),
        needs_review_net,
    )


def build_view(
    budget: Budget,
    invoices: list[Invoice],
    result: ReconciliationResult,
    extraction_failures: list[dict[str, Any]],
    *,
    narration: str | None = None,
) -> ReportView:
    """Everything the report template renders, derived from one reconciliation."""
    from billsniff.domain import IntegrityFinding, MoneyFinding
    from billsniff.reconciliation import prepare

    currency = budget.currency
    budgeted = budget.net_total
    invoices = prepare(budget, invoices)
    counted = [i for i in invoices if result.counts(i.invoice_id)]
    exposure = sum((r.not_invoiced_net for r in result.reconciled_lines), Decimal(0))
    variance = result.variance
    invoiced = budgeted + variance

    money_raw = sorted(
        (f for f in result.findings if isinstance(f, MoneyFinding)),
        key=lambda f: abs(f.impact),
        reverse=True,
    )
    integrity_raw = [f for f in result.findings if isinstance(f, IntegrityFinding)]

    money_section, money_total = _build_money(money_raw, currency)
    walk = _build_integrity(integrity_raw, currency)
    evidence, needs_review_net = _build_evidence(
        invoices, result, extraction_failures, currency
    )
    totals = EventTotals(
        currency=currency,
        budgeted=budgeted,
        invoiced=invoiced,
        variance=variance,
        money_total=money_total,
        exposure=exposure,
        suppressed=result.suppressed_net,
        needs_review=needs_review_net,
    )

    pct = (variance / budgeted * 100) if budgeted else Decimal(0)
    header = EventHeader(
        currency=currency,
        offer_id=budget.offer_id,
        offer_ref=budget.offer_reference
        or next((i.offer_reference for i in counted if i.offer_reference), ""),
        event_name=f"Offer {budget.offer_id}",
        narration=narration,
        supplier_count=len(dict.fromkeys(i.supplier_name for i in counted)),
        invoice_count=len(counted),
        invoice_line_count=sum(len(i.lines) for i in counted),
        budget_line_count=len(budget.lines),
        budgeted_text=money(budgeted, currency),
        invoiced_text=money(invoiced, currency),
        variance_text=money(variance, currency, sign=True),
        pct_text=f"{abs(pct):.1f}% {'over' if variance >= 0 else 'under'}",
        exposure_text=money(exposure, currency),
        exposure_note=(
            f"{walk.exposure_count} Budget Line"
            f"{'' if walk.exposure_count == 1 else 's'} not invoiced"
        ),
        attribution=AttributionPanel(
            money_text=money(money_total, sign=True),
            review_text=money(needs_review_net),
            exposure_text=money(exposure),
            suppressed_text=money(result.suppressed_net, sign=True)
            if result.suppressed_net
            else "",
            variance_text=money(variance, sign=True),
            invoiced_text=money(invoiced),
            budgeted_text=money(budgeted),
        ),
    )

    return ReportView(
        header=header,
        money=money_section,
        integrity=walk.section,
        rollup=_build_rollup(counted, result, money_raw, totals),
        bridge=_build_bridge(
            counted, result, money_raw, integrity_raw, walk.vat_by_line, totals
        ),
        evidence=evidence,
    )
