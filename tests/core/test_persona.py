"""Tests for Friday's butler-engineer persona module and config integration."""

from __future__ import annotations

import random

import pytest

from openjarvis.core.config import JarvisConfig
from openjarvis.core.persona import (
    SCREEN_DETAILS_LINE,
    build_persona_prompt,
    compose_system_prompt,
    pick_acknowledgement,
    pick_greeting,
    spoken_standup_line,
    strip_markdown_for_speech,
    time_of_day_bucket,
)


def test_default_persona_prompt_applies_defaults_and_is_short() -> None:
    cfg = JarvisConfig()
    prompt = build_persona_prompt(cfg)
    assert "Zain" in prompt
    assert 'as "sir"' in prompt
    assert "OpenFriday" in prompt
    assert "Roman Urdu" in prompt
    assert "Never say you are OpenJarvis" in prompt
    # Keep prompt compact so small/cloud models respond quickly.
    assert len(prompt.split()) <= 160


def test_persona_config_custom_name_and_honorific() -> None:
    cfg = JarvisConfig()
    cfg.persona.user_name = "Ayesha"
    cfg.persona.honorific = "ma'am"
    prompt = build_persona_prompt(cfg, spoken=True)
    assert "Ayesha" in prompt
    assert 'as "ma\'am"' in prompt
    assert "Voice output is active" in prompt
    assert "I've put the details on screen, ma'am." in prompt


def test_persona_disabled_returns_empty_prompt() -> None:
    cfg = JarvisConfig()
    cfg.persona.enabled = False
    assert build_persona_prompt(cfg) == ""
    assert build_persona_prompt(cfg, spoken=True) == ""


def test_default_agent_system_prompt_has_no_openjarvis_identity() -> None:
    cfg = JarvisConfig()
    text = cfg.agent.default_system_prompt
    assert "Friday" in text
    assert "OpenFriday" in text
    assert "You are OpenJarvis" not in text


def test_compose_system_prompt_keeps_persona_first_and_tools_after() -> None:
    combined = compose_system_prompt("PERSONA_BLOCK", "TOOL_INSTRUCTIONS")
    assert combined.index("PERSONA_BLOCK") < combined.index("TOOL_INSTRUCTIONS")
    assert compose_system_prompt("", "TOOL_INSTRUCTIONS") == "TOOL_INSTRUCTIONS"
    assert compose_system_prompt("PERSONA_BLOCK", "PERSONA_BLOCK") == "PERSONA_BLOCK"


@pytest.mark.parametrize(
    ("hour", "expected_bucket"),
    [
        (5, "morning"),
        (11, "morning"),
        (12, "afternoon"),
        (16, "afternoon"),
        (17, "evening"),
        (21, "evening"),
        (22, "night"),
        (2, "night"),
    ],
)
def test_time_of_day_bucket_and_greeting(hour: int, expected_bucket: str) -> None:
    assert time_of_day_bucket(hour) == expected_bucket
    greeting = pick_greeting(
        hour, user_name="Zain", honorific="boss", rng=random.Random(0)
    )
    assert greeting
    assert ("boss" in greeting) or ("Zain" in greeting)


def test_acknowledgement_never_claims_success_without_tool_confirmation() -> None:
    rng = random.Random(1)
    unconfirmed = pick_acknowledgement(
        "success", honorific="sir", tool_succeeded=False, rng=rng
    )
    assert "Done" not in unconfirmed
    assert "succeeded" not in unconfirmed

    confirmed = pick_acknowledgement(
        "success", honorific="sir", tool_succeeded=True, rng=random.Random(0)
    )
    assert "sir" in confirmed


def test_strip_markdown_for_speech_and_code_block_note() -> None:
    raw = (
        "<think>internal</think>\n"
        "## Status\n"
        "- **All good**\n"
        "```python\nprint('hi')\n```\n"
        "See [docs](https://example.com)."
    )
    spoken = strip_markdown_for_speech(raw, honorific="sir")
    assert "internal" not in spoken
    assert "##" not in spoken
    assert "**" not in spoken
    assert "```" not in spoken
    assert "https://example.com" not in spoken
    assert "docs" in spoken
    assert SCREEN_DETAILS_LINE.format(honorific="sir") in spoken


def test_spoken_standup_line_wraps_briefing_with_persona_lead() -> None:
    line = spoken_standup_line(
        "Tasks: 1 open.\nRepositories: all recent.", honorific="sir"
    )
    assert line.startswith("Here is your standup, sir.")
    assert "Tasks: 1 open." in line


def test_spoken_standup_line_reads_headline_titles_without_metadata() -> None:
    line = spoken_standup_line(
        "Tasks: nothing to report.\n"
        "Repositories: nothing to report.\n"
        "IT News:\n"
        "- Verified headline | BBC News | 2026-04-01 10:00 UTC",
        honorific="sir",
    )
    assert "Verified headline" in line
    assert "BBC News | 2026-04-01" not in line
