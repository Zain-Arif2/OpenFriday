"""Load and execute the user-provided OpenFriday skill manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openjarvis.core.types import ToolResult
from openjarvis.skills.deterministic import (
    DeterministicSkillThinkTool,
)
from openjarvis.skills.executor import SkillExecutor
from openjarvis.skills.loader import load_skill
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec

_SKILL_DIR = Path(__file__).resolve().parents[2] / "my_skills"


class _StubTool(BaseTool):
    def __init__(self, name: str, output: str | None = None) -> None:
        self.tool_id = name
        self._name = name
        self._output = output

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self._name, description="test tool")

    def execute(self, **params: Any) -> ToolResult:
        return ToolResult(
            tool_name=self._name,
            content=self._output or f"{self._name} output: {params}",
            success=True,
        )


def test_repo_health_skill_loads_and_runs_in_order() -> None:
    manifest = load_skill(_SKILL_DIR / "repo-health-check.toml")
    assert manifest.name == "repo-health-check"
    assert [step.tool_name for step in manifest.steps] == ["github_repos", "think"]

    repo_output = (
        "newest: 2d since push, 0 stars, 0 open issues\n"
        "oldest: 90d since push, 1 stars, 0 open issues [STALE]\n"
        "middle: 40d since push, 0 stars, 0 open issues [STALE]\n"
        "second-oldest: 75d since push, 0 stars, 0 open issues [STALE]"
    )
    tools = ToolExecutor(
        [
            _StubTool("github_repos", repo_output),
            DeterministicSkillThinkTool("repo-health-check"),
        ]
    )
    result = SkillExecutor(tools).run(manifest)
    assert result.success
    assert {"repo_report", "attention_plan"}.issubset(result.context)
    assert result.context["repo_report"] == repo_output
    assert "oldest — 90 days" in result.context["attention_plan"]
    assert "second-oldest — 75 days" in result.context["attention_plan"]
    assert "middle — 40 days" in result.context["attention_plan"]


def test_task_triage_skill_loads_and_runs_in_order() -> None:
    manifest = load_skill(_SKILL_DIR / "task-triage.toml")
    assert manifest.name == "task-triage"
    assert [step.tool_name for step in manifest.steps] == ["task_tracker", "think"]

    task_output = (
        "overdue1: Review incident notes (due 2020-01-01) [OVERDUE]\n"
        "due0001: Prepare release checklist (due 2099-01-01)\n"
        "nodate1: Clean up old branches"
    )
    tools = ToolExecutor(
        [
            _StubTool("task_tracker", task_output),
            DeterministicSkillThinkTool("task-triage"),
        ]
    )
    result = SkillExecutor(tools).run(manifest)
    assert result.success
    assert {"open_tasks", "today_top_three"}.issubset(result.context)
    assert result.context["open_tasks"] == task_output
    ranked = result.context["today_top_three"]
    assert ranked.index("Review incident notes") < ranked.index(
        "Prepare release checklist"
    )
    assert ranked.index("Prepare release checklist") < ranked.index(
        "Clean up old branches"
    )
    assert "No due date; take it after dated tasks." in ranked
