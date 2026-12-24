"""Tests for the unified general PC agent loop and UI Automation safety rules."""

from __future__ import annotations

from unittest.mock import patch

import openjarvis.tools  # noqa: F401
from openjarvis.agents.general_pc_agent import (
    AgentStep,
    GeneralPCAgentLoop,
    REQUIRED_PC_TOOLS,
    is_single_clear_command,
    requires_high_risk_confirmation,
)
from openjarvis.core.registry import ToolRegistry
from openjarvis.tools.ui_automation_tools import HotkeyTool, UIClickTool, UITypeTool


def test_all_11_required_tools_are_registered() -> None:
    import importlib
    import openjarvis.tools as tools_pkg

    # Re-import registered modules in case pytest's conftest cleared ToolRegistry.
    for mod in (
        "open_app",
        "open_url",
        "ui_automation_tools",
        "friday_registered_tools",
        "open_meteo_weather",
        "web_search",
        "task_tracker",
    ):
        importlib.reload(importlib.import_module(f"{tools_pkg.__name__}.{mod}"))

    registered = set(ToolRegistry.keys())
    missing = [name for name in REQUIRED_PC_TOOLS if name not in registered]
    assert missing == [], f"Missing required PC tools: {missing}"


def test_single_vs_multi_step_and_high_risk_detection() -> None:
    assert is_single_clear_command("which windows are open") is True
    assert is_single_clear_command("weather in Lahore") is True
    assert is_single_clear_command("open chrome then open Person 1") is False
    assert is_single_clear_command("open YouTube and search Mr Beast") is False
    assert is_single_clear_command("open notepad and write hello") is False

    assert requires_high_risk_confirmation("send this email to Ali") is True
    assert requires_high_risk_confirmation("delete the old folder") is True
    assert requires_high_risk_confirmation("buy this laptop") is True
    assert requires_high_risk_confirmation("open notepad and write hello") is False


def test_agent_loop_plan_approval_high_risk_failure_and_step_cap() -> None:
    # 1. Multi-step plan requires approval first.
    loop = GeneralPCAgentLoop(execute_tool=lambda _t, _a: (True, "ok"))
    res = loop.run("open chrome then open Person 1", plan_approved=False)
    assert res.needs_approval is True
    assert res.approval_kind == "plan"

    # 2. High-risk request requires separate confirmation.
    res_hr = loop.run("send the drafted email", plan_approved=True, high_risk_confirmed=False)
    assert res_hr.needs_approval is True
    assert res_hr.approval_kind == "high_risk"

    # 3. Failure stops immediately with one concise line (never claims success).
    fail_loop = GeneralPCAgentLoop(
        execute_tool=lambda _t, _a: (False, "Element 'Person 1' not found"),
        planner_fn=lambda _g, _tr, _obs: AgentStep(tool="ui_click", arguments={"name": "Person 1"}),
    )
    res_f = fail_loop.run("open chrome then open Person 1", plan_approved=True)
    assert res_f.ok is False
    assert "Person 1" in res_f.reply
    assert res_f.steps_run == 1

    # 4. Hard step cap of 10.
    cap_loop = GeneralPCAgentLoop(
        max_steps=10,
        execute_tool=lambda _t, _a: (True, "step ok"),
        planner_fn=lambda _g, _tr, _obs: AgentStep(tool="scroll", arguments={"direction": "down"}),
    )
    res_cap = cap_loop.run("keep scrolling", plan_approved=True)
    assert res_cap.steps_run == 10

    # 5. Kill switch halts immediately.
    with patch("openjarvis.agents.general_pc_agent.is_kill_switch_active", return_value=True):
        res_k = cap_loop.run("weather in Lahore")
    assert res_k.ok is False
    assert "kill switch" in res_k.reply.lower()


def test_ui_tools_level_gates_and_sensitive_text_blocks() -> None:
    # Level < 2 blocks ui_click, ui_type, and hotkey.
    assert UIClickTool(desktop_level=1).execute(name="OK").success is False
    assert UITypeTool(desktop_level=1).execute(text="hello").success is False
    assert HotkeyTool(desktop_level=1).execute(combo="ctrl+t").success is False

    # High-risk click label requires separate confirmation even at Level 2.
    res_send = UIClickTool(desktop_level=2).execute(name="Send Email", high_risk_confirmed=False)
    assert res_send.success is False
    assert "confirmation" in res_send.content.lower()

    # Passwords / OTPs / cards refused.
    assert UITypeTool(desktop_level=2).execute(text="my password is abc").success is False
    assert UITypeTool(desktop_level=2).execute(text="OTP 483920").success is False
    assert UITypeTool(desktop_level=2).execute(text="4111 1111 1111 1111").success is False

    # Dangerous shortcuts blocked.
    assert HotkeyTool(desktop_level=2).execute(combo="win+r").success is False
    assert HotkeyTool(desktop_level=2).execute(combo="ctrl+shift+esc").success is False
