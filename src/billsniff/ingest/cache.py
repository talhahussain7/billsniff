"""Content-addressed extraction cache."""

from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from billsniff.config import CACHE_DIR


def _entry(pdf_path: Path, model: str, recipe: str) -> Path:
    digest = sha256(pdf_path.read_bytes()).hexdigest()
    safe_model = re.sub(r"[^A-Za-z0-9._-]", "_", model)
    return CACHE_DIR / "extractions" / f"{digest}-{safe_model}-{recipe}.json"


def get(pdf_path: Path, model: str, recipe: str) -> dict[str, Any] | None:
    """Return the cached canonical payload for this PDF, model and recipe, or None."""
    entry = _entry(pdf_path, model, recipe)
    if not entry.exists():
        return None
    result: dict[str, Any] = json.loads(entry.read_text(encoding="utf-8"))
    return result


def put(pdf_path: Path, model: str, recipe: str, payload: dict[str, Any]) -> None:
    """Store one canonical payload under the PDF's content hash, model and recipe."""
    entry = _entry(pdf_path, model, recipe)
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(json.dumps(payload, indent=2), encoding="utf-8")
