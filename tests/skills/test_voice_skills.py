"""Tests for discovery, voice matching, ambiguity, and summary delivery."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.skills.deterministic import oldest_repositories, triage_tasks
from openjarvis.skills.runtime import _FinalModelThinkTool
from openjarvis.skills.voice_skills import (
    VoiceSkillInfo,
    discover_all_voice_skills,
    is_list_skills_query,
    match_voice_skill,
    summarize_skill_output,
)


def test_discovers_repo_skills_and_new_skill_without_hardcoding(tmp_path: Path) -> None:
    new_skill = tmp_path / "daily-notes.toml"
    new_skill.write_text(
        "[skill]\n"
        'name = "daily-notes"\n'
        'description = "Collect daily meeting notes and action items."\n'
        'version = "0.1.0"\n'
        "[[skill.steps]]\n"
        'tool_name = "think"\n'
        'arguments_template = \'{"thought": "notes"}\'\n'
        'output_key = "notes"\n',
        encoding="utf-8",
    )

    _mgr, skills = discover_all_voice_skills(
        extra_dirs=[tmp_path, Path.cwd() / "my_skills"]
    )
    names = {s.name for s in skills}
    assert "daily-notes" in names
    assert "repo-health-check" in names
    assert "task-triage" in names

    # Newly added skill is immediately matchable by voice without any code change.
    m = match_voice_skill("daily notes chalao", skills)
    assert m.status == "matched"
    assert m.skill is not None
    assert m.skill.name == "daily-notes"


def test_english_roman_urdu_and_ambiguous_matching() -> None:
    skills = [
        VoiceSkillInfo(
            "task-triage",
            "Review open tasks and pick top 3.",
            ("task_tracker", "think"),
        ),
        VoiceSkillInfo(
            "repo-health-check",
            "Review recently pushed repositories.",
            ("github_repos", "think"),
        ),
    ]

    assert is_list_skills_query("what skills do you have?") is True
    assert is_list_skills_query("skills dikhao") is True
    assert is_list_skills_query("open chrome") is False

    m1 = match_voice_skill("run task triage", skills)
    assert m1.status == "matched" and m1.skill and m1.skill.name == "task-triage"

    m2 = match_voice_skill("repo health check chalao", skills)
    assert m2.status == "matched" and m2.skill and m2.skill.name == "repo-health-check"

    # Two skills with equal token overlap -> ambiguous clarification.
    tie_skills = [
        VoiceSkillInfo("alpha-audit", "Review project status.", ("think",)),
        VoiceSkillInfo("beta-audit", "Review project status.", ("think",)),
    ]
    m_tie = match_voice_skill("run audit", tie_skills)
    assert m_tie.status == "ambiguous"
    assert len(m_tie.candidates) == 2


def test_matches_manifest_aliases() -> None:
    skill = VoiceSkillInfo(
        "daily-brief",
        "Summarize the current plan.",
        ("think",),
        aliases=("morning summary",),
    )
    match = match_voice_skill("run morning summary", [skill])
    assert match.status == "matched"
    assert match.skill is skill


def test_final_think_without_model_ranks_dated_items() -> None:
    result = _FinalModelThinkTool(None).execute(
        thought=(
            "Later task due 2027-01-18\n"
            "Earlier task due 2027-01-15\n"
            "Middle task due 2027-01-16"
        )
    )
    assert result.success is True
    assert "No configured model; ranked by date" in result.content
    assert result.content.index("Earlier task") < result.content.index("Middle task")
    assert result.content.index("Middle task") < result.content.index("Later task")


def test_task_triage_prioritizes_overdue_then_due_then_undated() -> None:
    result = triage_tasks(
        "u1: no due date\nu2: later (due 2027-01-20)\n"
        "u3: overdue (due 2027-01-01)\nu4: soon (due 2027-01-15)",
        today=date(2027, 1, 16),
    )
    lines = result.splitlines()
    assert "overdue" in lines[1] and "Overdue since 2027-01-01" in lines[1]
    assert "soon" in lines[2] and "Overdue since 2027-01-15" in lines[2]
    assert "later" in lines[3] and "Due 2027-01-20" in lines[3]
    assert "undated" not in lines[1:4]


def test_repo_health_uses_three_oldest_returned_repos() -> None:
    result = oldest_repositories(
        "newest: 2d since push, 0 stars, 0 open issues, pushed_at=2027-01-22\n"
        "oldest: 90d since push, 0 stars, 0 open issues [STALE], pushed_at=2026-10-26\n"
        "middle: 40d since push, 0 stars, 0 open issues [STALE], pushed_at=2026-12-15\n"
        "second-oldest: 75d since push, 0 stars, 0 open issues [STALE], pushed_at=2026-11-10\n"
        "third-oldest: 60d since push, 0 stars, 0 open issues [STALE], pushed_at=2026-11-25"
    )
    assert result.index("oldest — 90 days") < result.index("second-oldest — 75 days")
    assert result.index("second-oldest — 75 days") < result.index(
        "third-oldest — 60 days"
    )
    assert "newest" not in result


def test_summarize_skill_output_keeps_speech_short() -> None:
    long_text = (
        "First sentence done. Second sentence ready. Third sentence has detail. "
        + "Extra text. " * 30
    )
    spoken, details = summarize_skill_output("task-triage", long_text)
    assert "Details, sir." in spoken
    assert len(spoken) < len(details)
    assert details == long_text.strip()


def test_standup_speech_includes_brief_feed_headlines() -> None:
    output = (
        "Tasks: nothing to report.\n"
        "Repositories: nothing to report.\n"
        "IT News:\n"
        "- Verified headline | BBC News | 2026-04-01 10:00 UTC"
    )

    spoken, details = summarize_skill_output("dev_standup", output)

    assert "Verified headline" in spoken
    assert "BBC News | 2026-04-01" not in spoken
    assert details == output


def test_shared_endpoints_skills_list_and_command_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    from openjarvis.skills import runtime

    monkeypatch.setattr(
        runtime,
        "run_discovered_skill",
        lambda name, approved=False: {
            "ok": True,
            "skill": name,
            "output": "Checked the saved repositories. Nothing is stale.",
            "steps": [],
        },
    )
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))

    r_list = client.get("/v1/friday/skills")
    assert r_list.status_code == 200
    skill_names = {s["name"] for s in r_list.json()["skills"]}
    assert "repo-health-check" in skill_names
    assert "task-triage" in skill_names

    r_what = client.post("/v1/friday/command", json={"text": "what skills do you have"})
    assert r_what.status_code == 200
    assert r_what.json()["matched"] is True
    assert "task-triage" in r_what.json()["reply"]

    r_ur = client.post("/v1/friday/command", json={"text": "repo health check chalao"})
    assert r_ur.status_code == 200
    assert r_ur.json()["matched"] is True
    assert "Nothing is stale." in r_ur.json()["content"]
