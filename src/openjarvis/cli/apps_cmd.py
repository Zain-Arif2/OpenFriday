"""Inspect the Start Menu app index and trusted desktop apps."""

from __future__ import annotations

import click


@click.group("apps")
def apps() -> None:
    """Index installed apps and manage trusted launch approvals."""


@apps.command("list")
def list_apps() -> None:
    """List shortcuts from the cached Start Menu index."""
    from openjarvis.tools.desktop_apps import StartMenuIndex

    entries = StartMenuIndex().list()
    if not entries:
        click.echo("No Start Menu shortcuts found. Run 'friday apps refresh'.")
        return
    for entry in entries:
        click.echo(f"{entry.name}\t{entry.path}")
    click.echo(f"Total: {len(entries)} app shortcut(s)")


@apps.command("refresh")
def refresh_apps() -> None:
    """Refresh the read-only Start Menu shortcut index."""
    from openjarvis.tools.desktop_apps import StartMenuIndex

    entries = StartMenuIndex().refresh()
    click.echo(f"Indexed {len(entries)} app shortcut(s).")


@apps.group("trust")
def trust() -> None:
    """List or remove apps approved with the 'yes, always' choice."""


@trust.command("list")
def list_trusted() -> None:
    """List trusted app shortcut names and paths."""
    from openjarvis.tools.desktop_apps import TrustedApps

    entries = TrustedApps().entries()
    if not entries:
        click.echo("No trusted apps.")
        return
    for entry in entries:
        click.echo(f"{entry['name']}\t{entry['path']}")


@trust.command("remove")
@click.argument("name")
def remove_trusted(name: str) -> None:
    """Remove a trusted app by its indexed name."""
    from openjarvis.tools.desktop_apps import TrustedApps

    if TrustedApps().remove(name):
        click.echo(f"Removed trusted app: {name}")
    else:
        click.echo(f"Trusted app not found: {name}")
        raise click.ClickException("No matching trusted app was removed.")
