"""Score the matching tier against known-correct pairings."""

from __future__ import annotations

from billsniff.matching import MatchResult


def score_matching(
    result: MatchResult, known_pairings: dict[str, str | None]
) -> dict[str, float | int]:
    """Precision, recall and false auto-matches against known-correct pairings."""
    predicted: dict[str, str] = {
        f"{ref.invoice_id}:{ref.line_index}": m.budget_line_id
        for m in result.matches
        for ref in m.invoice_lines
    }
    truthy = {k: v for k, v in known_pairings.items() if v is not None}
    correct = sum(1 for k, v in truthy.items() if predicted.get(k) == v)
    false_auto = sum(1 for k, v in predicted.items() if known_pairings.get(k) != v)
    return {
        "recall": correct / len(truthy) if truthy else 1.0,
        "precision": correct / len(predicted) if predicted else 1.0,
        "false_auto_matches": false_auto,
        "auto_bound": len(predicted),
        "escalated": len(result.needs_review),
    }
