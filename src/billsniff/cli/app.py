"""The `billsniff` command group."""

from __future__ import annotations

import click

from billsniff import __version__
from billsniff.cli.demo import demo_command
from billsniff.cli.doctor import doctor_command
from billsniff.cli.init import init_command
from billsniff.cli.reconcile import reconcile_command


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="billsniff")
def cli() -> None:
    """Sniff out what's wrong with your supplier invoices.

    Try `billsniff demo` first: it needs no AI model and no setup.
    """


cli.add_command(demo_command)
cli.add_command(init_command)
cli.add_command(reconcile_command)
cli.add_command(doctor_command)
