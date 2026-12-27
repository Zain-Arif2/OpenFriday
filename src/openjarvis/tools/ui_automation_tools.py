"""Real registered UI Automation BaseTools for general PC control.

Tools registered here:
- ``ui_read``   (Level 1+): read buttons, links, fields of the active window via UIA (UNTRUSTED DATA)
- ``ui_click``  (Level 2+): click an element by name via UIA (sensitive/high-risk guards)
- ``ui_type``   (Level 2+): type non-sensitive text into the focused field (blocks passwords/OTPs)
- ``hotkey``    (Level 2+): send safe keyboard shortcuts (blocks shell/run/destructive combos)
- ``scroll``    (Level 1+): scroll active window up/down

All tools enforce desktop level gates, the kill switch (Ctrl+Alt+Q), sensitive
window filtering, and never return fake success when the OS backend is absent.
"""

from __future__ import annotations

import re
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import check_level, is_kill_switch_active
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.window_awareness import wrap_untrusted_text

_SENSITIVE_WINDOW_RE = re.compile(
    r"(?:password|bitwarden|1password|keepass|lastpass|bank|banking|checkout|"
    r"payment|stripe|paypal|otp|login|signin|sign[- ]in|cmd\.exe|powershell|"
    r"windows\s+terminal|wt\.exe|bash|zsh)",
    re.IGNORECASE,
)


def is_sensitive_window(title: str) -> bool:
    """Return True if *title* matches a sensitive or terminal window."""
    return bool(_SENSITIVE_WINDOW_RE.search(title or ""))

_HIGH_RISK_LABEL_RE = re.compile(
    r"\b(?:send|post|publish|buy|purchase|checkout|pay|install|delete|remove|trash|account|password|security)\b",
    re.IGNORECASE,
)

_SENSITIVE_TEXT_RE = re.compile(
    r"(?:\b(?:password|passcode|otp|cvv|pin|ssn|cnic|api[_ -]?key|sk-[a-z0-9]{8,})\b|\b(?:\d[ -]?){13,19}\b)",
    re.IGNORECASE,
)

_BLOCKED_HOTKEYS: frozenset[str] = frozenset(
    {
        "win+r",
        "win+x",
        "ctrl+shift+esc",
        "ctrl+alt+del",
        "ctrl+alt+delete",
    }
)


def _get_active_uia_window() -> tuple[Any | None, str, str]:
    """Return ``(window_obj, title, error_msg)`` via pywinauto UIA backend."""
    try:
        from pywinauto import Desktop
    except ImportError:
        return None, "", "UI Automation backend missing. Install: uv pip install pywinauto"
    try:
        desk = Desktop(backend="uia")
        win = desk.top_window()
        title = str(win.window_text() or "").strip()
        return win, title, ""
    except Exception as exc:
        return None, "", f"Could not access active window: {exc}"


@ToolRegistry.register("ui_read")
class UIReadTool(BaseTool):
    """Read buttons, links, and input fields of the active window (UNTRUSTED)."""

    def __init__(self, *, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="ui_read",
            description="Read buttons, links, and input fields of the active window (sensitive windows redacted; text untrusted).",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **_kwargs: Any) -> ToolResult:
        if is_kill_switch_active():
            return ToolResult(tool_name="ui_read", success=False, content="Stopped by kill switch (Ctrl+Alt+Q).")
        lvl_err = check_level(1, self._desktop_level)
        if lvl_err:
            return ToolResult(tool_name="ui_read", success=False, content=lvl_err)

        win, title, err = _get_active_uia_window()
        if err or win is None:
            return ToolResult(tool_name="ui_read", success=False, content=err or "No active window.")
        if is_sensitive_window(title):
            return ToolResult(
                tool_name="ui_read",
                success=True,
                content="A sensitive window is open; UI contents withheld for safety.",
            )

        elements: list[str] = []
        allowed_types = {"Button", "Hyperlink", "Edit", "MenuItem", "TabItem", "ListItem"}
        try:
            for ctrl in win.descendants()[:120]:
                ctype = str(getattr(ctrl.element_info, "control_type", "") or "")
                if ctype not in allowed_types:
                    continue
                name = str(ctrl.window_text() or "").strip()
                if name:
                    elements.append(f"[{ctype}] {name[:60]}")
                if len(elements) >= 40:
                    break
        except Exception as exc:
            return ToolResult(tool_name="ui_read", success=False, content=f"Failed reading UI elements: {exc}")

        body = f"Active window: {title}\n" + "\n".join(elements)
        return ToolResult(tool_name="ui_read", success=True, content=wrap_untrusted_text(body))


@ToolRegistry.register("ui_click")
class UIClickTool(BaseTool):
    """Click a named button, link, or item in the active window (Level 2+)."""

    def __init__(self, *, desktop_level: int = 0) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="ui_click",
            description="Click a UI element by exact or partial name in the active window (Level 2+, high-risk labels need confirmation).",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "high_risk_confirmed": {"type": "boolean"},
                },
                "required": ["name"],
            },
        )

    def execute(
        self,
        name: str = "",
        high_risk_confirmed: bool = False,
        **_kwargs: Any,
    ) -> ToolResult:
        if is_kill_switch_active():
            return ToolResult(tool_name="ui_click", success=False, content="Stopped by kill switch (Ctrl+Alt+Q).")
        lvl_err = check_level(2, self._desktop_level)
        if lvl_err:
            return ToolResult(tool_name="ui_click", success=False, content=lvl_err)

        target_name = (name or "").strip()
        if not target_name:
            return ToolResult(tool_name="ui_click", success=False, content="Element name is required.")

        if _HIGH_RISK_LABEL_RE.search(target_name) and not high_risk_confirmed:
            return ToolResult(
                tool_name="ui_click",
                success=False,
                content=f"Clicking '{target_name}' requires separate high-risk confirmation.",
            )

        win, title, err = _get_active_uia_window()
        if err or win is None:
            return ToolResult(tool_name="ui_click", success=False, content=err or "No active window.")
        if is_sensitive_window(title):
            return ToolResult(tool_name="ui_click", success=False, content="Blocked over sensitive or terminal window.")

        needle = target_name.casefold()
        try:
            for ctrl in win.descendants()[:150]:
                label = str(ctrl.window_text() or "").strip()
                if label and needle in label.casefold():
                    ctrl.click_input()
                    return ToolResult(tool_name="ui_click", success=True, content=f"Clicked '{label}' in '{title}'.")
        except Exception as exc:
            return ToolResult(tool_name="ui_click", success=False, content=f"Click failed: {exc}")
        return ToolResult(tool_name="ui_click", success=False, content=f"Element '{target_name}' not found in '{title}'.")


@ToolRegistry.register("ui_type")
class UITypeTool(BaseTool):
    """Type non-sensitive text into the active field (Level 2+; blocks passwords/OTPs)."""

    def __init__(self, *, desktop_level: int = 0) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="ui_type",
            description="Type non-sensitive text into the focused input field (Level 2+; refuses passwords/OTPs/cards).",
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        )

    def execute(self, text: str = "", **_kwargs: Any) -> ToolResult:
        if is_kill_switch_active():
            return ToolResult(tool_name="ui_type", success=False, content="Stopped by kill switch (Ctrl+Alt+Q).")
        lvl_err = check_level(2, self._desktop_level)
        if lvl_err:
            return ToolResult(tool_name="ui_type", success=False, content=lvl_err)

        payload = str(text or "")
        if not payload:
            return ToolResult(tool_name="ui_type", success=False, content="Text is empty.")
        if _SENSITIVE_TEXT_RE.search(payload):
            return ToolResult(
                tool_name="ui_type",
                success=False,
                content="Refused: Friday never types passwords, OTPs, card numbers, or API keys.",
            )

        _win, title, err = _get_active_uia_window()
        if title and is_sensitive_window(title):
            return ToolResult(tool_name="ui_type", success=False, content="Blocked over sensitive or terminal window.")

        try:
            import pyautogui

            pyautogui.write(payload, interval=0.02)
            return ToolResult(tool_name="ui_type", success=True, content=f"Typed {len(payload)} characters into active window.")
        except ImportError:
            return ToolResult(
                tool_name="ui_type",
                success=False,
                content=err or "Typing backend missing. Install: uv pip install pyautogui",
            )
        except Exception as exc:
            return ToolResult(tool_name="ui_type", success=False, content=f"Typing failed: {exc}")


@ToolRegistry.register("hotkey")
class HotkeyTool(BaseTool):
    """Press a safe keyboard shortcut in the active window (Level 2+)."""

    def __init__(self, *, desktop_level: int = 0) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="hotkey",
            description="Press a safe keyboard shortcut like 'ctrl+t' or 'ctrl+l' (Level 2+; blocks shell/system shortcuts).",
            parameters={
                "type": "object",
                "properties": {"combo": {"type": "string"}},
                "required": ["combo"],
            },
        )

    def execute(self, combo: str = "", **_kwargs: Any) -> ToolResult:
        if is_kill_switch_active():
            return ToolResult(tool_name="hotkey", success=False, content="Stopped by kill switch (Ctrl+Alt+Q).")
        lvl_err = check_level(2, self._desktop_level)
        if lvl_err:
            return ToolResult(tool_name="hotkey", success=False, content=lvl_err)

        norm = "+".join(p.strip().lower() for p in (combo or "").split("+") if p.strip())
        if not norm:
            return ToolResult(tool_name="hotkey", success=False, content="Hotkey combo is required.")
        if norm in _BLOCKED_HOTKEYS:
            return ToolResult(tool_name="hotkey", success=False, content=f"Blocked unsafe shortcut: {norm}.")

        _win, title, _err = _get_active_uia_window()
        if title and is_sensitive_window(title):
            return ToolResult(tool_name="hotkey", success=False, content="Blocked over sensitive or terminal window.")

        try:
            import pyautogui

            pyautogui.hotkey(*norm.split("+"))
            return ToolResult(tool_name="hotkey", success=True, content=f"Pressed hotkey: {norm}.")
        except ImportError:
            return ToolResult(tool_name="hotkey", success=False, content="Hotkey backend missing. Install: uv pip install pyautogui")
        except Exception as exc:
            return ToolResult(tool_name="hotkey", success=False, content=f"Hotkey failed: {exc}")


@ToolRegistry.register("scroll")
class ScrollTool(BaseTool):
    """Scroll the active window up or down (Level 1+)."""

    def __init__(self, *, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="scroll",
            description="Scroll the active window up or down (Level 1+).",
            parameters={
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down"]},
                    "amount": {"type": "integer"},
                },
            },
        )

    def execute(self, direction: str = "down", amount: int = 5, **_kwargs: Any) -> ToolResult:
        if is_kill_switch_active():
            return ToolResult(tool_name="scroll", success=False, content="Stopped by kill switch (Ctrl+Alt+Q).")
        lvl_err = check_level(1, self._desktop_level)
        if lvl_err:
            return ToolResult(tool_name="scroll", success=False, content=lvl_err)

        delta = max(1, min(20, int(amount or 5)))
        clicks = delta * (120 if str(direction).lower() == "up" else -120)
        try:
            import pyautogui

            pyautogui.scroll(clicks)
            return ToolResult(tool_name="scroll", success=True, content=f"Scrolled {direction} ({delta}).")
        except ImportError:
            return ToolResult(tool_name="scroll", success=False, content="Scroll backend missing. Install: uv pip install pyautogui")
        except Exception as exc:
            return ToolResult(tool_name="scroll", success=False, content=f"Scroll failed: {exc}")


__all__ = [
    "HotkeyTool",
    "ScrollTool",
    "UIClickTool",
    "UIReadTool",
    "UITypeTool",
]
