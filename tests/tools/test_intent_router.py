"""Tests for the deterministic English and Roman Urdu intent router."""

from __future__ import annotations

import pytest

from openjarvis.tools.intent_router import (
    format_tool_outcome,
    route_intent,
    route_intents,
)


@pytest.mark.parametrize(
    ("phrase", "expected_tool", "expected_args"),
    [
        ("open chrome", "open_app", {"kind": "app", "target": "chrome"}),
        ("launch edge", "open_app", {"kind": "app", "target": "edge"}),
        ("start notepad", "open_app", {"kind": "app", "target": "notepad"}),
        ("chrome kholo", "open_app", {"kind": "app", "target": "chrome"}),
        ("chrome open karo", "open_app", {"kind": "app", "target": "chrome"}),
        ("calculator khol do", "open_app", {"kind": "app", "target": "calculator"}),
        (
            "open gmail",
            "open_app",
            {"kind": "url", "target": "https://mail.google.com"},
        ),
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
        (
            "Add a task and record a demo video",
            "task_tracker",
            {"action": "add", "title": "record a demo video"},
        ),
        (
            "Add task to record a demo video",
            "task_tracker",
            {"action": "add", "title": "record a demo video"},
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
    if expected_tool == "task_tracker" and expected_args.get("action") == "add":
        assert match.requires_approval is True
        assert "Add task" in match.approval_prompt
    else:
        assert match.requires_approval is False


@pytest.mark.parametrize(
    "phrase",
    [
        "Give me my briefing.",
        "Give me today briefing",
        "Give me today a briefing.",
        "Can I get my briefing?",
        "Give me My Briefing!",
        "today's briefing",
        "daily briefing",
        "morning briefing",
        "aaj ki briefing do",
    ],
)
def test_briefing_phrases_route_to_dev_standup(phrase: str) -> None:
    match = route_intent(phrase)
    assert match is not None
    assert match.tool_name == "standup"


def test_task_add_with_conjunction_is_not_split_into_a_different_intent() -> None:
    intents = route_intents("Add a task and record a demo video")
    assert len(intents) == 1
    assert intents[0].tool_name == "task_tracker"
    assert intents[0].arguments == {
        "action": "add",
        "title": "record a demo video",
    }
    assert intents[0].requires_approval is True


def test_definition_of_briefing_does_not_run_standup() -> None:
    assert route_intent("What is a briefing?") is None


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


@pytest.mark.parametrize(
    ("phrase", "expected_tool", "expected_level"),
    [
        ("open the resume pdf", "open_file", 1),
        ("resume wali file kholo", "open_file", 1),
        ("search youtube for lo-fi", "open_url", 1),
        ("google par python tutorial search karo", "open_url", 1),
        ("volume kam karo", "media_control", 1),
        ("pause", "media_control", 1),
        ("minimize chrome", "window_control", 1),
        ("chrome ko samne lao", "window_control", 1),
    ],
)
def test_route_intent_level_1_english_and_roman_urdu(
    phrase: str, expected_tool: str, expected_level: int
) -> None:
    match = route_intent(phrase)
    assert match is not None
    assert match.tool_name == expected_tool
    assert match.min_level == expected_level


def test_normalize_and_multi_command_deduplication_and_inheritance() -> None:
    from openjarvis.tools.intent_router import (
        MAX_MULTI_STEPS,
        format_multi_outcome,
        normalize_utterance,
        route_intents,
    )

    assert (
        normalize_utterance("Friday please open Chrome And Weather and open weather!!")
        == "open Chrome And Weather and open weather"
    )
    assert (
        normalize_utterance("hello friday open the working folder please")
        == "open the working folder"
    )

    # Multi-command + distributive verb + duplicate removal.
    steps = route_intents(
        "Friday please open Chrome And Weather and open weather",
        city="Lahore",
    )
    assert len(steps) == 2
    assert steps[0].arguments == {"kind": "app", "target": "Chrome"}
    assert steps[1].arguments["kind"] == "url"
    assert (
        steps[1].arguments["target"] == "https://www.google.com/search?q=weather+Lahore"
    )

    # Roman Urdu multi-command forms.
    ru1 = route_intents("friday chrome aur weather kholo")
    assert len(ru1) == 2
    assert ru1[0].arguments["target"].lower() == "chrome"
    assert ru1[1].arguments["kind"] == "url"

    ru2 = route_intents("chrome kholo phir youtube kholo")
    assert len(ru2) == 2
    assert ru2[0].arguments["target"].lower() == "chrome"
    assert ru2[1].arguments["target"] == "https://www.youtube.com"

    # Comma + then form.
    comma = route_intents("please open chrome, then open weather")
    assert len(comma) == 2

    # 5-step cap.
    many = route_intents(
        "open chrome and edge and notepad and calc and explorer and vscode"
    )
    assert len(many) == MAX_MULTI_STEPS

    # Mixed success + blocked reply never claims blocked target succeeded.
    mixed = route_intents("open chrome and open cmd.exe")
    assert len(mixed) == 2
    reply, logs = format_multi_outcome(
        [
            (mixed[0], True, "Opened chrome."),
            (mixed[1], False, "App blocked by desktop safety policy: cmd.exe"),
        ],
        honorific="sir",
    )
    assert "Opened chrome, sir." in reply
    assert "blocked" in reply.lower()
    assert len(logs) == 2


def test_capability_line_and_no_access_claim_detection() -> None:
    from openjarvis.core.persona import capability_line, claims_no_computer_access

    line = capability_line(["open_app", "task_tracker"], desktop_level=1)
    assert "level 1" in line
    assert "open_app" in line
    assert "Never say you can't access" in line

    assert (
        claims_no_computer_access(
            "I don't have access to your computer or the ability to open applications."
        )
        is True
    )
    assert claims_no_computer_access("I don't have access to real-time data.") is True
    assert claims_no_computer_access("I'm a text-based AI.") is True
    assert claims_no_computer_access("Opened Chrome, sir.") is False


def test_jarvis_english_and_hindi_multistep_youtube_context() -> None:
    from openjarvis.tools.intent_router import normalize_utterance, route_intents

    en_steps = route_intents(
        "Jarvis open YouTube, then search Mr Beast, then tell me the weather"
    )
    assert len(en_steps) == 3
    assert en_steps[0].tool_name == "open_app"
    assert en_steps[0].arguments == {"kind": "url", "target": "https://www.youtube.com"}
    assert en_steps[1].tool_name == "open_url"
    assert en_steps[1].arguments == {"engine": "youtube", "query": "Mr Beast"}
    assert en_steps[2].tool_name == "weather"

    hi_norm = normalize_utterance("जारविस यूट्यूब खोलो फिर मिस्टर बीस सर्च करो, वेदर बताओ")
    assert not hi_norm.startswith("जारविस")
    hi_steps = route_intents("जारविस यूट्यूब खोलो फिर मिस्टर बीस सर्च करो, वेदर बताओ")
    assert len(hi_steps) == 3
    assert hi_steps[0].arguments == {"kind": "url", "target": "https://www.youtube.com"}
    assert hi_steps[1].tool_name == "open_url"
    assert hi_steps[1].arguments == {"engine": "youtube", "query": "Mr Beast"}
    assert hi_steps[2].tool_name == "weather"

    # City extraction in English, Roman Urdu, and Hindi.
    assert route_intents("weather in Lahore")[0].arguments == {"city": "Lahore"}
    assert route_intents("faisalabad ka mausam")[0].arguments == {"city": "faisalabad"}
    assert route_intents("लाहौर का मौसम")[0].arguments == {"city": "लाहौर"}
