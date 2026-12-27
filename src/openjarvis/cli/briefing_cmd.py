"""``friday briefing`` — grounded morning/status briefings and scheduler."""

from __future__ import annotations

import click
from rich.console import Console

from openjarvis.core.briefing import (
    build_status_briefing,
    collect_briefing_data,
    parse_hhmm_to_cron,
)
from openjarvis.core.config import load_config
from openjarvis.core.persona import persona_settings

console = Console()

BRIEFING_TASK_PROMPT = "Generate my daily morning briefing"
BRIEFING_TASK_NAME = "openfriday_daily_briefing"


def _default_weather_fn(city: str) -> str:
    from openjarvis.tools.open_meteo_weather import OpenMeteoWeatherTool

    tool = OpenMeteoWeatherTool()
    res = tool.execute(city=city)
    return res.content if getattr(res, "success", False) else ""


def _default_tasks_fn() -> list[dict]:
    from openjarvis.tools.task_tracker import TaskTrackerTool

    tool = TaskTrackerTool()
    if hasattr(tool, "_load_tasks"):
        tasks = tool._load_tasks()
        if isinstance(tasks, list):
            return [t for t in tasks if isinstance(t, dict) and not t.get("done")]
    return []


@click.group(help="Grounded daily status briefings (time, weather, open tasks).")
def briefing() -> None:
    """Top-level ``friday briefing`` command group."""


@briefing.command("now")
@click.option("--city", default="", help="Override configured persona city.")
def briefing_now(city: str) -> None:
    """Print today's grounded briefing using real local data."""
    cfg = load_config()
    _enabled, _user_name, honorific, _brevity = persona_settings(cfg)
    effective_city = city.strip() or str(getattr(cfg.persona, "city", "") or "").strip()

    weather_text, tasks = collect_briefing_data(
        city=effective_city,
        weather_fn=_default_weather_fn,
        tasks_fn=_default_tasks_fn,
    )
    out = build_status_briefing(
        city=effective_city,
        honorific=honorific,
        weather_summary=weather_text,
        open_tasks=tasks,
    )
    console.print(out["spoken"])
    console.print("")
    console.print(f"[dim]{out['details']}[/dim]")


@briefing.command("schedule")
@click.argument("time_hhmm", default="09:00")
@click.option("--timezone", default="", help="Optional IANA timezone (defaults to local).")
def briefing_schedule(time_hhmm: str, timezone: str) -> None:
    """Schedule a daily morning briefing at HH:MM (24-hour local time)."""
    try:
        cron_expr = parse_hhmm_to_cron(time_hhmm)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    from openjarvis.cli.scheduler_cmd import _get_scheduler, _get_store

    store = _get_store()
    try:
        sched = _get_scheduler(store)
        for existing in sched.list_tasks():
            if existing.prompt == BRIEFING_TASK_PROMPT and existing.status in {"active", "paused"}:
                sched.cancel_task(existing.id)
        task = sched.create_task(
            prompt=BRIEFING_TASK_PROMPT,
            schedule_type="cron",
            schedule_value=cron_expr,
            agent="orchestrator",
            tools="weather,task_tracker",
            **({"metadata": {"timezone": timezone}} if timezone else {}),
        )
    finally:
        store.close()

    console.print(f"[green]Scheduled daily briefing at {time_hhmm}[/green] (cron: {cron_expr}, id: {task.id}).")
    console.print("[dim]Note: scheduled briefings run while `friday serve` or `friday scheduler start` is active.[/dim]")


@briefing.command("unschedule")
def briefing_unschedule() -> None:
    """Remove any scheduled daily morning briefing."""
    from openjarvis.cli.scheduler_cmd import _get_scheduler, _get_store

    store = _get_store()
    removed = 0
    try:
        sched = _get_scheduler(store)
        for existing in sched.list_tasks():
            if existing.prompt == BRIEFING_TASK_PROMPT and existing.status in {"active", "paused"}:
                sched.cancel_task(existing.id)
                removed += 1
    finally:
        store.close()

    if removed:
        console.print(f"[green]Removed {removed} scheduled daily briefing(s).[/green]")
    else:
        console.print("No daily briefing schedule found.")


__all__ = ["briefing", "BRIEFING_TASK_PROMPT"]
