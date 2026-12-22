"""Generate and optionally speak the developer standup."""

from __future__ import annotations

import os
import time

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner


@click.command("standup")
@click.option(
    "--no-speak", is_flag=True, help="Print the briefing without speech output."
)
@click.option("--engine", default=None, help="Inference engine backend to use.")
@click.option("--model", default=None, help="Model to use for the briefing.")
@click.option("--verbose", is_flag=True, help="Show engine, model, and elapsed time.")
def standup(
    no_speak: bool, engine: str | None, model: str | None, verbose: bool
) -> None:
    """Run the dev_standup agent with task and GitHub tools."""
    print_cli_banner()
    console = Console()
    started = time.perf_counter()
    console.print("[dim]Collecting task and GitHub data...[/dim]")
    try:
        from openjarvis.sdk import Jarvis

        options = {}
        if engine is not None:
            options["engine_key"] = engine
            if engine == "cloud" and model is None:
                model = os.environ.get("FRIDAY_CLOUD_MODEL") or None
        if model is not None:
            options["model"] = model
        with Jarvis(**options) as assistant:
            if verbose:
                assistant._ensure_engine()
                selected_model = (
                    assistant._resolve_model("standup") or "configured default"
                )
                console.print(
                    f"[dim]Engine: {assistant._resolved_engine_key}; "
                    f"Model: {selected_model}[/dim]"
                )
            briefing = assistant.ask(
                "standup",
                agent="dev_standup",
                tools=["task_tracker", "github_repos"],
            )
            if verbose:
                from openjarvis.core.events import EventType

                inference = [
                    event
                    for event in assistant._bus.history
                    if event.event_type == EventType.INFERENCE_END
                ]
                prompt_tokens = sum(
                    event.data.get("usage", {}).get("prompt_tokens", 0)
                    for event in inference
                )
                if prompt_tokens:
                    console.print(f"[dim]Prompt tokens: {prompt_tokens}[/dim]")
                else:
                    console.print(
                        "[dim]Prompt tokens: not reported by the engine[/dim]"
                    )
    except Exception as exc:
        console.print(f"[red]Standup failed: {exc}[/red]")
        raise click.ClickException("Could not generate the standup") from exc

    console.print(briefing, markup=False)
    if verbose:
        console.print(f"[dim]Elapsed: {time.perf_counter() - started:.2f}s[/dim]")
    if not no_speak and briefing.strip():
        from openjarvis.cli._voice_chat import VoiceSession, speak

        speak(briefing, console, VoiceSession())
