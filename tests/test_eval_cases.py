"""Corpus-level checks on the synthetic case catalog (`eval/cases/tuples.py`)."""

from __future__ import annotations

from eval.generator.catalog import CATALOG, SGL_ROOM_WORDINGS
from eval.generator.engine import derive_findings
from eval.generator.generate import case_scenarios

_SCENARIOS = case_scenarios()
_GOLDEN = {name: derive_findings(scenario) for name, scenario in _SCENARIOS.items()}


def test_catalog_contains_a_case_with_several_finding_classes() -> None:
    """At least one Event carries three or more distinct Finding classes."""
    max_classes = max(
        len({f["finding_class"] for f in golden["findings"]})
        for golden in _GOLDEN.values()
    )
    assert max_classes >= 3, (
        "no case in the corpus combines three or more distinct Finding "
        f"classes on one Event (max found: {max_classes})"
    )


def test_multi_supplier_line_becomes_one_cross_supplier_finding() -> None:
    """The case that most stresses the Attribution Invariant."""
    combined = next(
        golden for name, golden in _GOLDEN.items() if golden["tuple_id"] == "T36"
    )
    by_budget_line: dict[str | None, list[str]] = {}
    for f in combined["findings"]:
        by_budget_line.setdefault(f["budget_line_id"], []).append(f["finding_class"])

    cross_supplier_lines = [
        bid
        for bid, classes in by_budget_line.items()
        if "CROSS_SUPPLIER_DUPLICATE" in classes
    ]
    assert cross_supplier_lines, "T36 must contain a Cross-Supplier Duplicate Finding"
    for bid in cross_supplier_lines:
        classes = by_budget_line[bid]
        assert "QUANTITY_VARIANCE" not in classes
        assert "PRICE_VARIANCE" not in classes


def test_catalog_has_more_than_two_finding_classes_on_at_least_one_event() -> None:
    """At least one Event must combine several Finding classes at once."""
    counts = [len(golden["findings"]) for golden in _GOLDEN.values()]
    assert max(counts) > 2


def _dangerous_dup_cases() -> list[tuple[str, dict]]:
    return [
        (name, golden)
        for name, golden in _GOLDEN.items()
        if golden["tuple_id"] in {"T18", "T19"}
    ]


def test_near_duplicate_guard_cases_produce_a_finding_on_both_lines() -> None:
    """T18/T19 dangerous near-duplicate pairs must each carry two Findings."""
    cases = _dangerous_dup_cases()
    assert cases, "expected T18/T19 dangerous near-duplicate cases in the corpus"
    for name, golden in cases:
        money_findings = [f for f in golden["findings"] if f["kind"] == "money"]
        budget_lines = {f["budget_line_id"] for f in money_findings}
        assert len(money_findings) == 2, (
            f"{name}: expected exactly 2 money Findings (one per near-duplicate "
            f"line) so a wrong merge changes the result; got {money_findings}"
        )
        assert len(budget_lines) == 2, (
            f"{name}: the 2 Findings must attribute to 2 different Budget "
            f"Lines, not collapse onto one"
        )


def test_near_duplicate_guard_would_catch_a_wrong_merge() -> None:
    """Deleting one of the two near-duplicate Findings must change the result."""
    cases = _dangerous_dup_cases()
    for name, golden in cases:
        assert len(golden["findings"]) >= 2, f"{name} has nothing to merge away"
        merged = {**golden, "findings": golden["findings"][:1]}
        assert merged != golden


def test_all_five_safe_wordings_are_generated() -> None:
    """Every wording in `SGL_ROOM_WORDINGS` appears in the generated corpus."""
    descriptions = {
        line.description
        for scenario in _SCENARIOS.values()
        for invoice in scenario.invoices
        for line in invoice.lines
    }
    for wording in SGL_ROOM_WORDINGS:
        assert wording in descriptions, f"{wording!r} never generated in any case"


def test_all_five_safe_wordings_bind_to_the_same_budget_line() -> None:
    """T20's safe cluster: every wording binds to the one Budget Line."""
    t20_cases = [
        (name, scenario)
        for name, scenario in _SCENARIOS.items()
        if scenario.tuple_id == "T20"
    ]
    assert t20_cases, "expected T20 safe-cluster cases in the corpus"
    for name, scenario in t20_cases:
        assert len(scenario.budget_lines) == 1, name
        budget_line_id = scenario.budget_lines[0].id
        wordings_seen = {
            line.description for invoice in scenario.invoices for line in invoice.lines
        }
        assert wordings_seen == set(SGL_ROOM_WORDINGS), (
            f"{name}: expected all 5 wordings, got {sorted(wordings_seen)}"
        )
        golden = _GOLDEN[name]
        bound_lines = {
            bid for bid in golden["known_pairings"].values() if bid is not None
        }
        assert bound_lines == {budget_line_id}, (
            f"{name}: every wording must bind to {budget_line_id!r}, "
            f"known_pairings={golden['known_pairings']}"
        )
        assert all(v == budget_line_id for v in golden["known_pairings"].values()), name


def test_attribution_invariant_holds_across_every_generated_case() -> None:
    """Re-check the Attribution Invariant independently of generation."""
    from decimal import Decimal

    assert len(_GOLDEN) == 2 * len(CATALOG)
    for name, golden in _GOLDEN.items():
        inv = golden["attribution_invariant"]
        sum_money = Decimal(inv["sum_money_findings"])
        sum_review = Decimal(inv["sum_needs_review_net"])
        sum_not_invoiced = Decimal(inv["sum_not_invoiced"])
        variance = Decimal(inv["variance"])
        identity_lhs = sum_money + sum_review - sum_not_invoiced
        assert abs(identity_lhs - variance) <= Decimal("0.01"), (
            f"{name}: Attribution Invariant does not hold: "
            f"{sum_money} + {sum_review} - {sum_not_invoiced} "
            f"= {identity_lhs} != {variance}"
        )
