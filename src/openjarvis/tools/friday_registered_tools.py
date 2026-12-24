"""Registered BaseTool wrappers for window_list, active_window, personal_memory, and web_fetch.

Ensures every tool name returned by ``get_friday_tool_names()`` and
``GET /v1/friday/tools`` exists as a real tool in ``ToolRegistry``.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.personal_memory import forget_fact, recall_facts, remember_fact
from openjarvis.tools.window_awareness import (
    list_open_windows,
    read_active_window,
    wrap_untrusted_text,
)

_MAX_FETCH_BYTES = 128_000
_FETCH_TIMEOUT_SECONDS = 8.0


def _default_window_list_provider() -> list[dict[str, Any]]:
    try:
        import pygetwindow as gw

        active = gw.getActiveWindow()
        active_title = getattr(active, "title", "") if active is not None else ""
        results: list[dict[str, Any]] = []
        for win in gw.getAllWindows():
            title = str(getattr(win, "title", "") or "").strip()
            if not title:
                continue
            results.append({"title": title, "app": "", "active": title == active_title})
        return results
    except Exception:
        return []


def _default_active_window_provider() -> dict[str, Any]:
    try:
        import pygetwindow as gw

        active = gw.getActiveWindow()
        if active is None:
            return {}
        return {"title": str(getattr(active, "title", "") or ""), "app": "", "text": ""}
    except Exception:
        return {}


@ToolRegistry.register("window_list")
class WindowListTool(BaseTool):
    """List open window titles (redacting sensitive window titles)."""

    def __init__(self, *, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="window_list",
            description="List open window titles and highlight the active window (sensitive titles redacted).",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **_kwargs: Any) -> ToolResult:
        res = list_open_windows(
            desktop_level=self._desktop_level,
            provider_fn=_default_window_list_provider,
        )
        if not res.get("ok"):
            return ToolResult(tool_name="window_list", success=False, content=str(res.get("error", "Unavailable.")))
        windows = res.get("windows", [])
        if not windows:
            return ToolResult(tool_name="window_list", success=True, content="No open windows detected (or window backend unavailable).")
        lines = [
            f"{'* ' if w.get('active') else '- '}{w.get('title')}"
            for w in windows[:15]
        ]
        return ToolResult(tool_name="window_list", success=True, content="\n".join(lines))


@ToolRegistry.register("active_window")
class ActiveWindowTool(BaseTool):
    """Read focused window metadata and truncated text (UNTRUSTED DATA)."""

    def __init__(self, *, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="active_window",
            description="Read title and visible text of the active window (sensitive windows redacted; text untrusted).",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **_kwargs: Any) -> ToolResult:
        res = read_active_window(
            desktop_level=self._desktop_level,
            active_provider=_default_active_window_provider,
        )
        if not res.get("ok"):
            return ToolResult(tool_name="active_window", success=False, content=str(res.get("error", "Unavailable.")))
        return ToolResult(
            tool_name="active_window",
            success=True,
            content=f"Active window: {res.get('title') or 'unknown'}\n{res.get('text', '')}",
        )


@ToolRegistry.register("personal_memory")
class PersonalMemoryTool(BaseTool):
    """Opt-in local personal memory tool (confirmation required, refuses secrets)."""

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="personal_memory",
            description="Remember (with confirmation), recall, or forget non-sensitive local user notes.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["remember", "recall", "forget"]},
                    "text": {"type": "string"},
                    "confirmed": {"type": "boolean"},
                },
                "required": ["action"],
            },
        )

    def execute(
        self,
        action: str = "recall",
        text: str = "",
        confirmed: bool = False,
        **_kwargs: Any,
    ) -> ToolResult:
        act = str(action or "recall").strip().lower()
        if act == "remember":
            out = remember_fact(text, confirmed=confirmed)
            return ToolResult(tool_name="personal_memory", success=bool(out.get("ok")), content=str(out.get("message", "")))
        if act == "forget":
            removed = forget_fact(text)
            return ToolResult(tool_name="personal_memory", success=True, content=f"Removed {removed} matching note(s).")
        entries = recall_facts(text)
        if not entries:
            return ToolResult(tool_name="personal_memory", success=True, content="No matching personal notes found.")
        return ToolResult(
            tool_name="personal_memory",
            success=True,
            content="\n".join(f"- {e.get('text', '')}" for e in entries[:10]),
        )


@ToolRegistry.register("web_fetch")
class WebFetchTool(BaseTool):
    """Read-only HTTPS web fetch with size/time limits and UNTRUSTED wrapping."""

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="web_fetch",
            description="Fetch readable text from an HTTPS URL (read-only, size-limited, untrusted data).",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        )

    def execute(self, url: str = "", **_kwargs: Any) -> ToolResult:
        target = (url or "").strip()
        if not target.startswith("https://"):
            return ToolResult(tool_name="web_fetch", success=False, content="Only https:// URLs are allowed.")
        try:
            resp = httpx.get(target, timeout=_FETCH_TIMEOUT_SECONDS, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.text[:_MAX_FETCH_BYTES]
        except Exception as exc:
            return ToolResult(tool_name="web_fetch", success=False, content=f"Could not fetch URL: {exc}")
        # Strip scripts/styles and HTML tags for concise readable extraction.
        cleaned = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
        cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
        return ToolResult(tool_name="web_fetch", success=True, content=wrap_untrusted_text(cleaned))


__all__ = [
    "ActiveWindowTool",
    "PersonalMemoryTool",
    "WebFetchTool",
    "WindowListTool",
]

