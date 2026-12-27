"""Level 1 tool: media playback and system volume controls."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import check_level, log_desktop_action
from openjarvis.tools._stubs import BaseTool, ToolSpec

# Windows virtual-key codes for media and volume control.
_VK_CODES: dict[str, int] = {
    "mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
    "next": 0xB0,
    "previous": 0xB1,
    "play_pause": 0xB3,
}


@ToolRegistry.register("media_control")
class MediaControlTool(BaseTool):
    """Control media playback and volume using OS media keys (level 1+)."""

    tool_id = "media_control"

    def __init__(self, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="media_control",
            description="Play/pause, next/previous track, or adjust system volume.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "play_pause",
                            "next",
                            "previous",
                            "volume_up",
                            "volume_down",
                            "mute",
                        ],
                    },
                    "steps": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["action"],
            },
            category="desktop",
        )

    def _result(self, content: str, *, success: bool = False, target: str = "") -> ToolResult:
        log_desktop_action(
            "media_control",
            target,
            approved=success,
            status="ok" if success else "refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action", "")).strip().lower()
        level_err = check_level(1, self._desktop_level)
        if level_err:
            return self._result(level_err, target=action)
        vk = _VK_CODES.get(action)
        if vk is None:
            return self._result(f"Unsupported media action: {action}", target=action)
        if sys.platform != "win32":
            return self._result("Media key control is supported on Windows only.", target=action)
        steps = max(1, min(10, int(params.get("steps", 2 if "volume" in action else 1))))
        try:
            keybd_event = ctypes.windll.user32.keybd_event
            for _ in range(steps):
                keybd_event(vk, 0, 0, 0)
                keybd_event(vk, 0, 2, 0)
        except Exception as exc:
            return self._result(f"Media control failed: {exc}", target=action)
        return self._result(f"Media action '{action}' sent.", success=True, target=action)


__all__ = ["MediaControlTool"]

