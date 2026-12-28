"""Read a supplier PDF into an Invoice, using a local model."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from billsniff.config import load_prompt
from billsniff.domain import Invoice, InvoiceLine
from billsniff.ingest import cache
from billsniff.ingest.oracle import OracleOutcome, check
from billsniff.observability import prompt_fingerprint, timed

_AMOUNT = {"type": "string", "pattern": "^-?[0-9]+(\\.[0-9]+)?$"}

_OPTIONAL_AMOUNT = {**_AMOUNT, "type": ["string", "null"]}

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"},
        "supplier_name": {
            "type": "string",
            "description": (
                "Name of the business issuing this invoice — the party being paid. "
                "Not the agency letterhead, banner or strapline above it, and not "
                "the customer."
            ),
        },
        "offer_reference": {"type": ["string", "null"]},
        "currency": {
            "type": ["string", "null"],
            "description": "Three-letter currency code the invoice states, e.g. NOK.",
        },
        "stated_participants": {
            "type": ["integer", "null"],
            "description": (
                "Attendee/headcount count, any label, incl. inside narrative text."
            ),
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity": _AMOUNT,
                    "unit": {"type": ["string", "null"]},
                    "unit_price": {
                        **_OPTIONAL_AMOUNT,
                        "description": (
                            "Cost of one single unit of this line item — the "
                            "smaller of the two money values on the line when "
                            "quantity is more than 1."
                        ),
                    },
                    "vat_percentage": _OPTIONAL_AMOUNT,
                    "net_amount": {
                        **_OPTIONAL_AMOUNT,
                        "description": (
                            "This line item's total before tax, as printed on the "
                            "invoice — never worked out from other values."
                        ),
                    },
                },
                "required": [
                    "description",
                    "quantity",
                    "unit",
                    "unit_price",
                    "vat_percentage",
                    "net_amount",
                ],
            },
        },
        "stated_subtotal_net": _AMOUNT,
        "stated_vat_breakdown": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "vat_percentage": _AMOUNT,
                    "base": _AMOUNT,
                    "vat_amount": _AMOUNT,
                },
                "required": ["vat_percentage", "base", "vat_amount"],
            },
        },
        "stated_total": _AMOUNT,
    },
    "required": [
        "invoice_number",
        "supplier_name",
        "offer_reference",
        "currency",
        "stated_participants",
        "lines",
        "stated_subtotal_net",
        "stated_vat_breakdown",
        "stated_total",
    ],
}


def _amount(raw: Any, field: str) -> Decimal:
    text = str(raw).strip()
    if field == "vat_percentage":
        text = text.removesuffix("%").rstrip()
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError(f"{field} is not a finite number: {raw!r}")
    return value


def _parse_line(entry: dict[str, Any], rates: set[Decimal]) -> InvoiceLine:
    """One line, filling in only what the rest of the Invoice settles."""
    description = str(entry["description"])
    quantity = _amount(entry["quantity"], "quantity")
    price, net, rate = (
        None if entry[key] is None else _amount(entry[key], key)
        for key in ("unit_price", "net_amount", "vat_percentage")
    )
    if net is None:
        if price is None:
            raise ValueError(f"line {description!r} states no price and no amount")
        net = (quantity * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if price is None:
        if quantity == 0:
            raise ValueError(f"line {description!r} states no unit price")
        price = net / quantity
    if rate is None:
        if len(rates) != 1:
            raise ValueError(
                f"line {description!r} states no VAT rate and the Invoice has "
                f"{len(rates)} to choose from"
            )
        (rate,) = rates
    return InvoiceLine(description, quantity, price, rate, net)


def parse_invoice(raw: dict[str, Any]) -> Invoice:
    """Build an Invoice from one decoded canonical payload."""
    vat_by_rate = tuple(
        (
            _amount(b["vat_percentage"], "vat_percentage"),
            _amount(b["base"], "base"),
            _amount(b["vat_amount"], "vat_amount"),
        )
        for b in raw["stated_vat_breakdown"]
    )
    rates = {rate for rate, _, _ in vat_by_rate}
    lines = tuple(_parse_line(entry, rates) for entry in raw["lines"])
    participants = raw.get("stated_participants")
    return Invoice(
        invoice_id=str(raw["invoice_number"]),
        supplier_name=str(raw["supplier_name"]),
        lines=lines,
        stated_subtotal_net=_amount(raw["stated_subtotal_net"], "stated_subtotal_net"),
        stated_vat_by_rate=vat_by_rate,
        stated_total_gross=_amount(raw["stated_total"], "stated_total"),
        offer_reference=raw.get("offer_reference"),
        participant_count=int(participants) if participants is not None else None,
        currency=raw.get("currency"),
    )


@dataclass(frozen=True, slots=True)
class ExtractionOutcome:
    """What extracting one PDF produced: an Invoice, an Oracle verdict, or neither."""

    source: Path
    invoice: Invoice | None
    oracle: OracleOutcome | None
    cached: bool
    failure: str | None = None

    @property
    def quarantined(self) -> bool:
        """True unless an Invoice was extracted and passed the Totals Oracle."""
        return self.oracle is None or not self.oracle.passed


def load_canonical(path: Path) -> ExtractionOutcome:
    """Load one canonical Invoice payload from disk, checked by the Totals Oracle."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        failure = f"cannot read canonical payload: {exc}"
        return ExtractionOutcome(
            source=path, invoice=None, oracle=None, cached=True, failure=failure
        )

    try:
        invoice = parse_invoice(payload)
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        failure = f"payload does not parse as an Invoice: {exc!r}"
        return ExtractionOutcome(
            source=path, invoice=None, oracle=None, cached=True, failure=failure
        )

    return ExtractionOutcome(
        source=path, invoice=invoice, oracle=check(invoice), cached=True
    )


def _prompt(invoice_text: str) -> str:
    return load_prompt("extract_invoice.md").replace("{invoice_text}", invoice_text)


def _recipe() -> str:
    """Fingerprint of everything but the document that shapes the answer."""
    return prompt_fingerprint(
        _prompt("") + json.dumps(EXTRACTION_SCHEMA, sort_keys=True)
    )


def extract(text: str, *, model: str, constrained: bool = True) -> dict[str, Any]:
    """Ask `model` to transcribe `text` into one raw canonical Invoice payload."""
    from billsniff.gateways import ollama

    prompt = _prompt(text)
    if constrained:
        return ollama.chat_json(model=model, prompt=prompt, schema=EXTRACTION_SCHEMA)
    prompt += (
        "\n\n### Output\n\nReply with one JSON object that follows this JSON "
        f"schema, and nothing else:\n\n{json.dumps(EXTRACTION_SCHEMA)}\n"
    )
    return ollama.chat_json(model=model, prompt=prompt, schema=None)


_NUMBER = re.compile(r"\d+(?:[.,' \u00a0\u202f]\d+)*")


def _is_printed(amount: Decimal, text: str) -> bool:
    """Whether `text` prints `amount`, whatever its thousands and decimal marks."""
    cents = f"{abs(amount):.2f}".replace(".", "")
    wanted = {cents, cents.removesuffix("00")} if cents.endswith("00") else {cents}
    for printed in _NUMBER.findall(text):
        for candidate in (printed, *re.split(r"[ \u00a0\u202f]", printed)):
            if re.sub(r"\D", "", candidate) in wanted:
                return True
    return False


def _reading(
    path: Path, text: str, model: str, *, constrained: bool
) -> tuple[ExtractionOutcome, dict[str, Any] | None]:
    """One attempt at `text`, gated by the Totals Oracle, with its raw payload."""
    from billsniff.gateways import ollama

    try:
        payload = extract(text, model=model, constrained=constrained)
    except ollama.OllamaUnavailableError:
        raise
    except ollama.OllamaError as exc:
        return _unread(path, str(exc)), None
    return _judge(path, payload, cached=False), payload


def _unread(path: Path, failure: str, *, cached: bool = False) -> ExtractionOutcome:
    return ExtractionOutcome(
        source=path, invoice=None, oracle=None, cached=cached, failure=failure
    )


def _judge(path: Path, payload: dict[str, Any], *, cached: bool) -> ExtractionOutcome:
    try:
        invoice = parse_invoice(payload)
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        failure = f"model payload does not parse as an Invoice: {exc!r}"
        return _unread(path, failure, cached=cached)
    return ExtractionOutcome(
        source=path, invoice=invoice, oracle=check(invoice), cached=cached
    )


def _is_faithful(invoice: Invoice, text: str) -> bool:
    """Whether every amount the Oracle relies on is printed on the document."""
    stated = [invoice.stated_subtotal_net, invoice.stated_total_gross]
    stated += [ln.net_amount for ln in invoice.lines]
    stated += [x for _, base, vat in invoice.stated_vat_by_rate for x in (base, vat)]
    return all(_is_printed(amount, text) for amount in stated)


def extract_pdf(path: Path, *, model: str, use_cache: bool = True) -> ExtractionOutcome:
    """Extract one Invoice PDF and gate it through the Totals Oracle."""
    from billsniff.gateways import pdf_text

    with timed("extract_pdf", model=model, pdf=path.name) as span:
        recipe = _recipe()
        span["prompt"] = recipe
        payload = None
        try:
            text = pdf_text.pdf_to_text(path)
        except pdf_text.PopplerMissingError:
            raise
        except pdf_text.PdfTextError as exc:
            outcome = _unread(path, str(exc))
        else:
            hit = cache.get(path, model, recipe) if use_cache else None
            if hit is not None:
                outcome = _judge(path, hit, cached=True)
            else:
                outcome, payload = _reading(path, text, model, constrained=True)
                if outcome.quarantined:
                    span["retried"] = outcome.failure or "Totals Oracle"
                    second, raw = _reading(path, text, model, constrained=False)
                    if (
                        not second.quarantined
                        and second.invoice is not None
                        and _is_faithful(second.invoice, text)
                    ):
                        outcome, payload = second, raw

        span["cached"] = outcome.cached
        span["oracle_passed"] = not outcome.quarantined
        if outcome.failure:
            span["failure"] = outcome.failure
        if payload is not None and not outcome.quarantined:
            cache.put(path, model, recipe, payload)
        return outcome
