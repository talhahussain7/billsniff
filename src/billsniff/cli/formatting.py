"""Terminal styling shared by the commands."""

from __future__ import annotations

from collections.abc import Sequence

import click


def success(message: str) -> None:
    """Print `message` in green."""
    click.secho(message, fg="green")


def error(message: str) -> None:
    """Print `message` in red to stderr."""
    click.secho(message, fg="red", err=True)


def section(title: str) -> None:
    """Print a blank line and a bold title."""
    click.echo()
    click.secho(title, fg="cyan", bold=True)


def signed(amount: str) -> str:
    """Style a signed amount: over budget is red, under budget is green."""
    if "+" in amount:
        return click.style(amount, fg="bright_red", bold=True)
    if "-" in amount:
        return click.style(amount, fg="green")
    return amount


def label(text: str) -> str:
    """Style a category name."""
    return click.style(text, fg="blue")


def truncate(text: str, width: int = 60) -> str:
    """Shorten `text` to `width` characters, marking the cut."""
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    """Print left-aligned columns under a rule, or "none"."""
    if not rows:
        click.echo("  none")
        return
    widths = [
        max(len(cell) for cell in column) for column in zip(headers, *rows, strict=True)
    ]
    for cells in (headers, ["─" * width for width in widths], *rows):
        padded = (cell.ljust(width) for cell, width in zip(cells, widths, strict=True))
        click.echo("  " + "  ".join(padded).rstrip())
