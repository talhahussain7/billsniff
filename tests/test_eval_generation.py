"""Case generation is reproducible: same catalog, same layouts, every run."""

from __future__ import annotations

import os
import subprocess
import sys

from eval.generator.catalog import CATALOG, LAYOUTS


def test_layout_assignment_is_stable_across_processes() -> None:
    """Two fresh interpreters (different hash seeds) pick the same layouts."""
    script = (
        "from eval.generator.generate import case_scenarios\n"
        "for name, scenario in sorted(case_scenarios().items()):\n"
        "    print(name, sorted({inv.layout for inv in scenario.invoices}))\n"
    )
    runs = [
        subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        ).stdout
        for seed in ("1", "2")
    ]
    assert runs[0] == runs[1]


def test_layout_assignment_spreads_across_available_layouts() -> None:
    """Every layout in the catalog is exercised by construction, not chance."""
    from eval.generator.generate import case_scenarios

    used = {
        layout
        for scenario in case_scenarios().values()
        for layout in {inv.layout for inv in scenario.invoices}
    }
    assert used == set(LAYOUTS)


def test_tuple_positions_cover_every_catalog_row() -> None:
    from eval.generator.catalog import _TUPLE_POSITIONS

    assert set(_TUPLE_POSITIONS) == {tuple_id for tuple_id, _, _ in CATALOG}


def test_no_two_cases_render_an_identical_set_of_line_numbers() -> None:
    """Every case is a distinct Event, not the same numbers relabelled."""
    from eval.generator.generate import case_scenarios

    seen: dict[frozenset[tuple[float, float, float]], str] = {}
    for name, scenario in sorted(case_scenarios().items()):
        line_numbers = frozenset(
            (round(line.qty, 2), round(line.unit_price, 2), round(line.vat, 2))
            for invoice in scenario.invoices
            for line in invoice.lines
        )
        collision = seen.get(line_numbers)
        assert collision is None, f"{name} duplicates {collision}'s line numbers"
        seen[line_numbers] = name
