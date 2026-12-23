"""Tests for the deterministic English and Roman Urdu intent router."""

from __future__ import annotations

import pytest

from openjarvis.tools.intent_router import format_tool_outcome, route_intent


@pytest.mark.parametrize(
    ("phrase", "expected_tool", "expected_args"),
    [
        ("open chrome", "open_app", {"kind": "app", "target": "chrome"}),
        ("launch edge", "open_app", {"kind": "app", "target": "edge"}),
        ("start notepad", "open_app", {"kind": "app", "target": "notepad"}),
        ("chrome kholo", "open_app", {"kind": "app", "target": "chrome"}),
        ("chrome open karo", "open_app", {"kind": "app", "target": "chrome"}),
        ("calculator khol do", "open_app", {"kind": "app", "target": "calculator"}),
        ("open gmail", "open_app", {"kind": "url", "target": "gmail"}),
        ("open example.com", "open_app", {"kind": "url", "target": "example.com"}),
        ("show my tasks", "task_tracker", {"action": "list"}),
        ("meri tasks dikhao", "task_tracker", {"action": "list"}),
        (
            "add task Ship OpenFriday",
            "task_tracker",
            {"action": "add", "title": "Ship OpenFriday"},
        ),
        (
            "task add karo Write tests",
            "task_tracker",
            {"action": "add", "title": "Write tests"},
        ),
    ],
)
def test_route_intent_matches_english_and_roman_urdu(
    phrase: str, expected_tool: str, expected_args: dict
) -> None:
    match = route_intent(phrase)
    assert match is not None
    assert match.tool_name == expected_tool
    assert match.arguments == expected_args
    assert match.requires_approval is False


def test_route_intent_resolves_configured_folder_aliases() -> None:
    aliases = {"working folder": "C:\\Users\\pc\\working"}
    match = route_intent("working folder kholo", folder_aliases=aliases)
    assert match is not None
    assert match.tool_name == "open_app"
    assert match.arguments == {"kind": "folder", "target": "working folder"}


@pytest.mark.parametrize(
    "phrase",
    ["create folder demo-test", "folder banao demo-test"],
)
def test_route_intent_new_folder_requires_approval(phrase: str) -> None:
    match = route_intent(phrase)
    assert match is not None
    assert match.tool_name == "open_app"
    assert match.arguments["kind"] == "new_folder"
    assert match.arguments["target"] == "demo-test"
    assert match.requires_approval is True


def test_route_intent_routes_blocked_exe_to_open_app_safety_gate() -> None:
    match = route_intent("open C:\\Windows\\System32\\cmd.exe")
    assert match is not None
    assert match.tool_name == "open_app"


def test_route_intent_falls_through_for_general_chat() -> None:
    assert route_intent("tell me a short joke") is None
    assert route_intent("explain how HTTP 402 works") is None


def test_format_tool_outcome_never_claims_success_on_failure() -> None:
    intent = route_intent("open cmd.exe")
    assert intent is not None
    reply, log = format_tool_outcome(
        intent,
        success=False,
        content="App blocked by desktop safety policy: cmd.exe",
        honorific="sir",
    )
    assert "Opened" not in reply
    assert "blocked" in reply.lower()
    assert "blocked/failed" in log

    ok_intent = route_intent("open chrome")
    assert ok_intent is not None
    ok_reply, ok_log = format_tool_outcome(
        ok_intent,
        success=True,
        content="Opened chrome.",
        honorific="sir",
    )
    assert ok_reply == "Opened chrome, sir."
    assert ok_log == "open_app -> chrome: ok"

