"""Which Invoices count, and who sent them. Runs before anything is matched."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from billsniff.domain import (
    Budget,
    ExcludedInvoice,
    IntegrityFinding,
    IntegrityFindingClass,
    Invoice,
)
from billsniff.formatting import money
from billsniff.ingest.oracle import check

_LEGAL_SUFFIXES = frozenset(
    [
        "ab",
        "ag",
        "ans",
        "aps",
        "as",
        "asa",
        "bv",
        "gmbh",
        "inc",
        "kg",
        "limited",
        "llc",
        "ltd",
        "nv",
        "oy",
        "oyj",
        "plc",
        "sa",
        "sarl",
        "sas",
        "sl",
        "slu",
        "spa",
        "srl",
    ]
)
_CURRENCY_SYMBOLS = {"€": "EUR", "£": "GBP"}


def _identity(name: str) -> tuple[str, str]:
    """A Supplier name as (trading name, legal suffix), ignoring case and dots."""
    text = unicodedata.normalize("NFKC", name).casefold().replace("&", " and ")
    words = re.sub(r"[^\w\s]", " ", text.replace(".", "")).split()
    if len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        return " ".join(words[:-1]), words[-1]
    return " ".join(words), ""


def _known_name(name: str, known: list[str]) -> str:
    """The spelling already in use for this Supplier, or `name` if it is new."""
    if name in known:
        return name
    base, suffix = _identity(name)
    fits = [
        k
        for k in known
        if _identity(k)[0] == base
        and ("" in (suffix, s := _identity(k)[1]) or suffix == s)
    ]
    return fits[0] if len(fits) == 1 else name


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4}")


def _identifier(invoice: Invoice) -> tuple[object, ...]:
    """What makes two Invoices from one Supplier the same Invoice: the number."""
    if _DATE.fullmatch(invoice.invoice_id.strip()):
        return (invoice.invoice_id, invoice.lines)
    return (invoice.invoice_id,)


def prepare(budget: Budget, invoices: list[Invoice]) -> list[Invoice]:
    """The same Invoices with unique ids, consistent names and repeats marked."""
    known = list(
        dict.fromkeys(ln.supplier_name for ln in budget.lines if ln.supplier_name)
    )
    used: set[str] = set()
    counted: dict[tuple[object, ...], str] = {}
    prepared: list[Invoice] = []
    for invoice in invoices:
        supplier = _known_name(invoice.supplier_name, known)
        if supplier not in known:
            known.append(supplier)

        number = invoice.invoice_id
        key = (supplier, *_identifier(invoice))
        first = counted.get(key)
        unique = number
        if unique in used:
            same_supplier = any(
                p.supplier_name == supplier and p.invoice_id == number for p in prepared
            )
            label = "copy" if same_supplier else supplier
            unique, n = f"{number} ({label})", 2
            while unique in used:
                unique, n = f"{number} ({label} {n})", n + 1
        used.add(unique)

        duplicate_of = invoice.duplicate_of
        if check(invoice).passed:
            if first is None:
                counted[key] = unique
            else:
                duplicate_of = first
        prepared.append(
            replace(
                invoice,
                invoice_id=unique,
                supplier_name=supplier,
                duplicate_of=duplicate_of,
            )
        )
    return prepared


def currency_code(stated: str | None) -> str | None:
    """The ISO code an Invoice states, or None when it states nothing decisive."""
    text = (stated or "").strip().upper()
    text = _CURRENCY_SYMBOLS.get(text, text)
    return text if re.fullmatch(r"[A-Z]{3}", text) else None


def exclusions(budget: Budget, invoices: list[Invoice]) -> tuple[ExcludedInvoice, ...]:
    """Prepared, Oracle-passed Invoices that must not enter any figure."""
    by_id = {i.invoice_id: i for i in invoices}
    excluded: list[ExcludedInvoice] = []
    for invoice in invoices:
        code = currency_code(invoice.currency)
        if invoice.duplicate_of is not None:
            original = by_id[invoice.duplicate_of]
            differs = (
                ""
                if original.stated_total_gross == invoice.stated_total_gross
                else (
                    f" Its total is {money(invoice.stated_total_gross)}, the first "
                    f"copy's is {money(original.stated_total_gross)}: confirm which "
                    "one stands."
                )
            )
            excluded.append(
                ExcludedInvoice(
                    invoice_id=invoice.invoice_id,
                    finding_class=IntegrityFindingClass.DUPLICATE_INVOICE,
                    reason=(
                        f"{invoice.supplier_name} already sent Invoice "
                        f"{original.invoice_id}. Counted once.{differs}"
                    ),
                )
            )
        elif code is not None and code != budget.currency.strip().upper():
            excluded.append(
                ExcludedInvoice(
                    invoice_id=invoice.invoice_id,
                    finding_class=IntegrityFindingClass.CURRENCY_MISMATCH,
                    reason=(
                        f"Invoiced in {code}, the Budget is in {budget.currency}. "
                        "Amounts are not converted, so none of it is counted."
                    ),
                )
            )
    return tuple(excluded)


_REFERENCE_LABEL = re.compile(
    r"^\s*(?:(?:your|our|offer|ref|reference|no|number)\b[\s.:#]*)+(?=\S)",
    re.IGNORECASE,
)


def _reference(text: str) -> str:
    """A reference without its printed label, case or punctuation: "Ref X-1" is "x1"."""
    return re.sub(r"[\W_]", "", _REFERENCE_LABEL.sub("", text)).casefold()


def offer_findings(budget: Budget, invoices: list[Invoice]) -> list[IntegrityFinding]:
    """At most one Finding naming the Invoices that quote a different Offer."""
    currencies = {budget.currency.strip().upper()}
    currencies |= {code for i in invoices if (code := currency_code(i.currency))}
    quoted = {
        i.invoice_id: i.offer_reference
        for i in invoices
        if i.offer_reference and i.offer_reference.strip().upper() not in currencies
    }
    own = {_reference(budget.offer_id)}
    if budget.offer_reference:
        own.add(_reference(budget.offer_reference))
    stray = {k: v for k, v in quoted.items() if _reference(v) not in own}
    if not budget.offer_reference and len({_reference(v) for v in quoted.values()}) < 2:
        stray = {}
    if not stray:
        return []
    detail = ", ".join(f"Invoice {k} quotes {v}" for k, v in stray.items())
    expected = (
        f"this Budget is {budget.offer_reference}"
        if budget.offer_reference
        else "the Invoices do not agree on one Offer"
    )
    return [
        IntegrityFinding(
            finding_class=IntegrityFindingClass.OFFER_MISMATCH,
            summary=(
                f"{detail}; {expected}. It is still counted. "
                "Remove any Invoice that belongs to another Event and run again."
            ),
        )
    ]
