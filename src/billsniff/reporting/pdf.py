"""Renders the PDF report."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from billsniff.domain import Budget, Invoice, ReconciliationResult
from billsniff.reporting.viewmodel import ReportView, build_view

TEMPLATE_DIR = Path(__file__).parent / "templates"


class ReportError(RuntimeError):
    """The PDF cannot be produced on this machine."""


def ensure_renderer() -> Any:
    """Return WeasyPrint's HTML class, or raise ReportError with the fix."""
    try:
        from weasyprint import HTML  # type: ignore[import-untyped]
    except OSError as exc:
        raise ReportError(
            "Pango not found. Install it: `brew install pango` or "
            "`apt install libpango-1.0-0 libpangoft2-1.0-0`."
        ) from exc
    return HTML


def render_report_html(view: ReportView) -> str:
    """Fill the report template. A field the template lacks raises an error."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=True,
        undefined=StrictUndefined,
    )
    return env.get_template("report.html.jinja").render(v=view)


def refuse_fetch(url: str, *args: Any, **kwargs: Any) -> Any:
    """URL fetcher that blocks every request. The report is self-contained."""
    raise ValueError(f"the report may not load external resources: {url}")


def render_pdf(
    budget: Budget,
    invoices: list[Invoice],
    result: ReconciliationResult,
    extraction_failures: list[dict[str, Any]],
    out_path: Path,
    narration: str | None = None,
) -> None:
    """Write the report for one reconciliation to `out_path`."""
    html_class = ensure_renderer()
    for name in ("weasyprint", "fontTools"):
        logging.getLogger(name).setLevel(logging.ERROR)
    view = build_view(
        budget, invoices, result, extraction_failures, narration=narration
    )
    html = render_report_html(view)
    html_class(string=html, url_fetcher=refuse_fetch).write_pdf(str(out_path))
