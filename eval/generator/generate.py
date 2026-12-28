"""Rebuilds `eval/cases/` from the catalog: `python -m eval.generator.generate`."""

from __future__ import annotations

import shutil
from dataclasses import replace

from eval.datasets import CASES_DIR
from eval.generator.catalog import CATALOG
from eval.generator.engine import Scenario, write_case

VARIANTS_PER_TUPLE = 2


def case_scenarios() -> dict[str, Scenario]:
    """Every generated case's `Scenario`, keyed by case name."""
    scenarios = [
        replace(builder(variant), dims={**dims, "variant": str(variant)})
        for _, dims, builder in CATALOG
        for variant in range(VARIANTS_PER_TUPLE)
    ]
    return {f"case-{n}": scenario for n, scenario in enumerate(scenarios, start=1)}


def main() -> None:
    """Replace every generated case."""
    for stale in CASES_DIR.glob("case-*"):
        shutil.rmtree(stale)
    for name, scenario in case_scenarios().items():
        findings = write_case(scenario, CASES_DIR / name)["findings"]
        print(f"{name}: {scenario.name} ({len(findings)} findings)")


if __name__ == "__main__":
    main()
