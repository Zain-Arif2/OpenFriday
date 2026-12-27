"""Level 1 tool: list, focus, minimize, maximize, or close windows safely."""

from __future__ import annotations

import importlib
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import check_level, log_desktop_action
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("window_control")
class WindowControlTool(BaseTool):
    """Manage desktop windows (close requires approval; never force-kills)."""

    tool_id = "window_control"

    def __init__(self, desktop_level: int = 1, approval_callback: Any = None) -> None:
        self._desktop_level = desktop_level
        self._approval_callback = approval_callback

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="window_control",
            description=(
                "List open windows or focus, minimize, maximize, or close a window "
                "by title. Closing always requires approval."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "focus", "minimize", "maximize", "close"],
                    },
                    "title": {"type": "string"},
                },
                "required": ["action"],
            },
            category="desktop",
        )

    def _result(self, content: str, *, success: bool = False, target: str = "") -> ToolResult:
        log_desktop_action(
            "window_control",
            target,
            approved=success,
            status="ok" if success else "refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action", "")).strip().lower()
        title = str(params.get("title", "")).strip()
        level_err = check_level(1, self._desktop_level)
        if level_err:
            return self._result(level_err, target=f"{action}:{title}")
        if action not in {"list", "focus", "minimize", "maximize", "close"}:
            return self._result("action must be list, focus, minimize, maximize, or close.")

        try:
            gw = importlib.import_module("pygetwindow")
        except ImportError:
            return self._result(
                "Window control needs 'pygetwindow' installed (optional dependency).",
                target=f"{action}:{title}",
            )

        if action == "list":
            titles = [w.title for w in gw.getAllWindows() if getattr(w, "title", "").strip()]
            if not titles:
                return self._result("No visible windows found.", success=True, target="list")
            return self._result("\n".join(titles[:20]), success=True, target="list")

        if not title:
            return self._result(f"A window title is required for '{action}'.", target=action)

        matches = [
            w for w in gw.getAllWindows() if title.casefold() in getattr(w, "title", "").casefold()
        ]
        if not matches:
            return self._result(f"No window found matching '{title}'.", target=f"{action}:{title}")
        win = matches[0]
        win_title = getattr(win, "title", title)

        if action == "close":
            if self._approval_callback is None:
                return self._result(
                    f"Approval required to close window '{win_title}'.",
                    target=f"close:{win_title}",
                )
            approved = self._approval_callback(f"Close window '{win_title}'? yes/no")
            if approved is not True and str(approved).strip().casefold() != "yes":
                return self._result(f"Closing '{win_title}' was denied.", target=f"close:{win_title}")
            win.close()
            return self._result(f"Closed {win_title}.", success=True, target=f"close:{win_title}")

        if action == "focus":
            win.activate()
            return self._result(f"Focused {win_title}.", success=True, target=f"focus:{win_title}")
        if action == "minimize":
            win.minimize()
            return self._result(f"Minimized {win_title}.", success=True, target=f"minimize:{win_title}")
        win.maximize()
        return self._result(f"Maximized {win_title}.", success=True, target=f"maximize:{win_title}")


__all__ = ["WindowControlTool"]

