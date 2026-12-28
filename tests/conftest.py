"""Shared test data and isolation from the user's machine."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pytest

os.environ["BILLSNIFF_CACHE"] = tempfile.mkdtemp(prefix="billsniff-tests-")

from billsniff.config import SAMPLE_DIR


def _load(name: str) -> Any:
    return json.loads((SAMPLE_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def sample_dir() -> Path:
    return SAMPLE_DIR


@pytest.fixture(scope="session")
def offer_json() -> Any:
    return _load("budget.json")


@pytest.fixture(scope="session")
def canonical_invoices() -> list[Any]:
    paths = sorted((SAMPLE_DIR / "canonical").glob("*.json"))
    return [json.loads(p.read_text(encoding="utf-8")) for p in paths]


@pytest.fixture(scope="session")
def expected_findings() -> Any:
    return _load("expected_findings.json")


@pytest.fixture(scope="session")
def invoice_pdfs() -> list[Path]:
    return sorted((SAMPLE_DIR / "invoices").glob("*.pdf"))
