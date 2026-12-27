"""Level 2 tool: approval-gated mouse and keyboard input for allowlisted apps."""

from __future__ import annotations

import importlib
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import (
    check_input_rate_limit,
    check_level,
    is_allowlisted_input_app,
    is_sensitive_window,
    log_desktop_action,
)
from openjarvis.tools._stubs import BaseTool, ToolSpec

_ALLOWED_ACTIONS = frozenset({"click", "double_click", "scroll", "type", "hotkey"})


@ToolRegistry.register("input_control")
class InputControlTool(BaseTool):
    """Send mouse/keyboard actions with per-action approval and strict guards (level 2+)."""

    tool_id = "input_control"

    def __init__(
        self,
        desktop_level: int = 0,
        approval_callback: Any = None,
        active_window_fn: Any = None,
        controller: Any = None,
    ) -> None:
        self._desktop_level = desktop_level
        self._approval_callback = approval_callback
        self._active_window_fn = active_window_fn
        self._controller = controller

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="input_control",
            description=(
                "Click, double-click, scroll, type text, or press a hotkey in an "
                "allowlisted app. Every action requires explicit user approval and "
                "is blocked in terminals, password managers, and banking/login windows."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["click", "double_click", "scroll", "type", "hotkey"],
                    },
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "amount": {"type": "integer"},
                    "text": {"type": "string"},
                    "keys": {"type": "array", "items": {"type": "string"}},
                    "app": {"type": "string"},
                    "window_title": {"type": "string"},
                },
                "required": ["action"],
            },
            category="desktop",
        )

    def _result(
        self,
        content: str,
        *,
        success: bool = False,
        target: str = "",
        approved: bool = False,
        sensitive: bool = False,
    ) -> ToolResult:
        log_desktop_action(
            "input_control",
            target,
            approved=approved,
            status="ok" if success else "refused",
            sensitive=sensitive,
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def _current_window(self, params: dict[str, Any]) -> tuple[str, str]:
        if self._active_window_fn is not None:
            return self._active_window_fn()
        app = str(params.get("app", "")).strip()
        title = str(params.get("window_title", "")).strip()
        if title or app:
            return title, app
        try:
            gw = importlib.import_module("pygetwindow")
            win = gw.getActiveWindow()
            if win is not None:
                return str(getattr(win, "title", "")), app
        except Exception:
            pass
        return "", ""

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action", "")).strip().lower()
        level_err = check_level(2, self._desktop_level)
        if level_err:
            return self._result(level_err, target=action)
        if action not in _ALLOWED_ACTIONS:
            return self._result(
                "action must be click, double_click, scroll, type, or hotkey.",
                target=action,
            )

        title, app = self._current_window(params)
        sensitive = is_sensitive_window(title, app)
        if sensitive:
            return self._result(
                "Refused: automated input is blocked in sensitive windows "
                "(login, password, payment, banking, OTP, or terminal).",
                target=action,
                sensitive=True,
            )
        if not is_allowlisted_input_app(app, title):
            return self._result(
                f"Refused: '{app or title or 'unknown window'}' is not on the "
                "allowlisted input app list (browsers, Notepad, Explorer, VS Code).",
                target=f"{action}:{app or title}",
            )
        if not check_input_rate_limit():
            return self._result(
                "Rate limited: at most one input action every 0.5 seconds.",
                target=action,
            )

        summary = self._describe_action(action, params, title or app)
        if self._approval_callback is None:
            return self._result(
                f"Approval required: {summary}",
                target=action,
            )
        approved = self._approval_callback(f"Allow {summary}? yes/no")
        if approved is not True and str(approved).strip().casefold() != "yes":
            return self._result(f"Action denied: {summary}.", target=action)

        ctrl = self._controller
        if ctrl is None:
            try:
                ctrl = importlib.import_module("pyautogui")
            except ImportError:
                return self._result(
                    "Input control needs 'pyautogui' installed (optional dependency).",
                    target=action,
                    approved=True,
                )

        try:
            if action == "click":
                ctrl.click(int(params.get("x", 0)), int(params.get("y", 0)))
            elif action == "double_click":
                ctrl.doubleClick(int(params.get("x", 0)), int(params.get("y", 0)))
            elif action == "scroll":
                ctrl.scroll(int(params.get("amount", 0)))
            elif action == "type":
                text = str(params.get("text", ""))
                if not text:
                    return self._result("text is required for type.", target=action, approved=True)
                ctrl.write(text)
            elif action == "hotkey":
                keys = [str(k).strip().lower() for k in (params.get("keys") or []) if str(k).strip()]
                if not keys:
                    return self._result("keys is required for hotkey.", target=action, approved=True)
                ctrl.hotkey(*keys)
        except Exception as exc:
            return self._result(f"Input action failed: {exc}", target=action, approved=True)

        audit_target = action if action == "type" else f"{action}:{title or app}"
        return self._result(
            f"Executed {summary}.",
            success=True,
            target=audit_target,
            approved=True,
        )

    @staticmethod
    def _describe_action(action: str, params: dict[str, Any], window: str) -> str:
        if action == "type":
            return f"type {len(str(params.get('text', '')))} characters into '{window}'"
        if action == "hotkey":
            return f"hotkey {'+'.join(str(k) for k in params.get('keys') or [])} in '{window}'"
        if action == "scroll":
            return f"scroll {params.get('amount', 0)} in '{window}'"
        return f"{action} at ({params.get('x', 0)}, {params.get('y', 0)}) in '{window}'"


__all__ = ["InputControlTool"]

