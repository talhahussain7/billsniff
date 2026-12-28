"""Settings. Each `BILLSNIFF_*` environment variable overrides one of them."""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

PACKAGE_DIR = Path(__file__).resolve().parent
PROMPT_DIR = PACKAGE_DIR / "prompts"
SAMPLE_DIR = PACKAGE_DIR / "sample"
EMBEDDING_DIR = PACKAGE_DIR / "embeddings"
STARTER_BUDGET = PACKAGE_DIR / "starter" / "budget.json"


def load_prompt(name: str) -> str:
    """The text of one prompt file."""
    return (PROMPT_DIR / name).read_text(encoding="utf-8").strip()


def normalise_ollama_host(raw: str) -> str:
    """A base URL from any form Ollama itself accepts in OLLAMA_HOST."""
    raw = raw.strip().rstrip("/")
    if not raw:
        return "http://localhost:11434"
    has_scheme = "://" in raw
    parts = urlsplit(raw if has_scheme else f"http://{raw}")
    host = "127.0.0.1" if parts.hostname in ("0.0.0.0", "::") else parts.hostname
    if host and ":" in host:
        host = f"[{host}]"
    port = parts.port or (None if has_scheme else 11434)
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


CACHE_DIR = Path(os.getenv("BILLSNIFF_CACHE") or Path.home() / ".cache" / "billsniff")
TRACE_PATH = CACHE_DIR / "trace.jsonl"

OLLAMA_HOST = normalise_ollama_host(os.getenv("OLLAMA_HOST", ""))
EXTRACTION_MODEL = os.getenv("BILLSNIFF_EXTRACTION_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("BILLSNIFF_EMBEDDING_MODEL", "nomic-embed-text")
NARRATION_MODEL = os.getenv("BILLSNIFF_NARRATION_MODEL", EXTRACTION_MODEL)
MODEL_TEMPERATURE = 0.0

OLLAMA_LOAD_SECONDS = float(os.getenv("BILLSNIFF_LOAD_TIMEOUT", "300"))
OLLAMA_IDLE_SECONDS = float(os.getenv("BILLSNIFF_IDLE_TIMEOUT", "60"))
OLLAMA_MAX_TOKENS = int(os.getenv("BILLSNIFF_MAX_TOKENS", "8192"))

REPORTING_FLOOR = Decimal("1.00")

MATCH_AUTO_THRESHOLD = 0.65
MATCH_CANDIDATE_THRESHOLD = 0.60
DISCRIMINATIVE_IDF_THRESHOLD = 0.5
