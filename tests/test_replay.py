"""Every evaluation case with a perfect reading must match its known answers."""

from __future__ import annotations

import pytest

from billsniff.ingest.budget import parse_budget
from eval.datasets import Case, cases
from eval.scorers.reconciliation import score_reconciliation

CASES = cases()


def _replay(case: Case, expected: dict) -> dict:
    invoices = list(case.canonical_invoices().values())
    return score_reconciliation(parse_budget(case.budget()), invoices, expected)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_case_matches_its_known_answers(case: Case) -> None:
    result = _replay(case, case.expected_findings())
    assert result["exact_match"], result


def test_a_wrong_answer_key_is_noticed() -> None:
    expected = CASES[0].expected_findings()
    drifted = {**expected, "findings": expected["findings"][1:]}
    assert not _replay(CASES[0], drifted)["exact_match"]
