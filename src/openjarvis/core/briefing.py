"""Grounded status and morning briefings built strictly from real local/tool data."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable


def is_briefing_request(text: str) -> bool:
    """Return True for status report / morning briefing triggers."""
    norm = re.sub(r"[\s.!?,;:।]+$", "", re.sub(r"\s+", " ", (text or "").strip().casefold()))
    return norm in {
        "status report",
        "good morning briefing",
        "morning briefing",
        "briefing",
        "what's my day look like",
        "whats my day look like",
        "daily briefing",
        "aaj ka briefing",
    }


def parse_hhmm_to_cron(time_str: str) -> str:
    """Convert ``HH:MM`` (24-hour) to a daily cron expression ``M H * * *``."""
    raw = (time_str or "").strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw)
    if not m:
        raise ValueError(f"Invalid time '{time_str}'. Use 24-hour HH:MM, e.g. 09:00.")
    hour = int(m.group(1))
    minute = int(m.group(2))
    return f"{minute} {hour} * * *"


def build_status_briefing(
    *,
    now: datetime | None = None,
    city: str = "",
    honorific: str = "sir",
    weather_summary: str = "",
    open_tasks: list[dict[str, Any]] | None = None,
    stale_repos: list[str] | None = None,
    standup_summary: str = "",
) -> dict[str, str]:
    """Assemble a concise spoken briefing and full on-screen details from real data."""
    dt = now or datetime.now()
    date_part = dt.strftime("%A, %d %B %Y")
    time_part = dt.strftime("%I:%M %p").lstrip("0")

    spoken_parts = [f"It's {time_part} on {date_part}, {honorific}."]
    detail_lines = [f"Time: {time_part} ({date_part})"]

    if weather_summary.strip():
        spoken_parts.append(weather_summary.strip())
        detail_lines.append(f"Weather ({city or 'configured city'}): {weather_summary.strip()}")
    elif city.strip():
        detail_lines.append(f"Weather ({city.strip()}): unavailable")

    tasks = open_tasks or []
    if tasks:
        count = len(tasks)
        first_title = str(tasks[0].get("title", "untitled")).strip()
        due_str = str(tasks[0].get("due") or tasks[0].get("due_date") or "").strip()
        due_note = f" (due {due_str})" if due_str else ""
        spoken_parts.append(
            f"You have {count} open task{'s' if count != 1 else ''}, starting with {first_title}{due_note}."
        )
        detail_lines.append(f"Open tasks ({count}):")
        for t in tasks:
            title = str(t.get("title", "untitled")).strip()
            due = str(t.get("due") or t.get("due_date") or "").strip()
            detail_lines.append(f"  - {title}" + (f" (due {due})" if due else ""))
    else:
        spoken_parts.append("Your task list is clear.")
        detail_lines.append("Open tasks: none")

    if stale_repos:
        detail_lines.append(f"Stale repos ({len(stale_repos)}): {', '.join(stale_repos)}")
    if standup_summary.strip():
        detail_lines.append(f"Standup: {standup_summary.strip()}")

    has_more = len(tasks) > 1 or bool(stale_repos) or bool(standup_summary.strip())
    if has_more:
        spoken_parts.append(f"Shall I read the details, {honorific}?")

    return {
        "spoken": " ".join(spoken_parts),
        "details": "\n".join(detail_lines),
    }


def collect_briefing_data(
    *,
    city: str = "",
    weather_fn: Callable[[str], str] | None = None,
    tasks_fn: Callable[[], list[dict[str, Any]]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Safely gather weather and open tasks using caller-provided real tools."""
    weather_text = ""
    if city.strip() and callable(weather_fn):
        try:
            weather_text = str(weather_fn(city.strip()) or "").strip()
        except Exception:
            weather_text = ""
    tasks: list[dict[str, Any]] = []
    if callable(tasks_fn):
        try:
            raw = tasks_fn()
            if isinstance(raw, list):
                tasks = raw
        except Exception:
            tasks = []
    return weather_text, tasks


__all__ = [
    "build_status_briefing",
    "collect_briefing_data",
    "is_briefing_request",
    "parse_hhmm_to_cron",
]

