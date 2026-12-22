"""Startup banner for OpenFriday."""

from __future__ import annotations

import click

_WORDMARK = ("OPENFRIDAY",)

_TAGLINE = "A local-first personal AI assistant"


def print_banner(quiet: bool = False) -> None:
    """Print the OpenFriday startup banner. No-op when quiet."""
    if quiet:
        return
    try:
        from rich.console import Console

        console = Console()
        for line in _WORDMARK:
            console.print(
                line, style="bold bright_yellow", highlight=False, markup=False
            )
        console.print(
            f"      {_TAGLINE}", style="yellow", highlight=False, markup=False
        )
        console.print()
    except ImportError:
        for line in _WORDMARK:
            print(line)
        print(f"      {_TAGLINE}")
        print()


def print_cli_banner() -> None:
    """Print the banner unless the root CLI command was run with ``--quiet``."""
    ctx = click.get_current_context(silent=True)
    root_obj = ctx.find_root().obj if ctx is not None else None
    print_banner(quiet=bool((root_obj or {}).get("quiet", False)))
