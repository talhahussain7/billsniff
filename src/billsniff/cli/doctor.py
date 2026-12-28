"""`billsniff doctor`: check that this machine can read invoices."""

from __future__ import annotations

import subprocess

import click

from billsniff.cli.formatting import error, success
from billsniff.config import EMBEDDING_MODEL, EXTRACTION_MODEL, OLLAMA_HOST
from billsniff.gateways import ollama, pdf_text
from billsniff.reporting.pdf import ReportError, ensure_renderer


def pull_model(model: str) -> bool:
    """Download `model` with the Ollama command line, showing its progress."""
    try:
        return subprocess.run(["ollama", "pull", model], check=False).returncode == 0
    except FileNotFoundError:
        return False


def _check_pdf_tools() -> bool:
    ok = True
    try:
        pdf_text.ensure_available()
        success("PDF reader     ok")
    except pdf_text.PdfTextError as exc:
        error(f"PDF reader     missing: {exc}")
        ok = False
    try:
        ensure_renderer()
        success("PDF writer     ok")
    except ReportError as exc:
        error(f"PDF writer     missing: {exc}")
        ok = False
    return ok


def _check_models(pull: bool) -> bool:
    if not ollama.health():
        error(f"Ollama         not running at {OLLAMA_HOST}. Start it: ollama serve")
        return False
    success(f"Ollama         ok ({OLLAMA_HOST})")
    ok = True
    for model in (EXTRACTION_MODEL, EMBEDDING_MODEL):
        present = ollama.is_installed(model, ollama.installed_models())
        if not present and pull:
            present = pull_model(model)
        if present:
            success(f"Model          ok ({model})")
        else:
            error(f"Model          missing. Install it: ollama pull {model}")
            ok = False
    return ok


@click.command("doctor")
@click.option("--pull", is_flag=True, help="Download any missing model.")
def doctor_command(pull: bool) -> None:
    """Check the PDF tools, Ollama and the models."""
    tools_ok = _check_pdf_tools()
    models_ok = _check_models(pull)
    if not (tools_ok and models_ok):
        error("\nNot ready. `billsniff demo` only needs the PDF writer.")
        raise SystemExit(1)
    success("\nReady.")
