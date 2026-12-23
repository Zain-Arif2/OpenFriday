"""CLI commands for OpenRouter free cloud models."""

from __future__ import annotations

import click
from rich.console import Console
from rich.table import Table

from openjarvis.engine.openrouter_free_models import (
    get_free_models,
    normalize_model_id,
    resolve_default_cloud_model,
    save_default_cloud_model,
)


@click.group("cloud")
def cloud() -> None:
    """Manage OpenRouter free cloud models."""


@cloud.command("free-models")
@click.option(
    "--tools-only",
    is_flag=True,
    default=False,
    help="Show only models that advertise tool-calling support.",
)
@click.option(
    "--refresh",
    is_flag=True,
    default=False,
    help="Bypass the 6-hour cache and fetch the live model list.",
)
def free_models(tools_only: bool, refresh: bool) -> None:
    """List free OpenRouter models (no API key required)."""
    console = Console()
    models, source = get_free_models(refresh=refresh, tools_only=tools_only)
    if not models:
        console.print("[dim]No matching free models found.[/dim]")
        return

    table = Table(title=f"OpenRouter Free Models ({source})")
    table.add_column("ID", style="cyan")
    table.add_column("Context", justify="right")
    table.add_column("Tools")
    for m in models:
        ctx = f"{m.context_length:,}" if m.context_length else "—"
        tools_str = "[green]yes[/green]" if m.tools else "[dim]no[/dim]"
        table.add_row(m.id, ctx, tools_str)
    console.print(table)
    if source == "fallback":
        console.print(
            "[dim]Offline fallback list shown (could not reach OpenRouter).[/dim]"
        )


@cloud.command("use")
@click.argument("model_id")
def use_model(model_id: str) -> None:
    """Validate and save a free OpenRouter model as the default cloud model."""
    console = Console()
    normalized = normalize_model_id(model_id)
    models, _source = get_free_models()
    valid_ids = {m.id for m in models}
    if normalized != "openrouter/auto" and normalized not in valid_ids:
        console.print(
            f"[red]Invalid free model id: '{model_id}'.[/red] "
            "Run 'friday cloud free-models' to see available IDs."
        )
        raise SystemExit(1)
    saved = save_default_cloud_model(normalized)
    console.print(f"[green]Default cloud model set to:[/green] {saved}")


@cloud.command("current")
def current_model() -> None:
    """Show the active default cloud model."""
    console = Console()
    model_id, source = resolve_default_cloud_model()
    if not model_id:
        console.print("[dim]No default cloud model configured.[/dim]")
        return
    console.print(f"Active cloud model: [cyan]{model_id}[/cyan] (source: {source})")


__all__ = ["cloud"]

