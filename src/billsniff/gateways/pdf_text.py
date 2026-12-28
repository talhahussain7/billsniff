"""Render a PDF to text via poppler's `pdftotext -layout`."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class PdfTextError(RuntimeError):
    """Raised when a PDF cannot be rendered to text."""


class PopplerMissingError(PdfTextError):
    """Poppler is not installed, so no PDF can be read."""


def ensure_available() -> None:
    """Fail early and legibly if poppler is missing."""
    if shutil.which("pdftotext") is None:
        raise PopplerMissingError(
            "pdftotext not found. Install poppler (`brew install poppler`)."
        )


def pdf_to_text(path: Path) -> str:
    """Return the text layer of `path`, with column alignment preserved."""
    ensure_available()
    if not path.exists():
        raise PdfTextError(f"No such PDF: {path}")

    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfTextError(f"pdftotext timed out on {path.name}") from exc
    if result.returncode != 0:
        raise PdfTextError(f"pdftotext failed on {path.name}: {result.stderr.strip()}")

    text = result.stdout
    if not text.strip():
        raise PdfTextError(
            f"{path.name} has no text layer — it is probably scanned. "
            "OCR is out of scope."
        )
    return text
