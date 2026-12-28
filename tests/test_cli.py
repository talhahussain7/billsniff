"""The command line, end to end, with the model replaced by known answers."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from billsniff import matching, narration
from billsniff.cli import cli, doctor
from billsniff.formatting import money
from billsniff.gateways import ollama, pdf_text
from billsniff.ingest import extract, oracle
from billsniff.ingest.budget import load_budget
from billsniff.ingest.extract import parse_invoice
from billsniff.reconciliation import AttributionInvariantError, reconcile
from billsniff.reporting.pdf import render_report_html
from billsniff.reporting.viewmodel import build_view


def run(*args: object) -> Result:
    return CliRunner().invoke(cli, [str(a) for a in args])


@pytest.fixture()
def event(tmp_path: Path, sample_dir: Path) -> Path:
    """A writable copy of the sample event."""
    folder = tmp_path / "event"
    shutil.copytree(sample_dir, folder)
    return folder


@pytest.fixture()
def fake_model(canonical_invoices: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer each PDF with its hand-verified transcription."""
    by_number = {p["invoice_number"]: p for p in canonical_invoices}

    def fake(path: Path, *, model: str) -> extract.ExtractionOutcome:
        payload = next(p for n, p in by_number.items() if n in path.name)
        invoice = parse_invoice(copy.deepcopy(payload))
        return extract.ExtractionOutcome(
            source=path, invoice=invoice, oracle=oracle.check(invoice), cached=False
        )

    monkeypatch.setattr(extract, "extract_pdf", fake)


def test_help_lists_every_command() -> None:
    result = run("--help")
    assert result.exit_code == 0
    for command in ("demo", "doctor", "init", "reconcile"):
        assert command in result.output


def test_reconcile_help_lists_each_exit_code_on_its_own_line() -> None:
    lines = [line.strip() for line in run("reconcile", "--help").output.splitlines()]
    assert "0  report written" in lines
    assert "3  Ollama or a model is not available" in lines


def test_demo_needs_no_model_and_writes_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the demo must not contact Ollama")

    monkeypatch.setattr(ollama, "_client", refuse)
    result = run("demo", "--out", tmp_path / "demo")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "demo" / "report.pdf").read_bytes().startswith(b"%PDF")
    assert (tmp_path / "demo" / "result.json").exists()


def test_init_creates_an_event_that_loads(tmp_path: Path) -> None:
    folder = tmp_path / "my-event"
    result = run("init", folder)
    assert result.exit_code == 0, result.output
    assert load_budget(folder / "budget.json").lines
    assert (folder / "invoices").is_dir()


def test_init_never_overwrites_a_budget(tmp_path: Path) -> None:
    (tmp_path / "budget.json").write_text("mine")
    result = run("init", tmp_path)
    assert result.exit_code == 2
    assert (tmp_path / "budget.json").read_text() == "mine"


def test_reconcile_reads_a_folder(event: Path, fake_model: None) -> None:
    result = run("reconcile", event)
    assert result.exit_code == 0, result.output
    for heading in ("Variance:", "Findings", "Needs review", "Left out"):
        assert heading in result.output
    assert "Reading" in result.output
    saved = json.loads((event / "report" / "result.json").read_text())
    assert saved["result"]["findings"]
    assert (event / "report" / "report.pdf").exists()


def test_out_chooses_the_output_folder(event: Path, tmp_path: Path) -> None:
    out = tmp_path / "a" / "b"
    assert run("reconcile", event, "--offline", "--out", out).exit_code == 0
    assert (out / "report.pdf").exists()
    assert not (event / "report").exists()


@pytest.mark.parametrize("suffix", [".PDF", ".pdf"])
def test_pdf_extension_case_does_not_matter(
    event: Path, fake_model: None, suffix: str
) -> None:
    for path in list((event / "invoices").iterdir()):
        path.rename(path.with_suffix(suffix))
    result = run("reconcile", event)
    assert result.exit_code == 0, result.output
    assert result.output.count("Reading") == 2


def test_missing_budget_is_explained(tmp_path: Path) -> None:
    result = run("reconcile", tmp_path)
    assert result.exit_code == 2
    assert "budget.json" in result.output
    assert "billsniff init" in result.output


def test_empty_invoice_folder_is_explained(event: Path) -> None:
    shutil.rmtree(event / "invoices")
    result = run("reconcile", event)
    assert result.exit_code == 2
    assert "invoices" in result.output


@pytest.mark.parametrize("content", [b"[]", b"{", b"\xff\xfe"])
def test_a_malformed_budget_is_an_input_error(event: Path, content: bytes) -> None:
    (event / "budget.json").write_bytes(content)
    result = run("reconcile", event, "--offline")
    assert result.exit_code == 2
    assert "cannot read" in result.output


def test_only_unreadable_invoices_is_an_input_error(
    event: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(path: Path) -> str:
        raise pdf_text.PdfTextError(f"{path.name} has no text layer")

    monkeypatch.setattr(pdf_text, "pdf_to_text", unreadable)
    result = run("reconcile", event)
    assert result.exit_code == 2
    assert "no text layer" in result.output
    assert not (event / "report").exists()


@pytest.mark.parametrize("target", ["extraction", "embedding"])
def test_an_outage_is_an_error_not_a_report(
    event: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def down(*args: Any, **kwargs: Any) -> None:
        raise ollama.OllamaUnavailableError("connection refused")

    if target == "extraction":
        monkeypatch.setattr(extract, "extract_pdf", down)
        result = run("reconcile", event)
    else:
        monkeypatch.setattr(matching, "_embeddings", down)
        result = run("reconcile", event, "--offline")
    assert result.exit_code == 3
    assert "Variance" not in result.output
    assert "connection refused" in result.output
    assert "billsniff doctor" in result.output


def test_an_invariant_breach_writes_no_report(
    event: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def breach(*args: Any, **kwargs: Any) -> None:
        raise AttributionInvariantError("does not add up")

    monkeypatch.setattr("billsniff.cli.reconcile.run_pipeline", breach)
    result = run("reconcile", event, "--offline")
    assert result.exit_code == 1
    assert not (event / "report").exists()


def test_a_duplicate_is_shown_with_its_reason(event: Path) -> None:
    payload = next((event / "canonical").glob("*.json"))
    shutil.copy(payload, payload.with_name("copy.json"))
    result = run("reconcile", event, "--offline")
    assert result.exit_code == 0
    assert "Duplicate Invoice" in result.output


def test_summary_is_printed(
    event: Path, fake_model: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(narration, "narrate", lambda *a, **k: "Call the tour company.")
    result = run("reconcile", event, "--summary")
    assert result.exit_code == 0, result.output
    assert "Call the tour company." in result.output


def test_a_rejected_summary_does_not_cost_the_report(
    event: Path, fake_model: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> str:
        raise narration.NarrationError("invented numbers")

    monkeypatch.setattr(narration, "narrate", broken)
    result = run("reconcile", event, "--summary")
    assert result.exit_code == 0
    assert "summary skipped" in result.output
    assert (event / "report" / "report.pdf").exists()


def test_summary_and_offline_do_not_combine(event: Path) -> None:
    result = run("reconcile", event, "--offline", "--summary")
    assert result.exit_code == 2
    assert "--summary" in result.output


def test_the_terminal_and_the_report_state_the_same_figures(event: Path) -> None:
    output = run("reconcile", event, "--offline").output
    budget = load_budget(event / "budget.json")
    invoices = [
        parse_invoice(json.loads(p.read_text(encoding="utf-8")))
        for p in sorted((event / "canonical").glob("*.json"))
    ]
    result = reconcile(budget, invoices)
    html = render_report_html(build_view(budget, invoices, result, []))
    figures = [
        money(budget.net_total),
        money(budget.net_total + result.variance),
        money(result.variance, sign=True),
        *(money(f.impact, sign=True) for f in result.money_findings),
    ]
    for figure in figures:
        assert figure in output, figure
        assert figure in html, figure


@pytest.fixture()
def healthy(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A machine where everything is set up. Tests break one part each."""
    state: dict[str, Any] = {
        "models": [doctor.EXTRACTION_MODEL, f"{doctor.EMBEDDING_MODEL}:latest"],
        "pulled": [],
    }
    monkeypatch.setattr(pdf_text, "ensure_available", lambda: None)
    monkeypatch.setattr(ollama, "health", lambda: True)
    monkeypatch.setattr(ollama, "installed_models", lambda: state["models"])

    def pull(model: str) -> bool:
        state["pulled"].append(model)
        state["models"].append(model if ":" in model else f"{model}:latest")
        return True

    monkeypatch.setattr(doctor, "pull_model", pull)
    return state


def test_doctor_passes_on_a_ready_machine(healthy: dict[str, Any]) -> None:
    result = run("doctor")
    assert result.exit_code == 0, result.output
    assert "Ready" in result.output


def test_doctor_names_the_fix_for_a_missing_model(healthy: dict[str, Any]) -> None:
    healthy["models"].clear()
    result = run("doctor")
    assert result.exit_code == 1
    assert f"ollama pull {doctor.EXTRACTION_MODEL}" in result.output
    assert healthy["pulled"] == []


def test_doctor_pull_downloads_only_what_is_missing(healthy: dict[str, Any]) -> None:
    healthy["models"].pop()
    result = run("doctor", "--pull")
    assert result.exit_code == 0, result.output
    assert healthy["pulled"] == [doctor.EMBEDDING_MODEL]


def test_doctor_reports_ollama_down(
    healthy: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ollama, "health", lambda: False)
    result = run("doctor")
    assert result.exit_code == 1
    assert "ollama serve" in result.output
