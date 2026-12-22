"""Generate and optionally speak the developer standup."""

from __future__ import annotations

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner


@click.command("standup")
@click.option(
    "--no-speak", is_flag=True, help="Print the briefing without speech output."
)
def standup(no_speak: bool) -> None:
    """Run the dev_standup agent with task and GitHub tools."""
    print_cli_banner()
    console = Console()
    try:
        from openjarvis.sdk import Jarvis

        with Jarvis() as assistant:
            briefing = assistant.ask(
                "standup",
                agent="dev_standup",
                tools=["task_tracker", "github_repos"],
            )
    except Exception as exc:
        console.print(f"[red]Standup failed: {exc}[/red]")
        raise click.ClickException("Could not generate the standup") from exc

    console.print(briefing, markup=False)
    if not no_speak and briefing.strip():
        from openjarvis.cli._voice_chat import VoiceSession, speak

        speak(briefing, console, VoiceSession())
