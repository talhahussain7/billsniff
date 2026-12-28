"""Canonical domain model and the Finding taxonomy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class MoneyFindingClass(StrEnum):
    """The four Finding classes that carry a signed net impact."""

    QUANTITY_VARIANCE = "QUANTITY_VARIANCE"
    PRICE_VARIANCE = "PRICE_VARIANCE"
    UNBUDGETED_LINE = "UNBUDGETED_LINE"
    CROSS_SUPPLIER_DUPLICATE = "CROSS_SUPPLIER_DUPLICATE"


class IntegrityFindingClass(StrEnum):
    """The nine Finding classes that state a fact, never an amount."""

    NOT_INVOICED = "NOT_INVOICED"
    VAT_RATE_MISMATCH = "VAT_RATE_MISMATCH"
    HEADCOUNT_MISMATCH = "HEADCOUNT_MISMATCH"
    SUPPLIER_MISMATCH = "SUPPLIER_MISMATCH"
    UNMATCHED_NEEDS_REVIEW = "UNMATCHED_NEEDS_REVIEW"
    EXTRACTION_QUARANTINED = "EXTRACTION_QUARANTINED"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    OFFER_MISMATCH = "OFFER_MISMATCH"


class Unattributed(StrEnum):
    """The one case where the question "who is implicated?" has no answer."""

    UNATTRIBUTED = "UNATTRIBUTED"


UNATTRIBUTED = Unattributed.UNATTRIBUTED

ImplicatedSuppliers = tuple[str, ...] | Unattributed


DOMAIN_TERMS: frozenset[str] = frozenset(
    {
        "Event",
        "Offer",
        "Budget",
        "Budget Line",
        "Supplier",
        "Involved Supplier",
        "Implicated Supplier",
        "Implicated Excess",
        "Unattributed",
        "Participant Count",
        "Invoice",
        "Invoice Line",
        "Match",
        "Reconciled Budget Line",
        "Supplier Excess",
        "Needs Review",
        "Variance",
        "Finding",
        "Money Finding",
        "Integrity Finding",
        "Quarantined",
        "Excluded",
        "Extraction Quarantined",
        "Unmatched Needs Review",
    }
)


FINDING_LABELS: dict[str, str] = {
    "CROSS_SUPPLIER_DUPLICATE": "Cross-Supplier Duplicate",
    "QUANTITY_VARIANCE": "Quantity Variance",
    "PRICE_VARIANCE": "Price Variance",
    "UNBUDGETED_LINE": "Unbudgeted Line",
    "NOT_INVOICED": "Not Invoiced",
    "VAT_RATE_MISMATCH": "VAT Rate Mismatch",
    "HEADCOUNT_MISMATCH": "Headcount Mismatch",
    "SUPPLIER_MISMATCH": "Supplier Mismatch",
    "UNMATCHED_NEEDS_REVIEW": "Needs Review",
    "EXTRACTION_QUARANTINED": "Quarantined",
    "DUPLICATE_INVOICE": "Duplicate Invoice",
    "CURRENCY_MISMATCH": "Currency Mismatch",
    "OFFER_MISMATCH": "Offer Mismatch",
}

FINDING_MEANINGS: dict[str, str] = {
    "CROSS_SUPPLIER_DUPLICATE": (
        "One agreed line billed by more than one Supplier — each Invoice "
        "looks correct on its own."
    ),
    "QUANTITY_VARIANCE": "More was billed than the Offer agreed, at the agreed price.",
    "PRICE_VARIANCE": (
        "The agreed quantity, charged at a price the Offer did not agree."
    ),
    "UNBUDGETED_LINE": "Billed with nothing in the Budget to bill it against.",
    "NOT_INVOICED": "Agreed and not yet billed. Outstanding exposure, never a saving.",
    "VAT_RATE_MISMATCH": (
        "A VAT rate the Budget did not assume. Outside the money column."
    ),
    "HEADCOUNT_MISMATCH": (
        "Sources disagree about how many people came. Which one is stale is "
        "for the project manager to settle, not this report."
    ),
    "SUPPLIER_MISMATCH": (
        "A service one Supplier was expected to provide, invoiced by another."
    ),
    "UNMATCHED_NEEDS_REVIEW": (
        "Could not be bound to a Budget Line with confidence, so it is shown "
        "rather than resolved."
    ),
    "EXTRACTION_QUARANTINED": (
        "Stated totals disagree with its own lines, so it is excluded from "
        "every figure above."
    ),
    "DUPLICATE_INVOICE": (
        "The same Supplier and invoice number twice. Only the first readable "
        "copy is counted."
    ),
    "CURRENCY_MISMATCH": (
        "Billed in a currency the Budget does not use, so it is excluded from "
        "every figure above."
    ),
    "OFFER_MISMATCH": (
        "An Invoice that quotes another Offer. It may belong to another Event."
    ),
}


@dataclass(frozen=True, slots=True)
class BudgetLine:
    """One agreed item of the Offer."""

    line_id: str
    name: str
    quantity: Decimal
    unit_price_net: Decimal
    unit_price_gross: Decimal
    vat_rate: Decimal
    supplier_name: str | None = None
    period_start: date | None = None
    period_end: date | None = None

    @property
    def net_amount(self) -> Decimal:
        """The budgeted net amount: quantity times net unit price."""
        return self.quantity * self.unit_price_net


@dataclass(frozen=True, slots=True)
class Budget:
    """The set of Budget Lines derived from the Offer for one Event."""

    offer_id: str
    currency: str
    participant_count: int
    lines: tuple[BudgetLine, ...]
    offer_reference: str | None = None

    @property
    def net_total(self) -> Decimal:
        """The budgeted net total across all Budget Lines."""
        return sum((line.net_amount for line in self.lines), Decimal(0))


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    """One billed item on an Invoice."""

    description: str
    quantity: Decimal
    unit_price: Decimal
    vat_rate: Decimal
    net_amount: Decimal


@dataclass(frozen=True, slots=True)
class Invoice:
    """One document from one Supplier requesting payment for an Event."""

    invoice_id: str
    supplier_name: str
    lines: tuple[InvoiceLine, ...]
    stated_subtotal_net: Decimal
    stated_vat_by_rate: tuple[tuple[Decimal, Decimal, Decimal], ...]
    stated_total_gross: Decimal
    offer_reference: str | None = None
    participant_count: int | None = None
    currency: str | None = None
    duplicate_of: str | None = None


@dataclass(frozen=True, slots=True)
class InvoiceLineRef:
    """A reference to one InvoiceLine: the Invoice it sits on and its index."""

    invoice_id: str
    line_index: int


@dataclass(frozen=True, slots=True)
class BoundLine:
    """One InvoiceLine bound to a BudgetLine, with the Supplier that billed it."""

    ref: InvoiceLineRef
    supplier_name: str
    line: InvoiceLine


@dataclass(frozen=True, slots=True)
class SupplierExcess:
    """What one Supplier billed on one BudgetLine, against what was agreed with it."""

    supplier_name: str
    billed_net: Decimal
    budgeted_net: Decimal

    @property
    def excess(self) -> Decimal:
        """This Supplier's share of the line's net difference. May be negative."""
        return self.billed_net - self.budgeted_net

    @property
    def implicated(self) -> bool:
        """Whether this Supplier billed over what was agreed with it."""
        return self.excess > 0


@dataclass(frozen=True, slots=True)
class ReconciledBudgetLine:
    """One BudgetLine together with everything billed against it."""

    budget_line: BudgetLine
    billed: tuple[BoundLine, ...]
    supplier_excesses: tuple[SupplierExcess, ...]

    @property
    def line_id(self) -> str:
        """The BudgetLine's id."""
        return self.budget_line.line_id

    @property
    def is_billed(self) -> bool:
        """Whether any Supplier has billed against this BudgetLine."""
        return bool(self.billed)

    @property
    def invoice_lines(self) -> tuple[InvoiceLineRef, ...]:
        """The bound InvoiceLines, by reference."""
        return tuple(b.ref for b in self.billed)

    @property
    def suppliers(self) -> tuple[str, ...]:
        """Every Supplier that billed against this BudgetLine, in name order."""
        return tuple(sorted({b.supplier_name for b in self.billed}))

    @property
    def billed_net(self) -> Decimal:
        """The net total billed against this BudgetLine, across all Suppliers."""
        return sum((b.line.net_amount for b in self.billed), Decimal(0))

    @property
    def billed_quantity(self) -> Decimal:
        """The quantity billed against this BudgetLine, across all Suppliers."""
        return sum((b.line.quantity for b in self.billed), Decimal(0))

    @property
    def net_difference(self) -> Decimal:
        """Billed net minus budgeted net. Signed; negative is under-billing."""
        return self.billed_net - self.budget_line.net_amount

    @property
    def not_invoiced_net(self) -> Decimal:
        """Agreed and not yet billed: the budgeted net, or zero once anything is."""
        return Decimal(0) if self.is_billed else self.budget_line.net_amount


@dataclass(frozen=True, slots=True)
class MoneyFinding:
    """A Finding carrying a signed net impact that sums into the Variance."""

    finding_class: MoneyFindingClass
    impact: Decimal
    summary: str
    involved_suppliers: tuple[str, ...]
    implicated_suppliers: ImplicatedSuppliers
    supplier_excesses: tuple[SupplierExcess, ...]
    budget_line_id: str | None = None
    invoice_lines: tuple[InvoiceLineRef, ...] = ()
    operands: tuple[tuple[str, Decimal], ...] = ()


@dataclass(frozen=True, slots=True)
class RateMismatch:
    """One BudgetLine whose billed VAT rate disagrees with the budgeted rate."""

    budget_line_id: str
    budget_line_name: str
    budget_rate: Decimal
    billed_rate: Decimal


@dataclass(frozen=True, slots=True)
class IntegrityFinding:
    """A Finding stating that the Budget and reality disagree about a fact."""

    finding_class: IntegrityFindingClass
    summary: str
    budget_line_id: str | None = None
    invoice_lines: tuple[InvoiceLineRef, ...] = ()
    context_amount: Decimal | None = None
    rate_mismatches: tuple[RateMismatch, ...] = ()

    def __post_init__(self) -> None:
        """Reject a negative context amount at construction."""
        if self.context_amount is not None and self.context_amount < 0:
            raise ValueError(
                f"{self.finding_class} context_amount must be non-negative; "
                f"got {self.context_amount}"
            )


Finding = MoneyFinding | IntegrityFinding


@dataclass(frozen=True, slots=True)
class ExcludedInvoice:
    """A readable Invoice kept out of every figure, and the reason to show for it."""

    invoice_id: str
    finding_class: IntegrityFindingClass
    reason: str


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """Everything one reconciliation of an Event produced."""

    findings: tuple[Finding, ...]
    reconciled_lines: tuple[ReconciledBudgetLine, ...]
    needs_review: tuple[InvoiceLineRef, ...]
    quarantined_invoice_ids: tuple[str, ...]
    variance: Decimal = field(default=Decimal(0))
    excluded: tuple[ExcludedInvoice, ...] = ()
    suppressed_net: Decimal = Decimal(0)

    @property
    def excluded_invoice_ids(self) -> tuple[str, ...]:
        """Readable Invoices that contribute nothing. Quarantined ones are separate."""
        return tuple(e.invoice_id for e in self.excluded)

    def counts(self, invoice_id: str) -> bool:
        """Whether this Invoice contributes to the figures at all."""
        return invoice_id not in (
            *self.quarantined_invoice_ids,
            *self.excluded_invoice_ids,
        )

    @property
    def money_findings(self) -> tuple[MoneyFinding, ...]:
        """The Findings that carry a signed impact."""
        return tuple(f for f in self.findings if isinstance(f, MoneyFinding))

    @property
    def integrity_findings(self) -> tuple[IntegrityFinding, ...]:
        """The Findings that state a fact, never an amount."""
        return tuple(f for f in self.findings if isinstance(f, IntegrityFinding))
