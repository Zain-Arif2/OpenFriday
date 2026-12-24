"""Single source of truth for the tools exposed to the Friday agent.

Shared across `/friday`, `/v1/friday/command` fall-through, `friday ask --agent friday`,
and the background voice daemon so the capability line always matches the real tool list.
"""

from __future__ import annotations

BASE_FRIDAY_TOOLS: tuple[str, ...] = (
    "open_app",
    "weather",
    "web_search",
    "web_fetch",
    "task_tracker",
    "github_repos",
    "personal_memory",
    "calculator",
    "think",
)

LEVEL_1_TOOLS: tuple[str, ...] = (
    "open_file",
    "open_url",
    "window_control",
    "media_control",
    "window_list",
    "active_window",
    "screen_look",
    "ui_read",
    "scroll",
)

LEVEL_2_TOOLS: tuple[str, ...] = (
    "input_control",
    "ui_click",
    "ui_type",
    "hotkey",
)
LEVEL_3_TOOLS: tuple[str, ...] = ("task_plan",)


def get_friday_tool_names(desktop_level: int = 0) -> tuple[str, ...]:
    """Return the exact ordered tool list allowed for Friday at *desktop_level*."""
    lvl = max(0, min(3, int(desktop_level)))
    tools: list[str] = list(BASE_FRIDAY_TOOLS)
    if lvl >= 1:
        tools.extend(LEVEL_1_TOOLS)
    if lvl >= 2:
        tools.extend(LEVEL_2_TOOLS)
    if lvl >= 3:
        tools.extend(LEVEL_3_TOOLS)
    return tuple(tools)


def friday_capability_prompt(desktop_level: int = 0) -> str:
    """Build an accurate capability line strictly from ``get_friday_tool_names``."""
    tools = get_friday_tool_names(desktop_level)
    tool_csv = ", ".join(tools)
    return (
        f"Desktop level: {int(desktop_level)}. "
        f"Available tools in this session: {tool_csv}. "
        "Use `weather` for weather/forecast questions, `web_search`/`web_fetch` for "
        "live news, prices, and facts (citing the host), and `open_app` for apps/folders. "
        "Never claim you lack a tool that is listed above, and never claim a tool that is absent."
    )


__all__ = [
    "BASE_FRIDAY_TOOLS",
    "LEVEL_1_TOOLS",
    "LEVEL_2_TOOLS",
    "LEVEL_3_TOOLS",
    "friday_capability_prompt",
    "get_friday_tool_names",
]

