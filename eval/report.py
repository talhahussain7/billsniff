"""Render scorer output to Markdown and JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _first_upstream_stage(
    case_row: dict[str, Any], extraction_row: dict[str, Any] | None
) -> str:
    """Which stage broke first in a failing case: extraction, matching or reconcile."""
    if extraction_row is not None:
        oracle = extraction_row.get("oracle_pass_rate")
        supplier = extraction_row.get("supplier_accuracy")
        fields = extraction_row.get("field_accuracy")
        if (
            (oracle is not None and oracle < 1.0)
            or (supplier is not None and supplier < 1.0)
            or (fields is not None and fields < 1.0)
        ):
            return "extraction"
    m = case_row["matching"]
    if m["false_auto_matches"] > 0 or m["recall"] < 0.95:
        return "matching"
    return "reconciliation"


def render_markdown(report: dict[str, Any]) -> str:
    """One Markdown table per section, every metric next to its threshold."""
    lines = [f"# Eval results — {report['generated_at']}", ""]

    lines += [
        "## Extraction",
        "",
        "| model | case | documents | resamples | used cache "
        "| oracle pass rate | threshold "
        "| built to be rejected (caught / total) | field accuracy "
        "| supplier accuracy | threshold | mean latency (ms) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["extraction"]:
        lines.append(
            f"| {row['model']} | {row['case']} | {row['documents']} "
            f"| {row.get('resamples', 1)} | {_fmt(row.get('used_cache'))} "
            f"| {_fmt(row['oracle_pass_rate'])} "
            f"| {_fmt(row['oracle_pass_rate_threshold'])} "
            f"| {_fmt(row['quarantine_correct_rate'])} "
            f"({row['documents_expected_quarantined']} built to be rejected) "
            f"| {_fmt(row['field_accuracy'])} "
            f"| {_fmt(row.get('supplier_accuracy'))} "
            f"| {_fmt(row.get('supplier_accuracy_threshold'))} "
            f"| {_fmt(row['latency_ms_mean'])} |"
        )
    lines.append("")

    q = report["quarantine"]
    lines += [
        "## Quarantine",
        "",
        f"Corrupted document quarantined: **{_fmt(q['quarantined'])}** "
        f"(threshold: yes) — failures: {', '.join(q['failures']) or 'none'}",
        "",
    ]

    lines += [
        "## Cases",
        "",
        "Every case run end to end (PDFs -> model extraction -> match -> reconcile) "
        "and diffed against its own `expected_findings.json`, once per model in the "
        "sweep.",
        "",
        "| case | model | pass | first upstream stage | variance (got / want) "
        "| quarantined (got / want) | recall | false auto-matches "
        "| invariant holds |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    extraction_by_key = {(r["model"], r["case"]): r for r in report["extraction"]}
    passed = 0
    stage_counts: dict[str, int] = {}
    passed_by_model: dict[str, int] = {}
    total_by_model: dict[str, int] = {}
    for row in report["cases"]:
        rec = row["reconciliation"]
        m = row["matching"]
        model = row["model"]
        total_by_model[model] = total_by_model.get(model, 0) + 1
        if rec["exact_match"]:
            passed += 1
            passed_by_model[model] = passed_by_model.get(model, 0) + 1
        stage = (
            "-"
            if rec["exact_match"]
            else _first_upstream_stage(row, extraction_by_key.get((model, row["case"])))
        )
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
        lines.append(
            f"| {row['case']} | {model} | {_fmt(rec['exact_match'])} | {stage} "
            f"| {_fmt(rec['variance'])} / {_fmt(rec['variance_expected'])} "
            f"| {_fmt(rec['quarantined_ids']) or '[]'} / "
            f"{_fmt(rec['quarantined_ids_expected']) or '[]'} "
            f"| {_fmt(m['recall'])} | {_fmt(m['false_auto_matches'])} "
            f"| {_fmt(rec['invariant_holds_on_golden'])} |"
        )
    lines.append("")
    for model, total in total_by_model.items():
        lines.append(
            f"**{model}: {passed_by_model.get(model, 0)}/{total} cases passed.**"
        )
    lines.append("")
    lines.append(f"**{passed}/{len(report['cases'])} case runs passed overall.**")
    lines.append("")
    broken = {k: v for k, v in stage_counts.items() if k != "-"}
    if broken:
        attribution = ", ".join(
            f"{count} {stage}" for stage, count in sorted(broken.items())
        )
        lines.append(f"**Failures by first upstream stage: {attribution}.**")
        lines.append("")

    for row in report["cases"]:
        rec = row["reconciliation"]
        if rec["exact_match"]:
            continue
        stage = _first_upstream_stage(
            row, extraction_by_key.get((row["model"], row["case"]))
        )
        lines.append(f"### {row['case']} / {row['model']} — diff ({stage})")
        lines.append("")
        for finding in rec["missing_findings"]:
            lines.append(f"- MISSING `{finding}`")
        for finding in rec["unexpected_findings"]:
            lines.append(f"- UNEXPECTED `{finding}`")
        lines.append("")

    return "\n".join(lines)


def write_results(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """Write `report` as Markdown and JSON under `out_dir`. Returns the two paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = report["generated_at"].replace(":", "").replace("-", "")
    md_path = out_dir / f"{stamp}.md"
    json_path = out_dir / f"{stamp}.json"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return md_path, json_path


def now_iso() -> str:
    """The current UTC timestamp, for the report header and filenames."""
    return datetime.now(UTC).isoformat(timespec="seconds")
