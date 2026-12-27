"""Level 1 tool: privacy-gated in-memory screen capture for vision models."""

from __future__ import annotations

import base64
import io
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import check_level, log_desktop_action
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("screen_look")
class ScreenLookTool(BaseTool):
    """Capture screen in memory ONLY after per-use consent (never saved to disk)."""

    tool_id = "screen_look"

    def __init__(
        self,
        desktop_level: int = 1,
        approval_callback: Any = None,
        vision_enabled: bool = False,
        capturer: Any = None,
    ) -> None:
        self._desktop_level = desktop_level
        self._approval_callback = approval_callback
        self._vision_enabled = vision_enabled
        self._capturer = capturer

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="screen_look",
            description=(
                "Take an in-memory screenshot with explicit per-use consent. "
                "Never saved to disk and requires a vision-capable model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "region": {"type": "string", "enum": ["active_window", "full_screen"]},
                },
            },
            category="desktop",
        )

    def _result(self, content: str, *, success: bool = False, target: str = "") -> ToolResult:
        # Never record screenshot bytes or previews in the audit log.
        log_desktop_action(
            "screen_look",
            target,
            approved=success,
            status="ok" if success else "refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        region = str(params.get("region", "active_window")).strip().lower()
        level_err = check_level(1, self._desktop_level)
        if level_err:
            return self._result(level_err, target=region)
        if not self._vision_enabled:
            return self._result(
                "The active model does not support vision, sir. Switch to a vision-capable model first.",
                target=region,
            )
        if self._approval_callback is None:
            return self._result(
                f"Per-use consent is required before capturing the {region}.",
                target=region,
            )
        approved = self._approval_callback(
            f"Allow Friday to capture your {region} in memory (never saved to disk)? yes/no"
        )
        if approved is not True and str(approved).strip().casefold() != "yes":
            return self._result("Screen capture cancelled.", target=region)

        try:
            if self._capturer is not None:
                png_bytes = self._capturer(region)
            else:
                from PIL import ImageGrab

                image = ImageGrab.grab()
                buf = io.BytesIO()
                image.save(buf, format="PNG")
                png_bytes = buf.getvalue()
        except Exception as exc:
            return self._result(f"Screen capture failed: {exc}", target=region)

        encoded_len = len(base64.b64encode(png_bytes))
        return self._result(
            f"Captured {region} in memory ({encoded_len} base64 bytes, not saved to disk).",
            success=True,
            target=region,
        )


__all__ = ["ScreenLookTool"]

