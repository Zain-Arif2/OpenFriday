"""Show a temporary, display-only desktop hint."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("show_hint")
class ShowHintTool(BaseTool):
    """Display a ring, arrow, and label without performing input actions."""

    tool_id = "show_hint"

    def __init__(self, desktop_level: int = 0) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="show_hint",
            description=(
                "Display a temporary ring and arrow at physical screen coordinates "
                "with a short label. Visual guidance only; it never clicks or types. "
                "Requires FRIDAY_DESKTOP_LEVEL 2 or higher."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "x": {
                        "type": "integer",
                        "description": "Physical screen X coordinate in pixels",
                    },
                    "y": {
                        "type": "integer",
                        "description": "Physical screen Y coordinate in pixels",
                    },
                    "label": {"type": "string", "maxLength": 100},
                    "duration": {"type": "number", "minimum": 0.5, "maximum": 10},
                },
                "required": ["x", "y", "label"],
                "additionalProperties": False,
            },
            category="desktop",
        )

    def _result(self, message: str, success: bool = False) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=message, success=success)

    def execute(self, **params: Any) -> ToolResult:
        if self._desktop_level < 2:
            return self._result(
                "Showing screen hints requires FRIDAY_DESKTOP_LEVEL 2 or higher."
            )
        if sys.platform != "win32":
            return self._result(
                "The visual hint overlay is currently supported on Windows."
            )
        if importlib.util.find_spec("tkinter") is None:
            return self._result(
                "Tkinter is missing from this Python runtime; it is needed for hints."
            )
        x, y, label = params.get("x"), params.get("y"), params.get("label")
        if isinstance(x, bool) or not isinstance(x, int) or abs(x) > 100_000:
            return self._result("x must be a screen pixel coordinate.")
        if isinstance(y, bool) or not isinstance(y, int) or abs(y) > 100_000:
            return self._result("y must be a screen pixel coordinate.")
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            return self._result("label must contain 1 to 100 characters.")
        duration = params.get("duration", 4.0)
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not 0.5 <= duration <= 10
        ):
            return self._result("duration must be between 0.5 and 10 seconds.")

        command = [
            sys.executable,
            "-m",
            "openjarvis.tools.hint_overlay",
            "--x",
            str(x),
            "--y",
            str(y),
            "--label",
            label.strip(),
            "--duration",
            str(float(duration)),
        ]
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
        except OSError as exc:
            return self._result(f"Could not start the hint overlay: {exc}")
        return self._result(
            "Showing a hint. Press Esc or Ctrl+Alt+Space to hide it.",
            True,
        )
