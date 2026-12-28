"""Append-only trace of every model call."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from billsniff.config import TRACE_PATH


def prompt_fingerprint(prompt: str) -> str:
    """Short, stable identifier for a prompt version."""
    return sha256(prompt.encode("utf-8")).hexdigest()[:12]


def record(event: str, **fields: Any) -> None:
    """Append one event to the trace. Never raises: tracing must not break a run."""
    entry = {
        "ts": datetime.now(UTC).isoformat(),
        "event": event,
        **fields,
    }
    try:
        TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with TRACE_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, default=str) + "\n")
    except OSError:
        pass


@contextmanager
def timed(event: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """Trace a call with its wall-clock duration and outcome."""
    extra: dict[str, Any] = {}
    started = time.perf_counter()
    try:
        yield extra
    except Exception as exc:
        record(
            event,
            duration_ms=round((time.perf_counter() - started) * 1000),
            error=type(exc).__name__,
            **fields,
            **extra,
        )
        raise
    record(
        event,
        duration_ms=round((time.perf_counter() - started) * 1000),
        **fields,
        **extra,
    )


def read_trace(path: Path | None = None) -> list[dict[str, Any]]:
    """Load the trace."""
    target = path or TRACE_PATH
    if not target.exists():
        return []
    with target.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
