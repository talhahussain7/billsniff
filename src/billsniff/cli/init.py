"""`billsniff init`: create a folder to fill in."""

from __future__ import annotations

import shutil
from pathlib import Path

import click

from billsniff.cli.formatting import success
from billsniff.config import STARTER_BUDGET


@click.command("init")
@click.argument("folder", type=click.Path(file_okay=False, path_type=Path))
def init_command(folder: Path) -> None:
    """Create FOLDER with an example budget and a place for invoices."""
    budget = folder / "budget.json"
    if budget.exists():
        raise click.UsageError(f"{budget} already exists, so nothing was changed.")
    (folder / "invoices").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(STARTER_BUDGET, budget)

    success(f"Created {folder}")
    click.echo(f"  1. Edit {budget} with what was agreed.")
    click.echo(f"  2. Put the supplier PDFs in {folder / 'invoices'}")
    click.echo(f'  3. Run: billsniff reconcile "{folder}"')
