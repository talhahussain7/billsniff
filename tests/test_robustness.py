"""Awkward real-world inputs: duplicates, currencies, bad readings and outages."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from billsniff import matching
from billsniff.domain import (
    Budget,
    BudgetLine,
    Invoice,
    InvoiceLine,
    ReconciliationResult,
)
from billsniff.gateways import ollama, pdf_text
from billsniff.ingest import cache, extract
from billsniff.ingest.budget import BudgetParseError, load_budget, parse_budget
from billsniff.ingest.oracle import check
from billsniff.pipeline import run_pipeline
from billsniff.reconciliation import reconcile
from billsniff.reporting.pdf import render_report_html
from billsniff.reporting.viewmodel import build_view

D = Decimal


@pytest.fixture()
def fake_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Orthogonal unit vectors: identical text scores 1.0, anything else 0.0."""

    def fake(texts: list[str], model: str = "") -> dict[str, list[float]]:
        unique = sorted(set(texts))
        return {
            t: [1.0 if i == j else 0.0 for j in range(len(unique))]
            for i, t in enumerate(unique)
        }

    monkeypatch.setattr(matching, "_embeddings", fake)


def _bl(line_id: str, name: str, qty: str, price: str, supplier: str | None = "A"):
    return BudgetLine(line_id, name, D(qty), D(price), D(price), D(25), supplier)


def _budget(*lines: BudgetLine, **over: Any) -> Budget:
    return replace(Budget("OFF-1", "NOK", 10, tuple(lines)), **over)


def _inv(
    number: str, supplier: str, *rows: tuple[str, str, str], **over: Any
) -> Invoice:
    """An Invoice that foots, each row being (description, quantity, unit price)."""
    lines = tuple(
        InvoiceLine(n, D(q), D(p), D(25), (D(q) * D(p)).quantize(D("0.01")))
        for n, q, p in rows
    )
    net = sum((ln.net_amount for ln in lines), D(0))
    vat = net * D("0.25")
    invoice = Invoice(number, supplier, lines, net, ((D(25), net, vat),), net + vat)
    return replace(invoice, **over)


def _classes(result: ReconciliationResult) -> list[str]:
    return sorted(str(f.finding_class) for f in result.findings)


def _broken(invoice: Invoice) -> Invoice:
    return replace(invoice, stated_total_gross=invoice.stated_total_gross + 1)


def test_the_same_invoice_submitted_twice_counts_once(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"))
    invoice = _inv("1001", "A", ("Lunch", "10", "100"))
    result = reconcile(budget, [invoice, invoice])
    assert result.variance == 0
    assert _classes(result) == ["DUPLICATE_INVOICE"]
    assert len(result.excluded_invoice_ids) == 1


def test_a_readable_copy_wins_over_a_quarantined_one(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"))
    good = _inv("1001", "A", ("Lunch", "10", "100"))
    result = reconcile(budget, [_broken(good), good])
    assert result.variance == 0
    assert len(result.quarantined_invoice_ids) == 1
    assert result.excluded_invoice_ids == ()


def test_a_date_read_as_a_number_does_not_make_two_invoices_one(
    fake_embeddings: None,
) -> None:
    """Seen live: a model returned the invoice date as the invoice number."""
    budget = _budget(_bl("1", "Lunch", "10", "100"), _bl("2", "Dinner", "1", "500"))
    lunch = _inv("2026-04-04", "A", ("Lunch", "10", "100"))
    dinner = _inv("2026-04-04", "A", ("Dinner", "1", "500"))
    result = reconcile(budget, [lunch, dinner])
    assert result.variance == 0
    assert result.excluded_invoice_ids == ()
    assert _classes(reconcile(budget, [lunch, lunch])) == [
        "DUPLICATE_INVOICE",
        "NOT_INVOICED",
    ]


def test_two_suppliers_may_use_the_same_invoice_number(fake_embeddings: None) -> None:
    budget = _budget(
        _bl("1", "Lunch", "10", "100", "A"), _bl("2", "Coach", "2", "500", "B")
    )
    outcome = [
        _inv("1001", "A", ("Lunch", "10", "100")),
        _inv("1001", "B", ("Coach", "2", "500")),
    ]
    result = reconcile(budget, outcome)
    assert result.variance == 0
    assert result.findings == ()


def test_an_invoice_in_another_currency_is_excluded(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"))
    invoice = _inv("1", "A", ("Lunch", "10", "100"), currency="EUR")
    result = reconcile(budget, [invoice])
    assert result.excluded_invoice_ids == ("1",)
    assert result.variance == -1000
    assert "CURRENCY_MISMATCH" in _classes(result)


@pytest.mark.parametrize("currency", [None, "NOK", "nok", "kr"])
def test_an_unstated_or_matching_currency_is_admitted(
    fake_embeddings: None, currency: str | None
) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"))
    invoice = _inv("1", "A", ("Lunch", "10", "100"), currency=currency)
    assert reconcile(budget, [invoice]).findings == ()


def test_an_invoice_quoting_another_offer_is_flagged(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"), offer_reference="EVENT-7")
    invoice = _inv("1", "A", ("Lunch", "10", "100"), offer_reference="EVENT-8")
    result = reconcile(budget, [invoice])
    assert _classes(result) == ["OFFER_MISMATCH"]
    assert "EVENT-8" in result.findings[0].summary
    same = replace(invoice, offer_reference="event 7")
    assert reconcile(budget, [same]).findings == ()


def test_invoices_disagreeing_about_the_offer_are_flagged(
    fake_embeddings: None,
) -> None:
    """With no reference on the Budget, disagreement is all there is to go on."""
    budget = _budget(
        _bl("1", "Lunch", "10", "100", "A"), _bl("2", "Coach", "2", "500", "B")
    )
    a = _inv("1", "A", ("Lunch", "10", "100"), offer_reference="X1")
    b = _inv("2", "B", ("Coach", "2", "500"), offer_reference="X2")
    assert _classes(reconcile(budget, [a, b])) == ["OFFER_MISMATCH"]
    assert reconcile(budget, [a, replace(b, offer_reference="X1")]).findings == ()


@pytest.mark.parametrize(
    "stated", ["Ref X1", "ref. X1", "Offer ref: X1", "Reference X-1", "Your ref X1"]
)
def test_a_label_read_with_the_reference_is_not_another_offer(
    fake_embeddings: None, stated: str
) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"), _bl("2", "Coach", "1", "5"))
    a = _inv("1", "A", ("Lunch", "10", "100"), offer_reference="X1")
    b = _inv("2", "A", ("Coach", "1", "5"), offer_reference=stated)
    assert reconcile(budget, [a, b]).findings == ()


def test_a_currency_read_as_the_reference_is_not_another_offer(
    fake_embeddings: None,
) -> None:
    """Seen live, where number, date, reference and currency share one row."""
    budget = _budget(_bl("1", "Lunch", "10", "100"), offer_reference="X1")
    row = ("Lunch", "10", "100")
    invoice = _inv("1", "A", row, offer_reference="NOK", currency="NOK")
    assert reconcile(budget, [invoice]).findings == ()


def test_a_reference_that_starts_like_a_label_is_kept_whole(
    fake_embeddings: None,
) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100"), offer_reference="REF9")
    invoice = _inv("1", "A", ("Lunch", "10", "100"), offer_reference="9")
    assert _classes(reconcile(budget, [invoice])) == ["OFFER_MISMATCH"]


def test_a_legal_suffix_does_not_make_a_different_supplier(
    fake_embeddings: None,
) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100", "Costa Bay"))
    for spelling in ("Costa Bay AS", "COSTA BAY", "Costa  Bay A.S."):
        result = reconcile(budget, [_inv("1", spelling, ("Lunch", "10", "100"))])
        assert result.findings == (), spelling


def test_different_legal_entities_stay_different(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "10", "100", "Costa Bay AS"))
    result = reconcile(budget, [_inv("1", "Costa Bay AB", ("Lunch", "10", "100"))])
    assert _classes(result) == ["SUPPLIER_MISMATCH"]


def test_budget_lines_sharing_a_name_are_told_apart_by_price(
    fake_embeddings: None,
) -> None:
    budget = _budget(
        _bl("1", "Lunch buffet", "40", "300"), _bl("2", "Lunch buffet", "40", "350")
    )
    rows = (("Lunch buffet", "40", "300"), ("Lunch buffet", "40", "350"))
    assert reconcile(budget, [_inv("1", "A", *rows)]).findings == ()


def test_interchangeable_budget_lines_each_get_one_invoice_line(
    fake_embeddings: None,
) -> None:
    budget = _budget(
        _bl("1", "Lunch buffet", "40", "300"), _bl("2", "Lunch buffet", "30", "300")
    )
    rows = (("Lunch buffet", "30", "300"), ("Lunch buffet", "40", "300"))
    assert reconcile(budget, [_inv("1", "A", *rows)]).findings == ()


def test_shared_name_at_an_unknown_price_escalates(fake_embeddings: None) -> None:
    budget = _budget(
        _bl("1", "Lunch buffet", "40", "300"), _bl("2", "Lunch buffet", "40", "350")
    )
    result = reconcile(budget, [_inv("1", "A", ("Lunch buffet", "40", "320"))])
    assert len(result.needs_review) == 1


NAMES = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")


def test_cent_rounding_across_lines_is_not_an_invariant_breach(
    fake_embeddings: None,
) -> None:
    budget = _budget(*(_bl(n, n, "40", "89.2857") for n in NAMES))
    invoices = [_inv(f"I-{n}", "A", (n, "40", "89.2857")) for n in NAMES]
    assert reconcile(budget, invoices).money_findings == ()


def test_the_oracle_accepts_cent_rounded_lines() -> None:
    line = InvoiceLine("x", D("3.5"), D("33.33"), D(25), D("116.66"))
    invoice = replace(
        _inv("1", "A"),
        lines=(line,) * 3,
        stated_subtotal_net=D("349.98"),
        stated_vat_by_rate=((D(25), D("349.98"), D("87.50")),),
        stated_total_gross=D("437.48"),
    )
    assert check(invoice).passed


def test_the_oracle_still_catches_a_dropped_line() -> None:
    invoice = _inv("1", "A", ("x", "1", "100"), ("y", "1", "50"))
    assert not check(replace(invoice, lines=invoice.lines[:1])).passed


def test_the_oracle_sums_vat_rows_that_share_a_rate() -> None:
    invoice = replace(
        _inv("1", "A", ("x", "1", "100"), ("y", "1", "200")),
        stated_vat_by_rate=((D(25), D(100), D(25)), (D(25), D(200), D(50))),
    )
    assert check(invoice).passed


def test_the_oracle_does_not_demand_a_zero_rate_row() -> None:
    exempt = InvoiceLine("y", D(1), D(200), D(0), D(200))
    taxed = InvoiceLine("x", D(1), D(100), D(25), D(100))
    invoice = Invoice(
        "1", "A", (taxed, exempt), D(300), ((D(25), D(100), D(25)),), D(325)
    )
    assert check(invoice).passed


def test_an_unbilled_discount_line_does_not_crash(fake_embeddings: None) -> None:
    budget = _budget(
        _bl("1", "Lunch", "10", "100"), _bl("2", "Agreed discount", "1", "-500")
    )
    invoice = _inv("1", "A", ("Lunch", "10", "100"))
    result = reconcile(budget, [invoice])
    assert result.variance == 500
    assert _classes(result) == ["NOT_INVOICED"]
    view = build_view(budget, [invoice], result, [])
    assert view.header.attribution.exposure_text == "-500"


def test_an_underbilling_supplier_is_not_said_to_have_billed_to_budget(
    fake_embeddings: None,
) -> None:
    budget = _budget(_bl("1", "Lunch", "40", "300", "A"))
    result = reconcile(
        budget,
        [
            _inv("1", "A", ("Lunch", "10", "300")),
            _inv("2", "B", ("Lunch", "40", "300")),
        ],
    )
    summary = result.money_findings[0].summary
    assert "A billed to Budget" not in summary
    assert "A billed 9 000 under" in summary


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: [],
        lambda b: {**b, "number_of_persons": None},
        lambda b: {**b, "number_of_persons": "many"},
        lambda b: {**b, "lines": None},
        lambda b: {**b, "lines": ["x"]},
        lambda b: {**b, "lines": [{**b["lines"][0], "offer_quantity": "NaN"}]},
        lambda b: {**b, "lines": [b["lines"][0], b["lines"][0]]},
        lambda b: {
            **b,
            "lines": [
                {k: v for k, v in b["lines"][0].items() if k != "consumer_line_id"}
            ],
        },
    ],
    ids=["list", "null", "text", "no-lines", "str-line", "nan", "dup-id", "no-id"],
)
def test_a_malformed_budget_is_a_parse_error(offer_json: Any, mutate: Any) -> None:
    with pytest.raises(BudgetParseError):
        parse_budget(mutate(offer_json))


@pytest.fixture()
def extraction(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, canonical_invoices: list[Any]
) -> dict[str, Any]:
    """Real `extract_pdf` over a scripted model. `answers` is popped per call."""
    state: dict[str, Any] = {"calls": 0, "answers": [], "good": canonical_invoices[0]}
    state["schemas"] = []
    state["text"] = json.dumps(canonical_invoices[0])

    def chat(**kwargs: Any) -> Any:
        state["calls"] += 1
        state["schemas"].append(kwargs["schema"])
        answer = state["answers"].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(ollama, "chat_json", chat)
    monkeypatch.setattr(pdf_text, "pdf_to_text", lambda path: state["text"])
    state["pdf"] = tmp_path / "a.pdf"
    state["pdf"].write_bytes(b"%PDF-1.4")
    return state


def test_a_failed_extraction_is_not_cached(extraction: dict[str, Any]) -> None:
    good = extraction["good"]
    bad = {**good, "stated_total": "1"}
    extraction["answers"] = [{}, {}, bad, bad, good]
    verdicts = [
        extract.extract_pdf(extraction["pdf"], model="m").quarantined for _ in range(4)
    ]
    assert verdicts == [True, True, False, False]
    assert extraction["calls"] == 5


def test_a_prompt_change_misses_the_cache(
    extraction: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    extraction["answers"] = [extraction["good"]] * 2
    extract.extract_pdf(extraction["pdf"], model="m")
    monkeypatch.setattr(extract, "load_prompt", lambda name: "new {invoice_text}")
    extract.extract_pdf(extraction["pdf"], model="m")
    assert extraction["calls"] == 2


def test_an_unreachable_model_server_aborts(extraction: dict[str, Any]) -> None:
    extraction["answers"] = [ollama.OllamaUnavailableError("refused")]
    with pytest.raises(ollama.OllamaUnavailableError):
        extract.extract_pdf(extraction["pdf"], model="m")


def test_a_bad_model_answer_quarantines_one_document(
    extraction: dict[str, Any],
) -> None:
    extraction["answers"] = [ollama.OllamaError("not JSON")] * 2
    outcome = extract.extract_pdf(extraction["pdf"], model="m")
    assert outcome.quarantined
    assert outcome.failure == "not JSON"


@pytest.mark.parametrize("first", ["stall", "unparseable", "oracle"])
def test_a_failed_reading_is_retried_once_without_the_constraint(
    extraction: dict[str, Any], first: str
) -> None:
    good = extraction["good"]
    failure = {
        "stall": ollama.OllamaError("stopped responding"),
        "unparseable": {},
        "oracle": {**good, "stated_total": "1"},
    }[first]
    extraction["answers"] = [failure, good]
    assert not extract.extract_pdf(extraction["pdf"], model="m").quarantined
    assert extraction["schemas"] == [extract.EXTRACTION_SCHEMA, None]


def test_a_retry_may_not_repair_an_invoice_that_is_wrong_on_paper(
    extraction: dict[str, Any],
) -> None:
    """The document states a wrong total; a second reading "fixes" it to pass."""
    good = extraction["good"]
    as_printed = {**good, "stated_total": "99999.00"}
    extraction["text"] = json.dumps(as_printed)
    extraction["answers"] = [as_printed, good]
    outcome = extract.extract_pdf(extraction["pdf"], model="m")
    assert outcome.quarantined
    assert outcome.invoice is not None
    assert outcome.invoice.stated_total_gross == D("99999.00")


@pytest.mark.parametrize("printed", ["9,000.00", "9.000,00", "9 000,00", "9000"])
def test_printed_amounts_are_found_in_any_number_format(printed: str) -> None:
    assert extract._is_printed(D("9000.00"), f"Total {printed} NOK")
    assert not extract._is_printed(D("9100.00"), f"Total {printed} NOK")
    assert not extract._is_printed(D("900.00"), f"Total {printed} NOK")


def test_line_fields_the_invoice_does_not_state_are_resolved(
    canonical_invoices: list[Any],
) -> None:
    raw = json.loads(json.dumps(canonical_invoices[0]))
    for line in raw["lines"]:
        line["vat_percentage"] = None
    raw["lines"][0]["unit_price"] = None
    raw["lines"][1]["net_amount"] = None
    assert extract.parse_invoice(raw) == extract.parse_invoice(canonical_invoices[0])


def test_an_unstated_vat_rate_is_not_guessed_between_two(
    canonical_invoices: list[Any],
) -> None:
    raw = json.loads(json.dumps(canonical_invoices[1]))
    assert len(raw["stated_vat_breakdown"]) == 2
    raw["lines"][0]["vat_percentage"] = None
    with pytest.raises(ValueError, match="VAT rate"):
        extract.parse_invoice(raw)


def test_a_percent_sign_on_a_rate_is_read_as_the_rate(
    canonical_invoices: list[Any],
) -> None:
    raw = json.loads(json.dumps(canonical_invoices[0]))
    for entry in (*raw["lines"], *raw["stated_vat_breakdown"]):
        entry["vat_percentage"] = f"{entry['vat_percentage']} %"
    assert extract.parse_invoice(raw) == extract.parse_invoice(canonical_invoices[0])


def test_a_non_finite_amount_is_rejected(canonical_invoices: list[Any]) -> None:
    with pytest.raises(ValueError, match="finite"):
        extract.parse_invoice({**canonical_invoices[0], "stated_total": "NaN"})


def test_an_unreadable_pdf_is_quarantined_not_fatal(
    sample_dir: Path, tmp_path: Path
) -> None:
    bogus = tmp_path / "scan.pdf"
    bogus.write_text("not a pdf")
    budget = load_budget(sample_dir / "budget.json")
    assert [o.source for o in run_pipeline(budget, [bogus]).failed] == [bogus]


def test_missing_poppler_is_fatal(
    sample_dir: Path, invoice_pdfs: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pdf_text.shutil, "which", lambda name: None)
    budget = load_budget(sample_dir / "budget.json")
    with pytest.raises(pdf_text.PopplerMissingError):
        run_pipeline(budget, invoice_pdfs)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("127.0.0.1:11434", "http://127.0.0.1:11434"),
        ("0.0.0.0", "http://127.0.0.1:11434"),
        ("http://0.0.0.0:9999/", "http://127.0.0.1:9999"),
        ("https://box.local", "https://box.local"),
        ("http://localhost:11434", "http://localhost:11434"),
        ("", "http://localhost:11434"),
    ],
)
def test_ollama_host_accepts_ollamas_own_forms(raw: str, expected: str) -> None:
    from billsniff.config import normalise_ollama_host

    assert normalise_ollama_host(raw) == expected


def _serve(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    def client(timeout: float | None = None) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://ollama"
        )

    monkeypatch.setattr(ollama, "_client", client)


def _ask() -> Any:
    return ollama.chat_json(model="m", prompt="p", schema={})


def test_a_missing_model_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, lambda r: httpx.Response(404, json={"error": "not found"}))
    with pytest.raises(ollama.OllamaUnavailableError):
        _ask()


def test_a_stalled_answer_fails_one_document_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            raise httpx.ReadTimeout("stalled")
        return httpx.Response(200, json={})

    _serve(monkeypatch, handler)
    with pytest.raises(ollama.OllamaError, match="stopped responding") as caught:
        _ask()
    assert not isinstance(caught.value, ollama.OllamaUnavailableError)


def test_a_streamed_answer_is_joined_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/chat":
            return httpx.Response(200, json={})
        seen.append(json.loads(request.content))
        parts = [
            {"message": {"content": '{"a":'}},
            {"message": {"content": "1}"}, "done": True, "eval_count": 2},
        ]
        return httpx.Response(200, text="\n".join(map(json.dumps, parts)))

    _serve(monkeypatch, handler)
    assert _ask() == {"a": 1}
    assert seen[0]["options"]["num_predict"] > 0


def test_an_unconstrained_answer_may_be_fenced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        body = {"message": {"content": '```json\n{"a": 1}\n```'}, "done": True}
        return httpx.Response(200, text=json.dumps(body))

    _serve(monkeypatch, handler)
    assert ollama.chat_json(model="m", prompt="p", schema=None) == {"a": 1}
    assert "format" not in seen[-1]


def test_a_truncated_answer_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"message": {"content": "{}"}, "done": True, "done_reason": "length"}
        return httpx.Response(200, text=json.dumps(body))

    _serve(monkeypatch, handler)
    with pytest.raises(ollama.OllamaError, match="output limit"):
        _ask()


@pytest.mark.parametrize(
    ("wanted", "installed", "present"),
    [
        ("qwen3.5", ["qwen3.5:4b"], False),
        ("qwen3.5", ["qwen3.5:latest"], True),
        ("qwen3.5:4b", ["qwen3.5:4b"], True),
        ("qwen3.5:9b", ["qwen3.5:4b"], False),
    ],
)
def test_doctor_only_accepts_the_model_that_would_run(
    wanted: str, installed: list[str], present: bool
) -> None:
    assert ollama.is_installed(wanted, installed) is present


def test_new_embeddings_never_touch_the_tracked_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matching, "EMBEDDING_DIR", tmp_path / "bundled")
    monkeypatch.setattr(matching, "CACHE_DIR", tmp_path / "cache")
    calls: list[list[str]] = []

    def embed(texts: list[str], *, model: str) -> list[list[float]]:
        calls.append(texts)
        return [[1.0] for _ in texts]

    monkeypatch.setattr(ollama, "embed", embed)
    matching._embeddings(["private line"], "m:1")
    matching._embeddings(["private line"], "m:1")
    assert calls == [["private line"]]
    assert not (tmp_path / "bundled").exists()


def test_invoice_text_is_escaped_in_the_report(fake_embeddings: None) -> None:
    budget = _budget(_bl("1", "Lunch", "1", "100"))
    invoice = _inv("1", "A", ("Lunch", "1", "100"), ("<img src=x> extra", "1", "50"))
    html = render_report_html(
        build_view(budget, [invoice], reconcile(budget, [invoice]), [])
    )
    assert "<img" not in html
    assert "&lt;img src=x&gt;" in html


def test_the_report_fetches_nothing() -> None:
    from billsniff.reporting.pdf import refuse_fetch

    with pytest.raises(ValueError, match="external"):
        refuse_fetch("file:///etc/passwd")
    html = Path("src/billsniff/reporting/templates/report.html.jinja").read_text()
    assert "http" not in html


def _num(text: str) -> Decimal:
    clean = "".join(c for c in text.replace("\u2212", "-") if c in "0123456789.-")
    return D(clean) if clean.strip("-") else D(0)


def test_the_bridge_and_rollup_close_with_review_and_quarantine(
    fake_embeddings: None,
) -> None:
    budget = _budget(
        _bl("1", "Lunch buffet", "10", "100", "A"),
        _bl("2", "Lunch buffet", "10", "200", "A"),
        _bl("3", "Coach", "1", "2000", "B"),
        _bl("4", "Tour", "1", "300", "A"),
    )
    invoices = [
        _inv("1", "A", ("Lunch buffet", "1", "700"), ("Tour", "1", "300.40")),
        _broken(_inv("2", "Q", ("Coach", "1", "5000"))),
        _inv("3", "C", ("Coach", "1", "2000"), ("Flowers", "1", "90")),
    ]
    result = reconcile(budget, invoices)
    view = build_view(budget, invoices, result, [])
    assert result.suppressed_net == D("0.40")

    bridge = view.bridge
    assert _num(bridge.billed_vs_budgeted_text) + _num(
        bridge.not_yet_billed_text
    ) == _num(bridge.variance_text)
    assert sum(_num(r.diff_text) for r in bridge.budget_rows) + sum(
        _num(r.diff_text) for r in bridge.extra_rows
    ) == _num(bridge.billed_vs_budgeted_text)
    assert {r.status for r in bridge.extra_rows} == {"Needs Review", "Unbudgeted Line"}

    rows = view.rollup.suppliers
    assert {r.name for r in rows} == {"A", "B", "C"}
    for r in rows:
        assert _num(r.invoiced_text) - _num(r.budgeted_text) + _num(
            r.not_invoiced_text
        ) == _num(r.impact_text) + _num(r.shared_text) + _num(r.other_text), r.name
    assert sum(_num(r.budgeted_text) for r in rows) == _num(view.rollup.budgeted_text)
    assert sum(_num(r.invoiced_text) for r in rows) == _num(view.rollup.invoiced_text)
    assert "0.40" in render_report_html(view)
