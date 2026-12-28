"""Bind Invoice Lines to Budget Lines, or refuse and leave them for a person."""

from __future__ import annotations

import json
import math
import os
import re
import threading
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np

from billsniff.config import (
    CACHE_DIR,
    DISCRIMINATIVE_IDF_THRESHOLD,
    EMBEDDING_DIR,
    EMBEDDING_MODEL,
    MATCH_AUTO_THRESHOLD,
    MATCH_CANDIDATE_THRESHOLD,
)
from billsniff.domain import (
    Budget,
    BudgetLine,
    Invoice,
    InvoiceLine,
    InvoiceLineRef,
)


@dataclass(frozen=True, slots=True)
class Match:
    """A binding of one BudgetLine to the InvoiceLines that pay for it."""

    budget_line_id: str
    invoice_lines: tuple[InvoiceLineRef, ...]


@dataclass(frozen=True, slots=True)
class MatchResult:
    """The matcher's verdict on every InvoiceLine of every Invoice."""

    matches: tuple[Match, ...]
    needs_review: tuple[InvoiceLineRef, ...]
    unbudgeted: tuple[InvoiceLineRef, ...]


def _tokens(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z0-9][a-z0-9-]*", text.lower()))


def _lexical(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _unit_rows(vectors: list[list[float]]) -> Any:
    """`vectors` as a matrix of unit rows, so a dot product is a cosine."""
    matrix = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


_CACHE_LOCK = threading.Lock()


def _read_vectors(path: Path) -> dict[str, list[float]]:
    if not path.exists():
        return {}
    vectors: dict[str, list[float]] = json.loads(path.read_text(encoding="utf-8"))
    return vectors


def _embeddings(
    texts: list[str], model: str = EMBEDDING_MODEL
) -> dict[str, list[float]]:
    """Vectors for `texts`, from the bundled and local caches, then from Ollama."""
    path = CACHE_DIR / "embeddings" / f"{re.sub(r'[^A-Za-z0-9._-]', '_', model)}.json"
    cache = _read_vectors(EMBEDDING_DIR / f"{model}.json")
    cache |= _read_vectors(path)
    keyed = {text: sha256(text.encode("utf-8")).hexdigest() for text in texts}
    missing = sorted({t for t, k in keyed.items() if k not in cache})
    if missing:
        from billsniff.gateways.ollama import embed

        fresh = {
            keyed[text]: vector
            for text, vector in zip(missing, embed(missing, model=model), strict=True)
        }
        cache |= fresh
        with _CACHE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".tmp")
            partial.write_text(json.dumps(_read_vectors(path) | fresh), "utf-8")
            os.replace(partial, path)
    return {text: cache[key] for text, key in keyed.items()}


@dataclass(frozen=True, slots=True)
class _Candidate:
    line: BudgetLine
    score: float


def _idf_table(descriptions: list[str]) -> dict[str, float]:
    """Inverse document frequency of each token, normalised to [0, 1]."""
    doc_tokens = [_tokens(d) for d in descriptions]
    n = len(doc_tokens)
    df: dict[str, int] = {}
    for toks in doc_tokens:
        for t in toks:
            df[t] = df.get(t, 0) + 1
    ceiling = math.log(n) if n > 1 else 1.0
    return {t: (math.log(n / c) / ceiling if ceiling else 0.0) for t, c in df.items()}


def _discriminative_conflict(
    a: frozenset[str], b: frozenset[str], idf: dict[str, float]
) -> bool:
    diff = a ^ b
    return any(idf.get(tok, 0.0) >= DISCRIMINATIVE_IDF_THRESHOLD for tok in diff)


def _interchangeable(
    lines: list[BudgetLine], billed: InvoiceLine, supplier: str, bound: set[str]
) -> BudgetLine:
    """Pick between Budget Lines with one name and one price: the total is the same."""
    return min(
        lines,
        key=lambda bl: (
            bl.supplier_name not in (None, supplier),
            bl.line_id in bound,
            bl.quantity != billed.quantity,
        ),
    )


def _confirm(
    billed: InvoiceLine,
    supplier: str,
    candidates: list[_Candidate],
    idf: dict[str, float],
    bound: set[str],
) -> BudgetLine | None:
    """The one Budget Line the evidence settles on, or None for Needs Review."""
    desc_tokens = _tokens(billed.description)
    unit_price = billed.unit_price
    cleared = [c for c in candidates if c.score >= MATCH_AUTO_THRESHOLD]
    if not cleared:
        return None

    top = cleared[0]
    top_tokens = _tokens(top.line.name)
    rivals = [
        c
        for c in cleared[1:]
        if _tokens(c.line.name) == top_tokens
        or _discriminative_conflict(top_tokens, _tokens(c.line.name), idf)
    ]
    if rivals:
        priced = [c.line for c in [top, *rivals] if c.line.unit_price_net == unit_price]
        if len({_tokens(line.name) for line in priced}) != 1:
            return None
        return _interchangeable(priced, billed, supplier, bound)

    if _discriminative_conflict(desc_tokens, _tokens(top.line.name), idf):
        return top.line if top.line.unit_price_net == unit_price else None
    return top.line


def match(budget: Budget, invoices: list[Invoice]) -> MatchResult:
    """Bind every InvoiceLine to a BudgetLine, or refuse and say why."""
    descriptions = sorted(
        {ln.description for inv in invoices for ln in inv.lines}
        | {bl.name for bl in budget.lines}
    )
    vectors = _embeddings(descriptions)
    idf = _idf_table(descriptions)
    budget_tokens = {bl.line_id: _tokens(bl.name) for bl in budget.lines}

    order = {text: row for row, text in enumerate(descriptions)}
    unit = _unit_rows([vectors[text] for text in descriptions])
    budget_rows = [order[bl.name] for bl in budget.lines]
    cosine = (unit @ unit[budget_rows].T).tolist() if budget_rows else []

    bound: dict[str, list[InvoiceLineRef]] = {}
    needs_review: list[InvoiceLineRef] = []
    unbudgeted: list[InvoiceLineRef] = []

    for invoice in invoices:
        for index, line in enumerate(invoice.lines, start=1):
            ref = InvoiceLineRef(invoice_id=invoice.invoice_id, line_index=index)
            desc_tokens = _tokens(line.description)
            similarity = cosine[order[line.description]] if budget_rows else []
            candidates = sorted(
                (
                    _Candidate(
                        line=bl,
                        score=0.5 * similarity[column]
                        + 0.5 * _lexical(desc_tokens, budget_tokens[bl.line_id]),
                    )
                    for column, bl in enumerate(budget.lines)
                ),
                key=lambda c: c.score,
                reverse=True,
            )
            cleared = [c for c in candidates if c.score >= MATCH_CANDIDATE_THRESHOLD]
            if not cleared:
                nearest = candidates[0] if candidates else None
                if (
                    nearest is not None
                    and desc_tokens <= budget_tokens[nearest.line.line_id]
                ):
                    needs_review.append(ref)
                else:
                    unbudgeted.append(ref)
                continue
            candidates = cleared
            confirmed = _confirm(
                line, invoice.supplier_name, candidates, idf, set(bound)
            )
            if confirmed is None:
                needs_review.append(ref)
            else:
                bound.setdefault(confirmed.line_id, []).append(ref)

    matches = tuple(
        Match(budget_line_id=bl.line_id, invoice_lines=tuple(bound[bl.line_id]))
        for bl in budget.lines
        if bl.line_id in bound
    )
    return MatchResult(
        matches=matches,
        needs_review=tuple(needs_review),
        unbudgeted=tuple(unbudgeted),
    )
