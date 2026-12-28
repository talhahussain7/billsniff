"""`billsniff demo`: reconcile the bundled sample event."""

from __future__ import annotations

from pathlib import Path

import click

from billsniff.cli.reconcile import run
from billsniff.config import SAMPLE_DIR


@click.command("demo")
@click.option(
    "--out",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("billsniff-demo"),
    show_default=True,
    help="Folder for the report.",
)
def demo_command(out: Path) -> None:
    """Reconcile a sample event, without an AI model.

    The sample invoices are already transcribed, so this shows the checking and
    the report, not the PDF reading.
    """
    run(SAMPLE_DIR, out, offline=True)
