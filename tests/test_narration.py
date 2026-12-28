"""Narration tests."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from billsniff import narration, observability
from billsniff.config import NARRATION_MODEL
from billsniff.domain import DOMAIN_TERMS, FINDING_LABELS
from billsniff.gateways import ollama
from billsniff.ingest.budget import parse_budget
from billsniff.ingest.extract import parse_invoice
from billsniff.reconciliation import reconcile


@pytest.fixture(scope="module")
def golden_result(offer_json, canonical_invoices):
    budget = parse_budget(offer_json)
    invoices = [parse_invoice(raw) for raw in canonical_invoices]
    return reconcile(budget, invoices)


@pytest.fixture()
def trace_path(tmp_path, monkeypatch):
    path = tmp_path / "trace.jsonl"
    monkeypatch.setattr(observability, "TRACE_PATH", path)
    return path


def test_narrate_accepts_a_faithful_narration(golden_result, trace_path, monkeypatch):
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: (
            "The event is 23050.00 over budget, mainly driven by the airport "
            "transfer billed by two suppliers."
        ),
    )
    text = narration.narrate(golden_result, event_name="DEMO1042")
    assert "23050.00" in text

    (event,) = [
        e for e in observability.read_trace(trace_path) if e["event"] == "narrate"
    ]
    assert event["model"] == NARRATION_MODEL


def test_narrate_rejects_an_invented_number(golden_result, trace_path, monkeypatch):
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: "The event is 99999.00 over budget.",
    )
    with pytest.raises(narration.NarrationError):
        narration.narrate(golden_result, event_name="DEMO1042")


def test_narrate_allows_reformatted_numbers(golden_result, trace_path, monkeypatch):
    """A number that only differs by comma-grouping is the same value, not a new one."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: "Over budget by 23,050.00.",
    )
    narration.narrate(golden_result, event_name="DEMO1042")


def test_narrate_allows_space_grouped_numbers(golden_result, trace_path, monkeypatch):
    """`23 050` is how the Findings are rendered, so it must read back as one value."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: "Over budget by 23 050 NOK.",
    )
    narration.narrate(golden_result, event_name="DEMO1042", currency="NOK")


def test_space_grouping_does_not_widen_the_guard(
    golden_result, trace_path, monkeypatch
):
    """Grouping must not let two adjacent numbers stand in for an invented one."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: "Over budget by 777 999 NOK.",
    )
    with pytest.raises(narration.NarrationError):
        narration.narrate(golden_result, event_name="DEMO1042", currency="NOK")


def test_narrate_rejects_an_organisation_that_is_not_a_supplier(
    golden_result, trace_path, monkeypatch
):
    """A Finding class once shipped in the summary as though it were a Supplier."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: (
            "The event is over budget due to billing errors from Aurora Transfer "
            "Services S.L. and Cross-Supplier Duplicates."
        ),
    )
    with pytest.raises(narration.NarrationError, match="not Suppliers"):
        narration.narrate(
            golden_result,
            event_name="DEMO1042",
            supplier_names=("Aurora Transfer Services S.L.",),
        )


def test_narrate_allows_an_abbreviated_supplier_name(
    golden_result, trace_path, monkeypatch
):
    """Abbreviating a known Supplier name is shortening, not inventing."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: (
            "Costa Bay billed to Budget on the city tour."
        ),
    )
    narration.narrate(
        golden_result,
        event_name="DEMO1042",
        supplier_names=("Costa Bay Hotel & Convention Centre",),
    )


def test_narrate_allows_a_defined_domain_term(golden_result, trace_path, monkeypatch):
    """A defined term such as the Offer is vocabulary, not an invented organisation."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: (
            "Aurora Transfer Services S.L. billed more than The Offer agreed, and "
            "two Budget Lines were never invoiced."
        ),
    )
    narration.narrate(
        golden_result,
        event_name="DEMO1042",
        supplier_names=("Aurora Transfer Services S.L.",),
    )


def test_narrate_rejects_an_invented_name_behind_an_article(
    golden_result, trace_path, monkeypatch
):
    """Stripping the article narrows a candidate; it never lets an invention pass."""
    monkeypatch.setattr(
        ollama,
        "chat_text",
        lambda *, model, prompt, temperature: (
            "The Bahamas Coach Company billed the airport transfer."
        ),
    )
    with pytest.raises(narration.NarrationError, match="Bahamas Coach Company"):
        narration.narrate(
            golden_result,
            event_name="DEMO1042",
            supplier_names=("Aurora Transfer Services S.L.",),
        )


def test_every_context_md_term_is_exempt_from_the_supplier_guard():
    """A term docs/glossary.md defines but the guard does not know costs a narration."""
    context = (Path(__file__).parent.parent / "docs/glossary.md").read_text()
    defined = set(re.findall(r"^\*\*([\w -]+?)\*\*", context, re.MULTILINE))
    exempt = DOMAIN_TERMS | set(FINDING_LABELS.values())
    assert defined <= exempt, f"not exempt: {defined - exempt}"


def test_narrate_retries_once_and_says_what_was_wrong(
    golden_result, trace_path, monkeypatch
):
    prompts: list[str] = []

    def chat(**kwargs):
        prompts.append(kwargs["prompt"])
        bad = len(prompts) == 1
        return "The extras add up to 7 650." if bad else "The event is over budget."

    monkeypatch.setattr("billsniff.gateways.ollama.chat_text", chat)
    text = narration.narrate(golden_result, event_name="Offer 1042")
    assert text == "The event is over budget."
    assert len(prompts) == 2
    assert "7650" in prompts[1]


def test_narrate_gives_up_after_one_retry(golden_result, trace_path, monkeypatch):
    calls: list[int] = []

    def chat(**kwargs):
        calls.append(1)
        return "The extras add up to 7 650."

    monkeypatch.setattr("billsniff.gateways.ollama.chat_text", chat)
    with pytest.raises(narration.NarrationError):
        narration.narrate(golden_result, event_name="Offer 1042")
    assert len(calls) == 2


def test_the_narrator_is_given_the_subtotal_of_a_repeated_class(golden_result):
    """A small model adds these up regardless; give it the core's figure instead."""
    block = narration._findings_block(golden_result, "NOK")
    assert "2 Cross-Supplier Duplicates total +16 000 NOK" in block
    assert "Quantity Variances total" not in block


def test_an_organisation_name_does_not_run_across_a_sentence_end():
    text = "It is 5 NOK. Findings follow. Ask Invented Corp. Then call Aurora S.L. now."
    assert narration._organisations_in(text) == {"Ask Invented Corp", "Aurora S.L."}
