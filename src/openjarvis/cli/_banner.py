"""Startup banner for OpenFriday."""

from __future__ import annotations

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
