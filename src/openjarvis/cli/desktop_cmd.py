"""CLI commands for desktop control level, kill switch, and audit log."""

from __future__ import annotations

import click
from rich.console import Console
from rich.table import Table

from openjarvis.core.config import load_config
from openjarvis.tools._desktop_policy import (
    get_effective_desktop_level,
    read_desktop_audit_log,
    set_session_desktop_level,
    trigger_kill_switch,
)

LEVEL_DESCRIPTIONS = {
    0: "open_app only (apps, URLs, folders, new_folder with approval)",
    1: "adds open_file, open_url/web search, window_control, media_control, screen_look",
    2: "adds approval-gated input_control (click, scroll, type, hotkey)",
    3: "adds multi-step task_plan (max 15 steps, window checks, send confirmation)",
}


@click.group("desktop")
def desktop() -> None:
    """Inspect or manage OpenFriday's tiered desktop control policy."""


@desktop.command("level")
@click.argument("new_level", required=False, type=click.IntRange(0, 3))
def desktop_level(new_level: int | None) -> None:
    """Show or set the desktop control level (0-3)."""
    console = Console()
    cfg = load_config()
    if new_level is None:
        current = get_effective_desktop_level(cfg)
        console.print(
            f"Desktop level: [cyan]{current}[/cyan] — {LEVEL_DESCRIPTIONS[current]}"
        )
        return

    set_session_desktop_level(new_level)
    try:
        from openjarvis.cli.config_cmd import _set_config_value

        _set_config_value("desktop.level", str(new_level))
    except Exception:
        pass
    console.print(
        f"[green]Desktop level set to {new_level}[/green] — "
        f"{LEVEL_DESCRIPTIONS[new_level]}"
    )


@desktop.command("stop")
def desktop_stop() -> None:
    """Trigger the kill switch and drop desktop level to 0."""
    trigger_kill_switch()
    Console().print("[yellow]Desktop kill switch triggered. Level reset to 0.[/yellow]")


@desktop.command("log")
@click.option("-n", "--limit", default=20, type=int, help="Number of entries to show.")
def desktop_log(limit: int) -> None:
    """Show recent entries from the sanitized desktop audit log."""
    console = Console()
    entries = read_desktop_audit_log(limit=limit)
    if not entries:
        console.print("[dim]No desktop audit log entries yet.[/dim]")
        return

    table = Table(title="Desktop Audit Log")
    table.add_column("Time", style="dim")
    table.add_column("Action", style="cyan")
    table.add_column("Target")
    table.add_column("Approved")
    table.add_column("Status")
    for item in entries:
        table.add_row(
            str(item.get("time", "")),
            str(item.get("action", "")),
            str(item.get("target", "")),
            "yes" if item.get("approved") else "no",
            str(item.get("status", "")),
        )
    console.print(table)


__all__ = ["desktop"]

