"""Generate and optionally speak the developer standup."""

from __future__ import annotations

import os
import time

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner

DEFAULT_STANDUP_CRON = "0 9 * * 1-5"
DEFAULT_STANDUP_PROMPT = "standup"
DEFAULT_STANDUP_AGENT = "dev_standup"
DEFAULT_STANDUP_TOOLS = "task_tracker,github_repos"


@click.group("standup", invoke_without_command=True)
@click.option(
    "--no-speak", is_flag=True, help="Print the briefing without speech output."
)
@click.option("--engine", default=None, help="Inference engine backend to use.")
@click.option("--model", default=None, help="Model to use for the briefing.")
@click.option("--verbose", is_flag=True, help="Show engine, model, and elapsed time.")
@click.pass_context
def standup(
    ctx: click.Context,
    no_speak: bool,
    engine: str | None,
    model: str | None,
    verbose: bool,
) -> None:
    """Run the dev_standup agent with task and GitHub tools."""
    if ctx.invoked_subcommand is not None:
        return
    print_cli_banner()
    console = Console()
    started = time.perf_counter()
    console.print("[dim]Collecting task and GitHub data...[/dim]")
    try:
        from openjarvis.sdk import Jarvis

        if model is None:
            from openjarvis.core.model_preference import get_selected_model

            model = get_selected_model() or None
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
    except Exception:
        console.print(
            "[yellow]Model unavailable; showing deterministic task, repository, "
            "and news data.[/yellow]"
        )
        try:
            from openjarvis.agents.dev_standup import deterministic_standup_from_tools

            briefing = deterministic_standup_from_tools()
        except Exception:
            console.print(
                "[yellow]Deterministic data collection failed; showing "
                "unavailable status.[/yellow]"
            )
            briefing = (
                "Tasks: unavailable.\nRepositories: unavailable.\nIT News: unavailable."
            )

    console.print(briefing, markup=False)
    if verbose:
        console.print(f"[dim]Elapsed: {time.perf_counter() - started:.2f}s[/dim]")
    if not no_speak and briefing.strip():
        from openjarvis.cli._voice_chat import VoiceSession, speak
        from openjarvis.core.config import load_config
        from openjarvis.core.persona import persona_settings, spoken_standup_line

        cfg = load_config()
        enabled, _user_name, honorific, _brevity = persona_settings(cfg)
        spoken_text = (
            spoken_standup_line(briefing, honorific=honorific) if enabled else briefing
        )
        speak(spoken_text, console, VoiceSession())


@standup.command("schedule")
@click.option(
    "--cron",
    "cron_expr",
    default=DEFAULT_STANDUP_CRON,
    show_default=True,
    help="Cron expression for the standup schedule.",
)
@click.option(
    "--timezone",
    default="",
    help="Optional IANA timezone (e.g. Asia/Karachi).",
)
def standup_schedule(cron_expr: str, timezone: str) -> None:
    """Create or replace the weekday 9:00 dev_standup schedule (idempotent)."""
    from openjarvis.cli.scheduler_cmd import _get_scheduler, _get_store

    console = Console()
    store = _get_store()
    try:
        sched = _get_scheduler(store)
        existing = [
            t
            for t in sched.list_tasks()
            if t.agent == DEFAULT_STANDUP_AGENT and t.status in {"active", "paused"}
        ]
        replaced = 0
        for old in existing:
            sched.cancel_task(old.id)
            replaced += 1
        task = sched.create_task(
            prompt=DEFAULT_STANDUP_PROMPT,
            schedule_type="cron",
            schedule_value=cron_expr,
            agent=DEFAULT_STANDUP_AGENT,
            tools=DEFAULT_STANDUP_TOOLS,
            **({"metadata": {"timezone": timezone}} if timezone else {}),
        )
        action = "Replaced" if replaced else "Scheduled"
        console.print(f"[green]{action} dev_standup task {task.id}[/green]")
        console.print(f"  Cron: {task.schedule_value}")
        if timezone:
            console.print(f"  Timezone: {timezone}")
        console.print(f"  Next run: {task.next_run or 'N/A'}")
        console.print(
            "[dim]Note: scheduled tasks run only while 'friday serve' or "
            "'friday scheduler start' is running.[/dim]"
        )
    finally:
        store.close()


@standup.command("unschedule")
def standup_unschedule() -> None:
    """Cancel any active or paused dev_standup scheduled tasks."""
    from openjarvis.cli.scheduler_cmd import _get_scheduler, _get_store

    console = Console()
    store = _get_store()
    try:
        sched = _get_scheduler(store)
        existing = [
            t
            for t in sched.list_tasks()
            if t.agent == DEFAULT_STANDUP_AGENT and t.status in {"active", "paused"}
        ]
        if not existing:
            console.print("[dim]No active dev_standup schedule found.[/dim]")
            return
        for task in existing:
            sched.cancel_task(task.id)
            console.print(f"[yellow]Cancelled dev_standup task {task.id}[/yellow]")
    finally:
        store.close()
