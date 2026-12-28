"""Plain-language summary of Findings that have already been computed."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from billsniff.config import MODEL_TEMPERATURE, NARRATION_MODEL, load_prompt
from billsniff.domain import (
    DOMAIN_TERMS,
    FINDING_LABELS,
    Finding,
    IntegrityFinding,
    MoneyFinding,
    ReconciliationResult,
)
from billsniff.formatting import money
from billsniff.observability import prompt_fingerprint, timed

_NUMBER_RE = re.compile(
    r"-?\d{1,3}(?:[ ,]\d{3})+(?:\.\d+)?"
    r"|-?\d+(?:\.\d+)?"
)


class NarrationError(RuntimeError):
    """Raised when the narration invents a number absent from its input."""


def _numbers_in(text: str) -> set[Decimal]:
    """Every number in `text`, as values (so "2,500", "2 500" and "2500.00" match)."""
    numbers = set()
    for match in _NUMBER_RE.finditer(text):
        try:
            numbers.add(Decimal(match.group().replace(",", "").replace(" ", "")))
        except InvalidOperation:
            continue
    return numbers


_NON_SUPPLIER_TERMS = {
    form
    for term in (*FINDING_LABELS.values(), *DOMAIN_TERMS)
    for form in (term, term + "s")
}

_LEADING_ARTICLE = re.compile(r"^(?:The|A|An)\s+")


def _organisations_in(text: str) -> set[str]:
    """Multi-word Capitalised runs, the shape a Supplier name takes in prose."""
    return {
        _LEADING_ARTICLE.sub("", m.group().strip())
        for sentence in re.split(r"(?<=\w{3})[.!?]\s+", text)
        for m in re.finditer(
            r"\b[A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*)+",
            sentence,
        )
    }


def _unknown_organisations(text: str, known: set[str]) -> set[str]:
    """Organisation-shaped names in `text` that no known Supplier name contains."""
    unknown = set()
    for candidate in _organisations_in(text):
        if any(candidate in name or name in candidate for name in known):
            continue
        unknown.add(candidate)
    return unknown


def _finding_line(finding: Finding, currency: str) -> str:
    """One Finding as a single rendered line, amounts already human-formatted."""
    label = FINDING_LABELS[finding.finding_class]
    if isinstance(finding, MoneyFinding):
        return (
            f"{money(finding.impact, currency, sign=True)}  {label} — {finding.summary}"
        )
    assert isinstance(finding, IntegrityFinding)
    if finding.context_amount is not None:
        amount = money(finding.context_amount, currency)
        return f"{label} — {finding.summary} Outstanding: {amount}."
    return f"{label} — {finding.summary}"


def _class_totals(findings: list[MoneyFinding], currency: str) -> list[str]:
    """The subtotal of every Money class reported more than once."""
    by_class: dict[str, list[Decimal]] = {}
    for f in findings:
        by_class.setdefault(FINDING_LABELS[f.finding_class], []).append(f.impact)
    return [
        f"  {len(impacts)} {label}s total "
        f"{money(sum(impacts, Decimal(0)), currency, sign=True)}"
        for label, impacts in by_class.items()
        if len(impacts) > 1
    ]


def _findings_block(result: ReconciliationResult, currency: str) -> str:
    """The Findings, money first, grouped so the two kinds cannot be conflated."""
    money_findings = [f for f in result.findings if isinstance(f, MoneyFinding)]
    integrity = [f for f in result.findings if isinstance(f, IntegrityFinding)]
    parts = []
    if money_findings:
        parts.append("Money Findings (these sum to the variance):")
        parts += [f"  {_finding_line(f, currency)}" for f in money_findings]
        parts += _class_totals(money_findings, currency)
    if integrity:
        parts.append("")
        parts.append(
            "Integrity Findings (facts that disagree — never an amount to blame):"
        )
        parts += [f"  {_finding_line(f, currency)}" for f in integrity]
    return "\n".join(parts) if parts else "No Findings."


def _variance_summary(result: ReconciliationResult, currency: str) -> str:
    """The variance as a bare figure plus a direction, with no label to quote."""
    direction = "over budget" if result.variance > 0 else "under budget"
    if result.variance == 0:
        direction = "on budget"
    return f"{money(abs(result.variance), currency)} {direction}"


def _prompt(*, event_name: str, variance_summary: str, findings: str) -> str:
    template = load_prompt("narrate_findings.md")
    return (
        template.replace("{event_name}", event_name)
        .replace("{variance_summary}", variance_summary)
        .replace("{findings}", findings)
    )


def narrate(
    result: ReconciliationResult,
    *,
    event_name: str,
    currency: str = "",
    model: str = NARRATION_MODEL,
    supplier_names: tuple[str, ...] = (),
) -> str:
    """Summarise `result` in 3-4 plain sentences, using only its own numbers."""
    from billsniff.gateways import ollama

    variance_summary = _variance_summary(result, currency)
    findings = _findings_block(result, currency)
    prompt = _prompt(
        event_name=event_name,
        variance_summary=variance_summary,
        findings=findings,
    )

    def attempt(prompt: str) -> str:
        with timed("narrate", model=model, prompt=prompt_fingerprint(prompt)):
            text = ollama.chat_text(
                model=model, prompt=prompt, temperature=MODEL_TEMPERATURE
            ).strip()
        _guard(
            text,
            event_name=event_name,
            variance_summary=variance_summary,
            findings=findings,
            supplier_names=supplier_names,
        )
        return text

    try:
        return attempt(prompt)
    except NarrationError as exc:
        return attempt(
            f"{prompt}\n\n### Correction\n\nYour previous note was rejected: {exc}. "
            "Write it again without them, copying figures and names only from above."
        )


def _guard(
    text: str,
    *,
    event_name: str,
    variance_summary: str,
    findings: str,
    supplier_names: tuple[str, ...],
) -> None:
    """Raise NarrationError if `text` holds a number or organisation we never gave."""
    input_numbers = (
        _numbers_in(event_name) | _numbers_in(variance_summary) | _numbers_in(findings)
    )
    invented = _numbers_in(text) - input_numbers
    if invented:
        raise NarrationError(
            "narration invented numbers absent from its input: "
            + ", ".join(str(n) for n in sorted(invented))
        )

    known = {s.strip() for s in supplier_names if s.strip()}
    if known:
        allowed = (
            known | _organisations_in(event_name) | _organisations_in(findings)
        ) - _NON_SUPPLIER_TERMS
        strays = _unknown_organisations(text, allowed) - _NON_SUPPLIER_TERMS
        if strays:
            raise NarrationError(
                "narration named organisations that are not Suppliers of this "
                f"Event: {sorted(strays)}"
            )
